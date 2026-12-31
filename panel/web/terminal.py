"""O WebSocket do terminal: a ponte entre a conexão, que vive no laço do servidor, e a sessão, que vive em uma linha de execução própria."""
import asyncio
import threading
from typing import Any
from urllib.parse import parse_qsl

from starlette.requests import Request
from starlette.websockets import WebSocket, WebSocketDisconnect

from ..errors import PanelError
from . import replies
from .gate import same_origin

TEXT, BINARY = 0x1, 0x2


class Closed(Exception):
    pass


class TerminalSocket:
    """A conexão como o terminal a usa: chamadas que esperam, feitas de qualquer linha de execução."""

    def __init__(self, ws, loop) -> None:
        self.ws, self.loop, self.closed, self.waiting, self.lock = ws, loop, False, set(), threading.Lock()

    def _do(self, make):
        with self.lock:
            if self.closed:
                raise Closed
            job = asyncio.run_coroutine_threadsafe(make(), self.loop)
            self.waiting.add(job)
        try:
            return job.result()
        except (asyncio.CancelledError, WebSocketDisconnect, RuntimeError, OSError) as e:
            raise Closed from e
        finally:
            self.waiting.discard(job)

    def send_bytes(self, data) -> None:
        self._do(lambda: self.ws.send_bytes(data))

    def send_text(self, text) -> None:
        self._do(lambda: self.ws.send_text(text))

    def recv(self) -> tuple[Any, Any]:
        """(tipo, conteúdo) da próxima mensagem."""
        message = self._do(self.ws.receive)
        if message["type"] == "websocket.disconnect":
            raise Closed
        return (BINARY, message["bytes"]) if message.get("bytes") is not None else (TEXT, message.get("text") or "")

    def close(self, code=1000, reason="") -> None:
        try:
            self._do(lambda: self.ws.close(code, reason))
        except Closed:
            pass

    def abort(self) -> None:
        """Solta quem estiver esperando a conexão, sem depender da outra ponta."""
        with self.lock:
            self.closed = True
            for job in list(self.waiting):
                job.cancel()


def register(app, panel, limits, errors) -> None:
    @app.websocket("/ws/terminal")
    async def terminal(ws: WebSocket):
        """A autenticação é o ticket de uso único: navegadores não enviam cabeçalhos próprios no WebSocket."""
        visit = ws.scope["state"]["visit"]

        async def refuse(code, message) -> None:
            await ws.send_denial_response(replies.error(visit, code, message))
        if not limits.public.hit(visit.ip):
            return await refuse(429, "muitas requisições")
        if not same_origin(visit.headers):
            return await refuse(403, "origem não permitida")
        ticket = dict(parse_qsl(ws.scope["query_string"].decode("latin-1"))).get("ticket", "")
        try:
            sess = await asyncio.to_thread(panel.machines.terminal_session, ticket, visit.ip)
        except PanelError as e:
            return await refuse(e.status, str(e))
        visit.uid = sess.user
        await ws.accept()
        loop, over = asyncio.get_running_loop(), asyncio.Event()
        line = TerminalSocket(ws, loop)

        def run() -> None:
            try:
                panel.machines.terminal_run(sess, line, line.abort)
            except Exception:  # noqa: BLE001
                errors.error("terminal sessão=%s", sess.id, exc_info=True)
            finally:
                line.abort()
                loop.call_soon_threadsafe(over.set)
        threading.Thread(target=run, daemon=True).start()        # fora do grupo que atende as telas: um terminal pode ficar horas aberto
        await over.wait()

    @app.get("/ws/terminal", include_in_schema=False)
    def not_a_websocket(request: Request):
        return replies.error(request.state.visit, 400, "requisição WebSocket inválida")
