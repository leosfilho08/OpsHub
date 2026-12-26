"""Quanto cada parte do painel gasta: memória por etapa da abertura e processador de cada rotina de fundo."""
import re
import subprocess
import sys
import time
from pathlib import Path

from .process import ROOT

STEPS = """
import sys
def rss():
    return int(next(x for x in open('/proc/self/status') if x.startswith('VmRSS')).split()[1]) / 1024
print('Python vazio', rss())
import panel.service, panel.api
print('código do painel carregado', rss())
from panel.config import Config
p = panel.service.Panel(Config(data_dir=sys.argv[1], background=False))
print('banco e chaves abertos', rss())
s = panel.api.serve(p, '127.0.0.1', 0)
print('servidor HTTP pronto', rss())
"""


def memory(folder):
    out = subprocess.run([sys.executable, "-c", STEPS, str(folder)], cwd=ROOT, capture_output=True, text=True, check=True).stdout
    return [(m[1], float(m[2])) for m in re.finditer(r"^(.+) ([\d.]+)$", out, re.M)]


def routines(folder):
    """[(rotina, a cada quantos segundos, processador em ms, duração em ms, consultas)], da que mais gasta por hora para a que menos gasta."""
    from panel.config import Config
    from panel.service import Panel
    panel = Panel(Config(data_dir=folder, background=False))
    found = []

    class Catch:                                       # a lista de rotinas mora em start_background: aqui ela é lida, e não ligada
        def __init__(self, target=None, args=(), **_):
            if len(args) == 3:
                found.append(args[:2])

        def start(self):
            pass
    from panel import background
    real, background.threading = background.threading, type("T", (), {"Thread": Catch})
    try:
        panel.start_background()
    finally:
        background.threading = real
    out = []
    for fn, every in found:
        seen = []
        try:
            fn()                                       # a primeira vez prepara caches e não representa o dia a dia
            panel.db.conn.set_trace_callback(seen.append)
            cpu, wall = time.process_time(), time.perf_counter()
            fn()
            cpu, wall = time.process_time() - cpu, time.perf_counter() - wall
        except Exception as e:  # noqa: BLE001
            print(f"{fn.__name__}: {type(e).__name__}: {e}", file=sys.stderr)
            continue
        finally:
            panel.db.conn.set_trace_callback(None)
        out.append((fn.__name__, every, cpu * 1000, wall * 1000, len(seen)))
    panel.db.conn.close()
    return sorted(out, key=lambda r: -r[2] / r[1])


def containers():
    """Memória e processador dos programas que andam junto com o painel, se estiverem ligados."""
    r = subprocess.run(["docker", "stats", "--no-stream", "--format", "{{.Name}}\t{{.CPUPerc}}\t{{.MemUsage}}"], capture_output=True, text=True, timeout=60)
    rows = [x.split("\t") for x in r.stdout.splitlines()]
    return [(n, c, m.split(" /")[0]) for n, c, m in rows if re.search(r"tb-proxy|prometheus|grafana|alertmanager|cadvisor|node-exporter", n)]


def disk(folder):
    import sqlite3
    c = sqlite3.connect(Path(folder) / "panel.db")
    try:
        return [(n, b / 1e6) for n, b in c.execute("SELECT name, SUM(pgsize) b FROM dbstat GROUP BY name ORDER BY b DESC LIMIT 8")]
    except sqlite3.OperationalError:                   # SQLite sem dbstat: só o total
        return [("total", (Path(folder) / "panel.db").stat().st_size / 1e6)]
    finally:
        c.close()
