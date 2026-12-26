"""Pessoas com o painel aberto: cada tela refaz os próprios pedidos a cada 15 segundos, como o navegador."""
import asyncio
import time

EVERY = 15
SCREENS = {
    "Aplicações": ("/api/apps", "/api/services/on-air"),
    "Resumo": ("/api/apps/1", "/api/apps/1/summary"),
    "Monitoramento": ("/api/monitoring?hours=6",),
    "Pipelines": ("/api/apps/1", "/api/apps/1/deployments"),
}
MIX = ["Aplicações"] * 3 + ["Resumo"] * 4 + ["Monitoramento"] * 2 + ["Pipelines"]


def percentile(values, q):
    return sorted(values)[min(len(values) - 1, int(len(values) * q))] if values else 0.0


class Client:
    """HTTP/1.1 com conexão reaproveitada, o mínimo para não gastar o processador do teste."""

    def __init__(self, port, token):
        self.port, self.token, self.reader, self.writer = port, token, None, None

    async def get(self, path):
        for attempt in (1, 2):              # o painel fecha a conexão parada; aí abre outra
            try:
                if not self.writer:
                    self.reader, self.writer = await asyncio.open_connection("127.0.0.1", self.port)
                self.writer.write(f"GET {path} HTTP/1.1\r\nHost: 127.0.0.1\r\nAuthorization: Bearer {self.token}\r\nAccept-Encoding: gzip\r\n\r\n".encode())
                head = (await self.reader.readuntil(b"\r\n\r\n")).decode("latin-1").lower()
                await self.reader.readexactly(int(head.split("content-length:")[1].split("\r\n")[0]))
                if "connection: close" in head:
                    self.close()
                return int(head.split()[1])
            except (OSError, asyncio.IncompleteReadError):
                self.close()
                if attempt == 2:
                    return 0

    def close(self):
        if self.writer:
            self.writer.close()
        self.reader = self.writer = None


async def _run(port, tokens, people, seconds, warmup):
    times, bad, begin = [], [], time.monotonic()

    async def ask(client, path):
        t0 = time.monotonic()
        try:
            status = await asyncio.wait_for(client.get(path), 30)
        except TimeoutError:
            client.close()
            status = 0
        if t0 - begin >= warmup:
            times.append(time.monotonic() - t0)
            if status != 200:
                bad.append((path, status))

    async def person(i):
        clients = [Client(port, tokens[i % len(tokens)]) for _ in range(2)]
        await asyncio.sleep(i / people * EVERY)
        while True:
            await asyncio.gather(*(ask(c, p) for c, p in zip(clients, SCREENS[MIX[i % len(MIX)]])))
            await asyncio.sleep(EVERY)
    tasks = [asyncio.create_task(person(i)) for i in range(people)]
    await asyncio.sleep(seconds)
    for t in tasks:
        t.cancel()
    await asyncio.gather(*tasks, return_exceptions=True)
    return times, bad


def measure(panel, tokens, people, seconds=30, warmup=8):
    cpu = panel.cpu_seconds()
    times, bad = asyncio.run(_run(panel.port, tokens, people, seconds, warmup))
    return {"people": people, "requests": len(times), "errors": len(bad), "p50_ms": percentile(times, .5) * 1000, "p95_ms": percentile(times, .95) * 1000,
            "p99_ms": percentile(times, .99) * 1000, "cpu_pct": 100 * (panel.cpu_seconds() - cpu) / seconds, "memory_mb": panel.memory_mb()}
