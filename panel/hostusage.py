"""Processador, memória e disco de outra máquina Linux: o comando que ela roda e a leitura da resposta."""
import re
from typing import Any

# Lê o contador do processador duas vezes, com 1 segundo no meio: uma leitura só não diz quanto está em uso agora.
READ = ("head -n1 /proc/stat; sleep 1; head -n1 /proc/stat; echo; cat /proc/meminfo; echo; cat /proc/loadavg /proc/uptime; echo; nproc; echo;"
        " df -Pk {root} 2>/dev/null || df -Pk /")
FOLDER = re.compile(r"^/[A-Za-z0-9._/-]*$")


def read_command(root):
    return READ.format(root=root if FOLDER.match(root or "") else "/")


def _cpu(line) -> tuple[Any, Any]:
    n = [int(x) for x in line.split()[1:]]
    return n[3] + (n[4] if len(n) > 4 else 0), sum(n[:8])


def parse_usage(text) -> dict[str, Any] | None:
    """A resposta de READ. None se a máquina não for Linux ou a resposta vier pela metade."""
    try:
        stat, mem, load, cores, disk = text.strip().split("\n\n")
        (i0, t0), (i1, t1) = map(_cpu, stat.splitlines()[-2:])
        m = {k: int(v.split()[0]) for k, v in (x.split(":", 1) for x in mem.splitlines() if ":" in x)}
        avg, up = load.splitlines()[:2]
        used, free = (int(x) for x in disk.splitlines()[-1].split()[-4:-2])          # usado + livre: parte do tamanho pode estar reservada ao sistema
        return {"cpu": round(100 * (1 - (i1 - i0) / max(1, t1 - t0)), 1), "load1": float(avg.split()[0]), "uptime": int(float(up.split()[0])), "cores": int(cores),
                "mem_total_mb": round(m["MemTotal"] / 1024, 1), "mem_used_mb": round((m["MemTotal"] - m.get("MemAvailable", m.get("MemFree", 0))) / 1024, 1),
                "disk_total_gb": round((used + free) / 2**20, 2), "disk_used_gb": round(used / 2**20, 2)}
    except (ValueError, IndexError, KeyError):
        return None
