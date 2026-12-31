"""WebSocket mínimo (RFC 6455) sobre o BaseHTTPRequestHandler, sem dependências: handshake, quadros mascarados do cliente, ping/pong, fechamento."""
import base64
import hashlib
import struct
import threading
from typing import Any

GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"
TEXT, BINARY, CLOSE, PING, PONG = 0x1, 0x2, 0x8, 0x9, 0xA
MAX_PAYLOAD = 256 * 1024


class WSClosed(Exception):
    pass


def accept_key(key: str) -> str:
    return base64.b64encode(hashlib.sha1((key + GUID).encode(), usedforsecurity=False).digest()).decode()


class WebSocket:
    def __init__(self, rfile, wfile) -> None:
        self.r, self.w = rfile, wfile
        self._lock = threading.Lock()
        self.closed = False

    # ------------------------------------------------------------------ envio
    def _send(self, opcode, payload: bytes) -> None:
        n = len(payload)
        head = bytes([0x80 | opcode])
        if n < 126:
            head += bytes([n])
        elif n < 65536:
            head += bytes([126]) + struct.pack(">H", n)
        else:
            head += bytes([127]) + struct.pack(">Q", n)
        with self._lock:
            if self.closed and opcode != CLOSE:
                raise WSClosed()
            try:
                self.w.write(head + payload)
                self.w.flush()
            except (OSError, ValueError) as e:
                self.closed = True
                raise WSClosed() from e

    def send_bytes(self, data: bytes) -> None:
        self._send(BINARY, data)

    def send_text(self, text: str) -> None:
        self._send(TEXT, text.encode())

    def close(self, code=1000, reason="") -> None:
        if self.closed:
            return
        try:
            self._send(CLOSE, struct.pack(">H", code) + reason.encode()[:100])
        except WSClosed:
            pass
        self.closed = True

    # ---------------------------------------------------------------- recepção
    def _read(self, n):
        buf = b""
        while len(buf) < n:
            chunk = self.r.read(n - len(buf))
            if not chunk:
                raise WSClosed()
            buf += chunk
        return buf

    def recv(self) -> tuple[Any, Any]:
        """Devolve (opcode, bytes) de uma mensagem completa de texto/binário; responde ping e trata fechamento."""
        data, op0 = b"", None
        while True:
            b1, b2 = self._read(2)
            fin, opcode = b1 & 0x80, b1 & 0x0F
            if b1 & 0x70:
                self.close(1002, "extensões não suportadas")
                raise WSClosed()
            if not b2 & 0x80:       # o cliente é obrigado a mascarar
                self.close(1002, "quadro sem máscara")
                raise WSClosed()
            n = b2 & 0x7F
            if n == 126:
                n = struct.unpack(">H", self._read(2))[0]
            elif n == 127:
                n = struct.unpack(">Q", self._read(8))[0]
            if n > MAX_PAYLOAD:
                self.close(1009, "mensagem grande demais")
                raise WSClosed()
            mask = self._read(4)
            raw = self._read(n) if n else b""
            payload = bytes(c ^ mask[i % 4] for i, c in enumerate(raw)) if n else b""
            if opcode == PING:
                self._send(PONG, payload)
                continue
            if opcode == PONG:
                continue
            if opcode == CLOSE:
                self.close()
                raise WSClosed()
            if opcode in (TEXT, BINARY):
                op0, data = opcode, payload
            elif opcode == 0x0 and op0 is not None:
                data += payload
            else:
                self.close(1002, "quadro inválido")
                raise WSClosed()
            if len(data) > MAX_PAYLOAD:
                self.close(1009, "mensagem grande demais")
                raise WSClosed()
            if fin:
                return op0, data
