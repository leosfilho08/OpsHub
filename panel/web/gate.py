"""A portaria do painel: todo pedido passa por aqui antes de chegar a uma rota, e toda resposta passa por aqui antes de sair."""
import asyncio
import errno
import hmac
import ipaddress
import os
import shutil
import sqlite3
import time
import uuid
from typing import Any

import h11
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import Headers

from .. import security
from ..errors import Sent
from . import replies

MAX_BODY = 1_000_000
MAX_FILE = 10 << 30           # arquivos enviados por uma tela: cópia de um banco, arquivo de um volume
SPARE = 500 << 20
CHUNK = 4 << 20
DISCARD = 64 << 20
BODY_SECONDS = 65            # quem começa a mandar o corpo e para não segura a conexão para sempre
DISK_FULL = "o disco do servidor está cheio e nada foi gravado. O que já está no ar continua. Libere espaço no servidor (docker system df mostra o que ocupa mais) e tente de novo"
DEFAULT_HEADERS = ((b"x-content-type-options", b"nosniff"), (b"x-frame-options", b"DENY"), (b"referrer-policy", b"no-referrer"))
GONE = (ConnectionError, TimeoutError, asyncio.TimeoutError, h11.LocalProtocolError)
LIMITED = ("/api/", "/status/", "/brand/logo")
NO_CSRF = ("/api/webhooks/", "/api/login", "/api/auth/")      # pedidos feitos antes de existir uma sessão, ou por outro servidor


