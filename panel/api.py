"""Servidor HTTP (JSON + arquivos estáticos). A interface usa cookie HttpOnly com proteção CSRF; scripts usam token Bearer.
As rotas ficam em `panel/routes/`, um módulo por assunto; aqui estão só o protocolo, os limites e a segurança da requisição."""
import gzip
import hashlib
import hmac
import json
import mimetypes
import re
import socket
import ssl
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qsl

from . import routes as routes_pkg, security, websocket
from .errors import PanelError
from .logs import get_logger
from .routes import Redirect
from .service import Panel

COMPRESSIBLE = {"application/json", "application/javascript", "text/javascript", "image/svg+xml", "application/xml"}
_GZ = {}


def _gzip(data: bytes, cache=False) -> bytes:
    """gzip; os arquivos estáticos ficam em cache para a CPU ser gasta uma vez só."""
    if not cache:
        return gzip.compress(data, 4, mtime=0)
    key = (len(data), hash(data))
    if key not in _GZ:
        if len(_GZ) > 64:
            _GZ.clear()
        _GZ[key] = gzip.compress(data, 5, mtime=0)
    return _GZ[key]


STATIC = Path(__file__).parent / "static"
MAX_BODY = 1_000_000


def make_handler(panel: Panel):
    routes = []
    nets = security.parse_nets(panel.cfg.trusted_proxies)
    rl_pub, rl_auth, rl_hook = security.RateLimiter(panel.cfg.rate_public), security.RateLimiter(panel.cfg.rate_auth), security.RateLimiter(max(600, panel.cfg.rate_public))
    access, errlog = get_logger(panel.cfg.logs_dir, "access"), get_logger(panel.cfg.logs_dir, "panel")

    def route(method, pattern, role=None):
        rx = re.compile("^" + re.sub(r"\{(\w+)\}", r"(?P<\1>[^/]+)", pattern) + "$")
        def deco(fn):
            routes.append((method, rx, role, fn))
            return fn
        return deco

    routes_pkg.register_all(route, panel)

    # ------------------------------------------------------------------ handler
    class Ctx:  # contexto da requisição
        pass

    class H(BaseHTTPRequestHandler):
        server_version = "TerabitsPanel"
        sys_version = ""

        def log_message(self, *a):
            pass

        def send_response(self, code, message=None):
            self._status = code
            super().send_response(code, message)

        def end_headers(self):
            if getattr(self, "_secure", False):
                self.send_header("Strict-Transport-Security", "max-age=31536000; includeSubDomains")
            super().end_headers()

        def _send(self, code, payload, ctype="application/json"):
            if isinstance(payload, tuple):
                payload, ctype = payload
            data = payload.encode() if isinstance(payload, str) else (payload if isinstance(payload, bytes) else json.dumps(payload, default=str).encode())
            gz = None
            if len(data) > 1200 and "gzip" in self.headers.get("Accept-Encoding", "") and (ctype.startswith("text/") or ctype in COMPRESSIBLE):
                gz = _gzip(data, cache=bool(getattr(self, "_cache_hdrs", None)))
            self.send_response(code)
            self.send_header("Content-Type", ctype + ("; charset=utf-8" if ctype.startswith("text") or ctype == "application/json" else ""))
            if gz is not None:
                data = gz
                self.send_header("Content-Encoding", "gzip")
            self.send_header("Vary", "Accept-Encoding")
            for k, v in (getattr(self, "_cache_hdrs", None) or {}).items():
                self.send_header(k, v)
            self._cache_hdrs = None
            for ck in (getattr(self, "_set_cookies", None) or []):
                self.send_header("Set-Cookie", ck)
            self._set_cookies = []
            self.send_header("Content-Length", str(len(data)))
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("X-Frame-Options", "DENY")
            self.send_header("Referrer-Policy", "no-referrer")
            if ctype.startswith("text/html"):
                self.send_header("Content-Security-Policy",
                                 "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; frame-src http: https:; connect-src 'self'")
            if self.path.startswith("/api/"):
                self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(data)

        def _redirect(self, where):
            self.send_response(302)
            self.send_header("Location", where)
            self.send_header("Content-Length", "0")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()

        def _cookie(self, value, clear=False):
            """Cookie de sessão do navegador: HttpOnly (JavaScript não lê), SameSite=Strict, Secure quando o acesso é por HTTPS; sem Max-Age (some ao fechar o navegador)."""
            parts = [f"{security.SESSION_COOKIE}={'' if clear else value}", "Path=/", "HttpOnly", "SameSite=Strict"]
            if clear:
                parts.append("Max-Age=0")
            if self._secure:
                parts.append("Secure")
            return "; ".join(parts)

        def _token(self, method):
            """Token da requisição: cabeçalho Authorization (API/CLI) ou, no navegador, o cookie HttpOnly. Pelo cookie, pedidos que alteram algo exigem o
            cabeçalho anti-CSRF e origem igual à do painel. Devolve (token, erro | None)."""
            auth = self.headers.get("Authorization", "")
            if auth.startswith("Bearer "):
                return auth[7:], None
            tok = security.cookie_value(self.headers.get("Cookie", ""))
            if not tok:
                return "", None
            if method not in ("GET", "HEAD", "OPTIONS"):
                got = self.headers.get("X-TB-CSRF", "")
                site = self.headers.get("Sec-Fetch-Site", "")
                origin = self.headers.get("Origin", "")
                same = (not origin or origin.split("://", 1)[-1].rstrip("/") == self.headers.get("Host", "")) and site in ("", "same-origin", "none")
                if not got or not hmac.compare_digest(got, security.csrf_for(tok)) or not same:
                    return "", "pedido bloqueado pela proteção contra CSRF; recarregue a página"
            return tok, None

        def _session_reply(self, res):
            """Navegador do painel (cabeçalho X-TB-Client: web): o token vai num cookie HttpOnly e o corpo traz só o token anti-CSRF. API/CLI continuam recebendo o token."""
            if self.headers.get("X-TB-Client") == "web" and isinstance(res, dict) and res.get("token") and isinstance(res.get("user"), dict):
                tok = res["token"]
                self._set_cookies = [self._cookie(tok)]
                return {"user": res["user"], "csrf": security.csrf_for(tok)}
            return res

        def _handle(self, method):
            t0 = time.time()
            self._status, self._uid = 0, "-"
            peer = self.client_address[0]
            self._ip = security.real_ip(peer, self.headers.get("X-Forwarded-For", ""), nets)
            trusted = any(_in(peer, n) for n in nets)
            self._secure = bool(getattr(self.server, "is_tls", False) or (trusted and self.headers.get("X-Forwarded-Proto", "").lower() == "https"))
            try:
                self._handle_inner(method)
            finally:
                try:
                    access.info("%s %s %s %s %s %dms", self._ip, self._uid, method, self.path.partition("?")[0], self._status, (time.time() - t0) * 1000)
                except Exception:  # noqa: BLE001
                    pass

        def _handle_inner(self, method):
            path, _, qs = self.path.partition("?")
            if method == "GET" and path == "/ws/terminal":
                return self._terminal_ws(qs)
            if method == "GET" and not path.startswith("/api/") and not path.startswith("/status/") and path not in ("/healthz", "/readyz", "/metrics") and path != "/brand/logo":
                return self._static(path)
            if method == "GET" and path == "/brand/logo":
                return self._logo()
            sess_tok, csrf_err = self._token(method)
            auth_h = ("Bearer " + sess_tok) if sess_tok else ""
            if csrf_err and path.startswith("/api/") and not path.startswith(("/api/webhooks/", "/api/login", "/api/auth/")):
                return self._send(403, {"error": csrf_err})
            if auth_h and path.startswith("/api/") and not path.startswith("/api/webhooks/"):
                panel.touch()          # alguém está usando o painel: sai do modo econômico
            if path.startswith(("/api/", "/status/")) or path == "/brand/logo":
                if path.startswith("/api/webhooks/"):
                    ok = rl_hook.hit(self._ip)
                elif auth_h:
                    ok = rl_auth.hit(security.token_hash(auth_h[7:]))
                else:
                    ok = rl_pub.hit(self._ip)
                if not ok:
                    self.send_response(429)
                    body = b'{"error": "muitas requisi\xc3\xa7\xc3\xb5es; aguarde alguns segundos"}'
                    self.send_header("Content-Type", "application/json; charset=utf-8")
                    self.send_header("Content-Length", str(len(body)))
                    self.send_header("Retry-After", "10")
                    self.end_headers()
                    return self.wfile.write(body)
            ctx = Ctx()
            ctx.ip = self._ip
            ctx.query = dict(parse_qsl(qs, keep_blank_values=True))      # decodifica %C3%A1 e "+": sem isto, buscar "cálculo" não achava nada
            ctx.headers = {k: v for k, v in self.headers.items()}
            n = int(self.headers.get("Content-Length") or 0)
            if n > MAX_BODY:
                return self._send(413, {"error": "corpo grande demais"})
            ctx.raw = self.rfile.read(n) if n else b""
            ctx.body = {}
            if ctx.raw and not path.startswith("/api/webhooks/"):
                try:
                    ctx.body = json.loads(ctx.raw)
                except ValueError:
                    return self._send(400, {"error": "JSON inválido"})
            try:
                if method == "GET" and path.startswith("/status/"):
                    try:
                        return self._send(200, (panel.public_status_html(path[len("/status/"):].strip("/")), "text/html"))
                    except PanelError:
                        return self._send(404, ("<!doctype html><meta charset=utf-8><title>Não encontrado</title><p style='font-family:system-ui;margin:48px'>Página de status não encontrada.</p>", "text/html"))
                if method == "POST" and path == "/api/login":
                    tok, u = panel.login(str(ctx.body.get("username", "")), str(ctx.body.get("password", "")), self._ip, str(ctx.body.get("code", "")), self.headers.get("User-Agent", ""), ctx.body.get("captcha"))
                    return self._send(200, self._session_reply({"token": tok, "user": u}))
                if method == "POST" and path == "/api/logout":
                    if csrf_err:
                        return self._send(403, {"error": csrf_err})
                    panel.logout(sess_tok)
                    self._set_cookies = [self._cookie("", clear=True)]
                    return self._send(200, {"ok": True})
                for m, rx, role, fn in routes:
                    mt = rx.match(path)
                    if m != method or not mt:
                        continue
                    ctx.user = None
                    if role:
                        ctx.user = panel.auth(sess_tok)
                        if not ctx.user:
                            return self._send(401, {"error": "não autenticado", "session_expired": True})
                        self._uid = ctx.user["username"]
                        if ctx.user.get("must_2fa") and not path.startswith(("/api/me", "/api/brand")):
                            return self._send(403, {"error": "a política exige verificação em duas etapas: ative em Configurações → Minha conta", "must_2fa": True})
                        panel.require(ctx.user, role)
                    res = fn(ctx, **mt.groupdict()) if mt.groupdict() else fn(ctx)
                    if isinstance(res, Redirect):
                        return self._redirect(str(res))
                    return self._send(200, self._session_reply(res) if path in SESSION_PATHS else res)
                return self._send(404, {"error": "rota não encontrada"})
            except PanelError as e:
                return self._send(e.status, {"error": str(e), **e.extra})
            except (ValueError, KeyError, TypeError) as e:
                return self._send(400, {"error": f"requisição inválida: {e}"})
            except Exception as e:  # noqa: BLE001
                ref = uuid.uuid4().hex[:8]
                errlog.error("ref=%s %s %s usuario=%s", ref, method, path, self._uid, exc_info=True)
                return self._send(500, {"error": f"erro interno (ref {ref}); detalhes em data/logs/panel.log"})

        def _terminal_ws(self, qs):
            """Upgrade para WebSocket; a autenticação é o ticket de uso único (navegadores não enviam cabeçalhos no WebSocket)."""
            def refuse(code, msg):
                return self._send(code, {"error": msg})
            if not rl_pub.hit(self._ip):
                return refuse(429, "muitas requisições")
            key = self.headers.get("Sec-WebSocket-Key", "")
            if "websocket" not in self.headers.get("Upgrade", "").lower() or not key or self.headers.get("Sec-WebSocket-Version") != "13":
                return refuse(400, "requisição WebSocket inválida")
            origin = self.headers.get("Origin", "")
            if origin and origin.split("://", 1)[-1].rstrip("/") != self.headers.get("Host", ""):
                return refuse(403, "origem não permitida")
            ticket = dict(p.split("=", 1) for p in qs.split("&") if "=" in p).get("ticket", "")
            try:
                sess = panel.terminal_session(ticket, self._ip)
            except PanelError as e:
                return refuse(e.status, str(e))
            self._uid = sess.user
            self.send_response(101, "Switching Protocols")
            self.send_header("Upgrade", "websocket")
            self.send_header("Connection", "Upgrade")
            self.send_header("Sec-WebSocket-Accept", websocket.accept_key(key))
            self.end_headers()
            self.wfile.flush()
            self.close_connection = True
            ws = websocket.WebSocket(self.rfile, self.wfile)

            def abort():
                try:
                    self.connection.shutdown(socket.SHUT_RDWR)
                except OSError:
                    pass
            try:
                panel.terminal_run(sess, ws, abort)
            except Exception:  # noqa: BLE001
                errlog.error("terminal sessão=%s", sess.id, exc_info=True)

        def _logo(self):
            r = panel.brand_logo_file()
            if not r:
                return self._send(404, {"error": "sem logo"})
            data, ct = r
            self.send_response(200)
            self.send_header("Content-Type", ct)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "public, max-age=86400")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Content-Security-Policy", "default-src 'none'; style-src 'unsafe-inline'; sandbox")
            self.end_headers()
            self.wfile.write(data)

        def _static(self, path):
            rel = "index.html" if path in ("/", "") else path.lstrip("/")
            f = (STATIC / rel).resolve()
            if not f.is_relative_to(STATIC.resolve()) or not f.is_file():
                f = STATIC / "index.html"
            ctype = mimetypes.guess_type(str(f))[0] or "application/octet-stream"
            body = f.read_bytes()
            if f.name == "index.html":
                body = body.decode().replace("<!--BRAND-->", panel.brand_head()).encode()
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "no-cache")
                self.send_header("X-Content-Type-Options", "nosniff")
                self.send_header("X-Frame-Options", "DENY")
                self.send_header("Referrer-Policy", "no-referrer")
                self.send_header("Content-Security-Policy", panel.csp())
                self.end_headers()
                return self.wfile.write(body)
            etag = '"' + hashlib.sha1(body, usedforsecurity=False).hexdigest()[:16] + '"'
            if self.headers.get("If-None-Match") == etag:
                self.send_response(304)
                self.send_header("ETag", etag)
                self.send_header("Cache-Control", "public, max-age=60, must-revalidate")
                self.send_header("Content-Length", "0")
                return self.end_headers()
            self._cache_hdrs = {"ETag": etag, "Cache-Control": "public, max-age=60, must-revalidate"}
            self._send(200, body, ctype)

        def do_GET(self): self._handle("GET")
        def do_POST(self): self._handle("POST")
        def do_PUT(self): self._handle("PUT")
        def do_PATCH(self): self._handle("PATCH")
        def do_DELETE(self): self._handle("DELETE")

    return H


