"""Conversa entre o painel e as máquinas de build, passando por um Redis (farm.py e builder.py).

O Redis só carrega: tudo vai cifrado e assinado com PANEL_QUEUE_KEY, que ele não conhece. Quem invadir o Redis não lê o código nem consegue
mandar construir ou devolver uma imagem trocada. Arquivos passam em pedaços, e quem envia espera quem recebe, então o Redis guarda poucos MB
por vez, não importa o tamanho da imagem."""
import contextlib
import hashlib
import json
import os
import socket
import ssl
import threading
import time
from urllib.parse import unquote, urlsplit
from typing import Any

from . import halt, legacy
from .vault import AESGCM, VaultError, _unb64, require_aes

PIECE = 1 << 20              # de um arquivo
WINDOW = 8                   # pedaços à espera no Redis
ALIVE_SECONDS = 20           # sem sinal do outro lado por este tempo, ele caiu
KEEP_SECONDS = 600           # nada fica no Redis para sempre
REPLY_SECONDS = 10


class Lost(Exception):
    """O outro lado, ou o próprio Redis, parou de responder."""


class Redis:
    """Só o que é usado aqui, com a biblioteca padrão. Uma conexão, um pedido por vez."""

    def __init__(self, url) -> None:
        u = urlsplit(url)
        if u.scheme not in ("redis", "rediss") or not u.hostname:
            raise ValueError("PANEL_REDIS_URL deve ser redis://[usuario:senha@]servidor[:porta][/banco] (rediss:// com TLS)")
        self.u, self.lock = u, threading.Lock()
        self.sock: Any = None
        self.file: Any = None

    def _open(self) -> None:
        sock = socket.create_connection((self.u.hostname, self.u.port or 6379), timeout=REPLY_SECONDS)
        sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        if self.u.scheme == "rediss":
            sock = ssl.create_default_context().wrap_socket(sock, server_hostname=self.u.hostname)
        self.sock, self.file = sock, sock.makefile("rb")
        if self.u.password:
            self._ask("AUTH", *([unquote(self.u.username)] if self.u.username else []), unquote(self.u.password))
        if self.u.path.strip("/"):
            self._ask("SELECT", self.u.path.strip("/"))

    def close(self) -> None:
        for x in (self.file, self.sock):
            with contextlib.suppress(OSError, AttributeError):
                x.close()
        self.sock = self.file = None

    def _ask(self, *args):
        parts = [a if isinstance(a, bytes) else str(a).encode() for a in args]
        self.sock.sendall(b"*%d\r\n" % len(parts) + b"".join(b"$%d\r\n%s\r\n" % (len(p), p) for p in parts))
        return self._read()

    def _read(self):
        line = self.file.readline()
        if not line.endswith(b"\r\n"):
            raise OSError("o Redis fechou a conexão")
        kind, rest = line[:1], line[1:-2]
        if kind == b"-":
            raise RuntimeError(rest.decode(errors="replace"))
        if kind == b":":
            return int(rest)
        if kind == b"+":
            return rest
        n = int(rest)
        if n < 0:
            return None
        if kind == b"*":
            return [self._read() for _ in range(n)]
        data = self.file.read(n + 2)
        if len(data) != n + 2:
            raise OSError("o Redis fechou a conexão")
        return data[:-2]

    def __call__(self, *args, wait=0):
        """`wait`: segundos que o próprio comando pode demorar (BLPOP)."""
        with self.lock:
            try:
                if not self.sock:
                    self._open()
                self.sock.settimeout(REPLY_SECONDS + wait)
                return self._ask(*args)
            except RuntimeError as e:
                self.close()
                raise Lost(f"o Redis recusou: {e}") from None
            except (OSError, ValueError) as e:
                self.close()
                raise Lost(f"o Redis não responde: {e}") from None


class Sealer:
    def __init__(self, key) -> None:
        require_aes()
        try:
            raw = _unb64(key.strip())
        except ValueError:
            raw = b""
        if len(raw) != 32:
            raise VaultError("PANEL_QUEUE_KEY inválida: gere com python3 -m panel builder --key e use a mesma no painel e nas máquinas")
        self.aes, self.space = AESGCM(raw), legacy.QUEUE + ":" + hashlib.sha256(b"fila" + raw).hexdigest()[:10]      # vários painéis cabem no mesmo Redis

    def seal(self, data, where):
        nonce = os.urandom(12)
        return nonce + self.aes.encrypt(nonce, data, where.encode())

    def open(self, blob, where):
        """`where` amarra a mensagem ao lugar dela: copiada para outra conversa ou fora de ordem, ela não abre."""
        try:
            return self.aes.decrypt(blob[:12], blob[12:], where.encode())
        except Exception:  # noqa: BLE001 - a biblioteca tem erros próprios
            raise Lost("chegou uma mensagem que não foi escrita com a nossa chave") from None


class Channel:
    """Conversa de uma publicação. `me`/`peer`: "painel" ou "maquina"."""

    def __init__(self, url, sealer, sid, me, peer) -> None:
        self.sealer, self.sid, self.me, self.peer = sealer, sid, me, peer
        self.base = f"{sealer.space}:{sid}"
        self.redis, self.pulse = Redis(url), Redis(url)
        self.sent = self.got = 0
        self.closed, self.seen_at = threading.Event(), time.monotonic()
        self._beat()
        threading.Thread(target=self._pulse, daemon=True, name=f"sinal-{sid}").start()

    def _beat(self) -> None:
        self.pulse("SET", f"{self.base}:{self.me}", "1", "EX", ALIVE_SECONDS)
        if self.pulse("EXISTS", f"{self.base}:{self.peer}"):
            self.seen_at = time.monotonic()

    def _pulse(self) -> None:
        while not self.closed.wait(ALIVE_SECONDS / 5):
            with contextlib.suppress(Lost):
                self._beat()

    def _check(self) -> None:
        if time.monotonic() - self.seen_at > ALIVE_SECONDS:
            raise Lost("parou de responder")

    def close(self) -> None:
        self.closed.set()
        with contextlib.suppress(Lost):
            self.pulse("DEL", f"{self.base}:{self.me}", f"{self.base}:para-{self.me}")
        self.redis.close()
        self.pulse.close()

    def _push(self, data) -> None:
        key = f"{self.base}:para-{self.peer}"
        while self.redis("LLEN", key) >= WINDOW:
            self._check()
            time.sleep(0.01)
        self.redis("RPUSH", key, self.sealer.seal(data, f"{key}:{self.sent}"))
        self.redis("EXPIRE", key, KEEP_SECONDS)
        self.sent += 1

    def _pop(self):
        key = f"{self.base}:para-{self.me}"
        while True:
            hit = self.redis("BLPOP", key, 1, wait=1)
            if hit:
                self.seen_at = time.monotonic()
                data = self.sealer.open(hit[1], f"{key}:{self.got}")
                self.got += 1
                return data
            self._check()
            halt.check()

    def send(self, message) -> None:
        self._push(json.dumps(message).encode())

    def recv(self):
        return json.loads(self._pop())

    def send_file(self, reader) -> None:
        while piece := reader.read(PIECE):
            self._push(piece)
        self._push(b"")

    def recv_file(self, writer) -> bool:
        """Consome tudo mesmo se quem grava desistir, para a conversa continuar no lugar certo."""
        broken = False
        while piece := self._pop():
            if not broken:
                try:
                    writer.write(piece)
                except OSError:
                    broken = True
        return not broken