def room(folder):
    """O maior arquivo que cabe: ele é recebido e depois preparado em outro, no mesmo disco."""
    return min(MAX_FILE, max(0, (shutil.disk_usage(folder).free - SPARE) // 2))


class Refused(Exception):
    """Pedido recusado antes de chegar à rota."""

    def __init__(self, status, message) -> None:
        super().__init__(message)
        self.status = status


class Visit:
    """Um pedido: quem é, de onde vem e o que mandou. É o `ctx` que as rotas recebem."""
    __slots__ = ("method", "path", "headers", "query", "ip", "secure", "token", "csrf_error", "raw", "body", "user", "uid", "cookies", "status", "own_cert", "unread", "size", "file")

    def __init__(self, method, path, headers, ip, secure) -> None:
        self.method, self.path, self.headers, self.ip, self.secure = method, path, headers, ip, secure
        self.query, self.raw, self.body, self.user, self.uid, self.cookies, self.status, self.file = {}, b"", Sent(), None, "-", [], 0, ""
        self.own_cert = False
        size = headers.getlist("content-length")
        self.size: Any = int(size[0]) if len(size) == 1 and size[0].isascii() and size[0].isdigit() else None if size else 0
        if "transfer-encoding" in headers:
            self.size = None
        self.unread = self.size != 0
        self.token, self.csrf_error = self._token()

    @property
    def gzip(self) -> bool:
        return "gzip" in self.headers.get("accept-encoding", "")

    def _token(self):
        """Token do cabeçalho Authorization (API e CLI) ou, no navegador, do cookie HttpOnly. Pelo cookie, pedidos que alteram algo exigem o
        cabeçalho anti-CSRF e origem igual à do painel. Devolve (token, erro ou "")."""
        auth = self.headers.get("authorization", "")
        if auth.startswith("Bearer "):
            return auth[7:], ""
        token = security.cookie_value(self.headers.get("cookie", ""))
        if token and self.method not in ("GET", "HEAD", "OPTIONS"):
            got, site = self.headers.get("x-tb-csrf", ""), self.headers.get("sec-fetch-site", "")
            same = same_origin(self.headers) and site in ("", "same-origin", "none")
            if not same or not hmac.compare_digest(got.encode(), security.csrf_for(token).encode()):
                return "", "pedido bloqueado pela proteção contra CSRF; recarregue a página"
        return token, ""

    async def read(self, receive) -> None:
        """Lê o corpo inteiro. Só depois disto a conexão pode ser reaproveitada."""
        if self.size > MAX_BODY:
            raise Refused(413, "corpo grande demais")
        parts, more = [], self.size > 0
        while more:
            message = await asyncio.wait_for(receive(), BODY_SECONDS)
            if message["type"] == "http.disconnect":
                raise ConnectionResetError
            parts.append(message.get("body", b""))
            more = message.get("more_body", False)
        self.raw, self.unread = b"".join(parts), False


    async def save(self, receive, folder) -> None:
        """Grava o corpo em um arquivo da pasta, sem passar pela memória."""
        if not self.size:
            raise Refused(400, "escolha um arquivo")
        if self.size > MAX_FILE:
            raise Refused(413, f"arquivo grande demais (até {MAX_FILE >> 30} GB)")
        if self.size > room(folder):
            raise Refused(507, "não há espaço no servidor para receber e preparar este arquivo")
        self.file, more, held = os.path.join(folder, f"envio-{uuid.uuid4().hex}"), True, []
        with open(self.file, "xb", opener=lambda path, flags: os.open(path, flags, 0o600)) as f:
            while more:
                message = await asyncio.wait_for(receive(), BODY_SECONDS)
                if message["type"] == "http.disconnect":
                    raise ConnectionResetError
                held.append(message.get("body", b""))
                more = message.get("more_body", False)
                if not more or sum(map(len, held)) >= CHUNK:
                    await run_in_threadpool(f.write, b"".join(held))
                    held.clear()
        self.unread = False


    async def discard(self, receive) -> None:
        """Recusado antes de ler: joga fora o começo do corpo, para um navegador que ainda está enviando conseguir ler o motivo."""
        seen = 0
        while self.unread and seen < DISCARD:
            message = await asyncio.wait_for(receive(), BODY_SECONDS)
            if message["type"] == "http.disconnect":
                break
            seen += len(message.get("body", b""))
            self.unread = message.get("more_body", False)


def same_origin(headers) -> bool:
    origin = headers.get("origin", "")
    return not origin or origin.split("://", 1)[-1].rstrip("/") == headers.get("host", "")


def disk_full(e) -> bool:
    return isinstance(e, sqlite3.OperationalError) and "disk is full" in str(e) or isinstance(e, OSError) and e.errno == errno.ENOSPC


def _inside(ip, nets) -> bool:
    try:
        return any(ipaddress.ip_address(ip) in n for n in nets)
    except ValueError:
        return False


class Limits:
    """Pedidos por minuto: de quem não entrou, de cada sessão e dos avisos do GitHub e do GitLab."""

    def __init__(self, cfg) -> None:
        self.public, self.signed, self.hooks = (security.RateLimiter(n) for n in (cfg.rate_public, cfg.rate_auth, max(600, cfg.rate_public)))


class Gate:
    def __init__(self, app, panel, limits, access, errors) -> None:
        self.app, self.panel, self.limits, self.access, self.errors = app, panel, limits, access, errors
        self.nets = security.parse_nets(panel.cfg.trusted_proxies)

    def visit(self, scope) -> Visit:
        headers = Headers(scope=scope)
        peer = (scope.get("client") or ("",))[0]
        ip = security.real_ip(peer, headers.get("x-forwarded-for", ""), self.nets)
        secure = scope["scheme"] in ("https", "wss") or _inside(peer, self.nets) and headers.get("x-forwarded-proto", "").lower() == "https"
        visit = Visit(scope.get("method", "GET"), scope["path"], headers, ip, secure)
        visit.own_cert = scope["scheme"] in ("https", "wss") and not self.panel.cfg.tls_cert
        return visit

    async def __call__(self, scope, receive, send):
        if scope["type"] not in ("http", "websocket"):
            return await self.app(scope, receive, send)
        begin = time.monotonic()
        visit = scope.setdefault("state", {})["visit"] = self.visit(scope)

        async def out(message) -> None:
            if message["type"] == "http.response.start":
                self._dress(visit, message)
            elif message["type"] == "websocket.accept":
                visit.status = 101
            elif message["type"] == "websocket.http.response.start":
                visit.status = message["status"]
            await send(message)
        try:
            await self._serve(visit, scope, receive, out)
        except GONE:                                     # a pessoa fechou a página, ou o pedido veio estragado e o uvicorn já desligou
            pass
        finally:
            self.access.info("%s %s %s %s %s %dms", visit.ip, visit.uid, visit.method, visit.path, visit.status, (time.monotonic() - begin) * 1000)

    async def _serve(self, visit, scope, receive, out):
        refused = self._refuse(visit) if scope["type"] == "http" else None
        if refused is not None:
            return await refused(scope, receive, out)
        try:
            await self.app(scope, receive, out)
        except GONE:
            raise
        except Exception as e:  # noqa: BLE001
            if visit.status:                             # a resposta já começou: só resta registrar
                self.errors.error("%s %s", visit.method, visit.path, exc_info=True)
                return
            await self.broken(visit, e)(scope, receive, out)

    def broken(self, visit, e):
        """Erro que ninguém previu: a pessoa recebe um código, e o motivo fica no registro."""
        if disk_full(e):
            return replies.error(visit, 507, DISK_FULL)
        ref = uuid.uuid4().hex[:8]
        self.errors.error("ref=%s %s %s usuario=%s", ref, visit.method, visit.path, visit.uid, exc_info=e)
        return replies.error(visit, 500, f"erro interno (ref {ref}); detalhes em data/logs/panel.log")

    def _refuse(self, visit):
        """A resposta de recusa, ou None para deixar passar."""
        path, api = visit.path, visit.path.startswith("/api/")
        if visit.size is None:
            return replies.error(visit, 400, "tamanho do corpo inválido")
        if visit.csrf_error and api and not path.startswith(NO_CSRF):
            return replies.error(visit, 403, visit.csrf_error)
        hook = path.startswith("/api/webhooks/")
        if visit.token and api and not hook:
            self.panel.system.touch()                           # alguém está usando o painel: sai do modo econômico
        if path.startswith(LIMITED):
            to = self.limits
            ok = to.hooks.hit(visit.ip) if hook else to.signed.hit(security.token_hash(visit.token)) if visit.token else to.public.hit(visit.ip)
            if not ok:
                return replies.error(visit, 429, "muitas requisições; aguarde alguns segundos", {"Retry-After": "10"})
        return None

    @staticmethod
    def _dress(visit, message) -> None:
        """Cabeçalhos que toda resposta leva."""
        visit.status, head = message["status"], message["headers"] = message["status"], list(message.get("headers", ()))
        have = {k.lower() for k, _ in head}
        head += [(k, v) for k, v in DEFAULT_HEADERS if k not in have]
        if visit.path.startswith("/api/") and b"cache-control" not in have:
            head.append((b"cache-control", b"no-store"))
        if visit.secure and not visit.own_cert:          # em localhost, este cabeçalho obrigaria HTTPS em todas as portas desta máquina
            head.append((b"strict-transport-security", b"max-age=31536000; includeSubDomains"))
        if visit.unread:                                 # corpo que ninguém leu: reaproveitar a conexão misturaria um pedido com o seguinte
            head.append((b"connection", b"close"))