def make_metrics_handler(panel: Panel):
    """Listener separado que só serve /metrics e /healthz (para o Prometheus em container alcançar o painel sem expor a interface)."""
    import hmac

    class M(BaseHTTPRequestHandler):
        server_version = "TerabitsMetrics"
        sys_version = ""

        def log_message(self, *a):
            pass

        def _out(self, code, body, ctype="text/plain"):
            data = body.encode()
            self.send_response(code); self.send_header("Content-Type", ctype); self.send_header("Content-Length", str(len(data))); self.end_headers(); self.wfile.write(data)

        def do_GET(self):
            if self.path == "/healthz":
                return self._out(200, "ok")
            if self.path.split("?")[0] != "/metrics":
                return self._out(404, "not found")
            tok = self.headers.get("Authorization", "")[7:]
            if not tok or not hmac.compare_digest(tok, panel.metrics_token()):
                return self._out(401, "token de métricas inválido")
            self._out(200, panel.prometheus_text(), "text/plain; version=0.0.4")

        def do_POST(self):
            if self.path.split("?")[0] != "/alertmanager/webhook":
                return self._out(404, "not found")
            tok = self.headers.get("Authorization", "")[7:]
            if not tok or not hmac.compare_digest(tok, panel.metrics_token()):
                return self._out(401, "token de métricas inválido")
            n = int(self.headers.get("Content-Length") or 0)
            if n > MAX_BODY:
                return self._out(413, "corpo grande demais")
            try:
                res = panel.alertmanager_webhook(json.loads(self.rfile.read(n) or b"{}"))
            except PanelError as e:
                return self._out(e.status, str(e))
            except ValueError:
                return self._out(400, "JSON inválido")
            self._out(200, json.dumps(res), "application/json")
    return M


def serve_metrics(panel: Panel):
    if not (panel.cfg.metrics_bind and panel.cfg.metrics_port):
        return None
    srv = ThreadingHTTPServer((panel.cfg.metrics_bind, panel.cfg.metrics_port), make_metrics_handler(panel))
    srv.daemon_threads = True
    return srv


def _in(ip, net):
    import ipaddress
    try:
        return ipaddress.ip_address(ip) in net
    except ValueError:
        return False


SESSION_PATHS = {"/api/login/mfa", "/api/login/otp", "/api/auth/google/finish"}


def serve(panel: Panel, bind=None, port=None):
    srv = ThreadingHTTPServer((bind or panel.cfg.bind, port if port is not None else panel.cfg.port), make_handler(panel))
    srv.daemon_threads = True
    srv.is_tls = False
    if panel.cfg.tls_cert and panel.cfg.tls_key:
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        ctx.minimum_version = ssl.TLSVersion.TLSv1_2
        ctx.load_cert_chain(panel.cfg.tls_cert, panel.cfg.tls_key)
        srv.socket = ctx.wrap_socket(srv.socket, server_side=True)
        srv.is_tls = True
    return srv
