"""Consumo dos containers lido direto do Docker deste computador, sem abrir o comando `docker`.

`docker stats` espera até 2 s para comparar duas medidas a cada chamada. Aqui a medida é comparada com a da leitura anterior, então a resposta
sai na hora e a CPU é a média do intervalo todo, não a de um instante. Só leitura: nada é criado nem alterado por este caminho.
"""
import http.client
import json
import socket
import threading
import time
from typing import Any

ONE_SHOT = (1, 41)          # Docker 20.10: antes disso cada container demoraria 1 s para responder
FIRST_WAIT, FRESH, STALE = 0.5, 1, 300


class _UnixConnection(http.client.HTTPConnection):
    def __init__(self, path) -> None:
        super().__init__("localhost", timeout=10)
        self.path = path

    def connect(self) -> None:
        self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.sock.settimeout(self.timeout)
        self.sock.connect(self.path)


def used_mb(memory):
    """A conta do `docker stats`: sem o cache de arquivos que o sistema devolve quando precisar."""
    usage, st = memory.get("usage") or 0, memory.get("stats") or {}
    cache = st.get("total_inactive_file", st.get("inactive_file")) or 0
    return round((usage - cache if cache < usage else usage) / 1048576, 1)


class ContainerStats:
    def __init__(self, path) -> None:
        self.path = path
        self._lock = threading.Lock()
        self._before = {}           # id do container: (quando, nanossegundos de CPU desde que ligou)
        self._last: tuple[float, dict[Any, Any]] = (0, {})        # (quando, resultado)

    def _measure(self, conn, cid) -> tuple[float, Any, Any] | None:
        """(quando, CPU acumulada, memória) ou None se o container saiu do ar no meio da leitura."""
        conn.request("GET", f"/containers/{cid}/stats?stream=false&one-shot=1")
        res = conn.getresponse()
        body = json.loads(res.read())
        return (time.monotonic(), (body.get("cpu_stats") or {}).get("cpu_usage", {}).get("total_usage") or 0, used_mb(body.get("memory_stats") or {})) if res.status == 200 else None

    def read(self):
        """{nome: (CPU em % de um núcleo, memória em MB)}, ou None quando este Docker não sabe responder na hora."""
        with self._lock:
            if self._last[1] and time.monotonic() - self._last[0] < FRESH:
                return self._last[1]
            conn = _UnixConnection(self.path)
            try:
                conn.request("GET", "/containers/json")
                res = conn.getresponse()
                running = json.loads(res.read())
                version = tuple(int(x) for x in (res.getheader("Api-Version") or "0").split("."))
                if res.status != 200 or version < ONE_SHOT:
                    return None
                now = {c["Id"]: self._measure(conn, c["Id"]) for c in running}
                old = {i: b for i, b in self._before.items() if time.monotonic() - b[0] < STALE}
                new = [i for i, m in now.items() if m and i not in old]
                if new:             # container que ainda não tinha sido medido: duas medidas próximas
                    old.update({i: now[i] for i in new})
                    time.sleep(FIRST_WAIT)
                    now.update({i: self._measure(conn, i) for i in new})
            finally:
                conn.close()
            out = {}
            for c in running:
                m, b = now[c["Id"]], old.get(c["Id"])
                if m and b:
                    out[c["Names"][0].lstrip("/")] = (round(max(0, m[1] - b[1]) / 1e7 / max(m[0] - b[0], 0.001), 2), m[2])
            self._before = {i: m for i, m in now.items() if m}
            self._last = (time.monotonic(), out)
            return out
