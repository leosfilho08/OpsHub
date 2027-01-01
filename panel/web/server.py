"""O programa que escuta a porta (uvicorn), com a mesma forma dos servidores da biblioteca padrão: `serve_forever`, `shutdown` e `server_port`."""
import asyncio
import contextlib
import socket
import ssl
import threading
from collections.abc import Iterator

import anyio.to_thread
import h11
import uvicorn
from uvicorn.protocols.http.h11_impl import H11Protocol

IDLE_SECONDS = 65            # conexão parada é fechada; precisa ser maior que o intervalo das telas que se atualizam (15 s)
WORKERS = 120                # pedidos atendidos ao mesmo tempo; os que esperam o Docker ou o Git seguram um lugar
MAX_MESSAGE = 256 * 1024     # do terminal
TICK_SECONDS = 1


class PatientProtocol(H11Protocol):
    """O uvicorn só conta o tempo entre um pedido e outro. Aqui, quem conecta e não termina o cabeçalho também é desligado."""

    def connection_made(self, transport) -> None:
        super().connection_made(transport)
        self._wait()

    def data_received(self, data) -> None:
        super().data_received(data)
        if self.conn.their_state is h11.IDLE and self.conn.our_state is h11.IDLE:
            self._wait()

    def _wait(self) -> None:
        if self.timeout_keep_alive_task is None and not self.transport.is_closing():
            self.timeout_keep_alive_task = self.loop.call_later(self.timeout_keep_alive, self.timeout_keep_alive_handler)


class _Uvicorn(uvicorn.Server):
    """Sem tomar os sinais do processo (quem encerra é o cli.py) e acordando uma vez por segundo, e não dez."""

    def __init__(self, config, owner) -> None:
        super().__init__(config)
        self.owner = owner

    @contextlib.contextmanager
    def capture_signals(self) -> Iterator[None]:
        yield

    async def startup(self, sockets=None) -> None:
        anyio.to_thread.current_default_thread_limiter().total_tokens = WORKERS
        self.owner.loop, self.owner.stop = asyncio.get_running_loop(), asyncio.Event()
        await super().startup(sockets)

    async def main_loop(self) -> None:
        while not self.should_exit:
            await self.on_tick(0)
            self.owner.service_actions()
            with contextlib.suppress(TimeoutError, asyncio.TimeoutError):
                await asyncio.wait_for(self.owner.stop.wait(), TICK_SECONDS)


class PanelServer:
    def __init__(self, app, bind, port, cert="", key="") -> None:
        family = socket.AF_INET6 if ":" in bind else socket.AF_INET
        self.socket = socket.create_server((bind, port), family=family, backlog=512)
        self.socket.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)        # as conexões herdam; sem isto cada resposta esperava 40 ms pelo resto do pacote
        self.server_address = self.socket.getsockname()
        self.server_port, self.is_tls = self.server_address[1], bool(cert and key)
        self.loop = self.stop = None
        self.done, self.started = threading.Event(), False
        config = uvicorn.Config(app, http=PatientProtocol, ws="wsproto", loop="asyncio", lifespan="off", log_config=None, log_level="error", access_log=False, proxy_headers=False,
                                server_header=False, headers=[("Server", "Opsteira")], timeout_keep_alive=IDLE_SECONDS, timeout_graceful_shutdown=5, ws_max_size=MAX_MESSAGE,
                                ws_per_message_deflate=False, ssl_certfile=cert or None if self.is_tls else None, ssl_keyfile=key or None if self.is_tls else None)
        config.load()
        if self.is_tls:
            config.ssl.minimum_version = ssl.TLSVersion.TLSv1_2      # type: ignore[union-attr]
        self.uvicorn = _Uvicorn(config, self)

    def service_actions(self) -> None:
        """Chamada uma vez por segundo enquanto o servidor atende."""

    def serve_forever(self) -> None:
        self.started = True
        try:
            self.uvicorn.run(sockets=[self.socket])
        finally:
            self.done.set()

    def shutdown(self) -> None:
        """Para de atender e espera terminar o que já estava em andamento."""
        self.uvicorn.should_exit = True
        if self.loop:
            with contextlib.suppress(RuntimeError):          # o laço já fechou
                self.loop.call_soon_threadsafe(self.stop.set)
        if self.started:
            self.done.wait(10)

    def server_close(self) -> None:
        self.socket.close()
