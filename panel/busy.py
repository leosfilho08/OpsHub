"""Quem está usando o processador do servidor, com o nome que a pessoa conhece: a aplicação, o banco, a varredura de uma publicação.

Lê /proc duas vezes, com um segundo no meio, e só quando o uso passou do limite: em dias normais, isto não roda. Um processo de container diz
de qual container é pelo cgroup. No Docker Desktop os containers ficam dentro de uma máquina virtual; aí vale a leitura do próprio Docker."""
import os
import re
import time
from typing import Any

from .area import Area
from .imagescan import SCAN_NAME

SHOWN, SMALL = 3, 5                 # quantos aparecem, e a partir de quantos % do servidor
CONTAINER = re.compile(r"(?:docker[-/]|containers?/)([0-9a-f]{64})")
VM = ("qemu-system", "com.docker", "vmmem", "virtiofsd")
DOCKER = ("dockerd", "containerd", "docker-proxy", "docker", "buildkitd", "unpigz", "pigz")
PUBLISHING = "publicação"
ADVICE = {
    PUBLISHING: "Costuma passar quando a publicação termina.",
    "app": "Se continuar, veja o consumo dela em Métricas e ajuste o limite em Configurar, Pipeline.",
    "database": "Se continuar, veja se alguma consulta ou importação está presa.",
    "service": "Se continuar, veja o serviço em Catálogo, Instalados.",
}


def _ticks() -> dict[Any, Any]:
    out = {}
    for pid in filter(str.isdigit, os.listdir("/proc")):
        try:
            with open(f"/proc/{pid}/stat") as f:
                text = f.read()
        except OSError:             # terminou no meio da leitura
            continue
        rest = text.rpartition(")")[2].split()
        out[pid] = (text[text.index("(") + 1:text.rindex(")")], int(rest[1]), int(rest[11]) + int(rest[12]))
    return out


def _cgroup(pid):
    try:
        with open(f"/proc/{pid}/cgroup") as f:
            return f.read()
    except OSError:
        return ""


def read_busy(wait=1.0) -> list[Any]:
    """[(nome do processo, id do container ou "", % do servidor, é deste painel, é de um build)], do que mais usa para o que menos usa."""
    try:
        before, t0 = _ticks(), time.monotonic()
        time.sleep(wait)
        after, dt = _ticks(), time.monotonic() - t0
        mine, scale = {str(os.getpid()), str(os.getppid())}, 100 / (os.sysconf("SC_CLK_TCK") * dt * (os.cpu_count() or 1))
        rows = []
        for pid, (name, parent, used) in after.items():
            pct = (used - before[pid][2] if pid in before else used) * scale
            if pct >= 0.5:
                group = _cgroup(pid)
                m = CONTAINER.search(group)
                rows.append((name, m[1] if m else "", pct, pid in mine or str(parent) == str(os.getpid()), "buildkit" in group))
        return sorted(rows, key=lambda r: -r[2])
    except (OSError, ValueError, IndexError):
        return []


class BusyMixin(Area):
    busy_reader = staticmethod(read_busy)

    def busy_now(self) -> list[dict[str, Any]]:
        """[{"name", "kind", "pct"}] de quem mais usa o processador deste servidor. `pct` é parte do servidor inteiro."""
        rows, total = self.busy_reader(), {}
        if any(r[1] for r in rows):
            ids = {c["id"]: c["name"] for c in self.engine.list_containers()}
        else:
            ids = {}
        known = self.p.machines._owner_map()

        def add(who, pct) -> None:
            total[who] = total.get(who, 0) + pct
        for name, cid, pct, mine, build in rows:
            if cid:
                add(self._busy_name(ids.get(cid[:12], ""), known), pct)
            elif build:
                add(("build de uma aplicação", PUBLISHING), pct)
            elif mine:
                add(("o próprio painel", "panel"), pct)
            elif name.startswith(VM):
                inside = {n: c / (os.cpu_count() or 1) for n, (c, _) in self.engine.stats().items()}
                for n, c in inside.items():
                    add(self._busy_name(n, known), c)
                add(("Docker Desktop (builds e downloads)", "docker"), max(0, pct - sum(inside.values())))
            elif name.startswith(DOCKER):
                add(("Docker (baixando ou montando imagens)", "docker"), pct)
            else:
                add((f"programa {name}", "program"), pct)
        top = sorted(total.items(), key=lambda x: -x[1])[:SHOWN]
        return [{"name": name, "kind": kind, "pct": round(pct)} for (name, kind), pct in top if pct >= SMALL]

    def _busy_name(self, container, known):
        if container.startswith(SCAN_NAME):
            return "varredura de vulnerabilidades", PUBLISHING
        if container.startswith("tb-ferramenta-"):
            return "Git, Ansible ou OpenTofu", PUBLISHING
        if container.startswith("tb-testes-"):
            return "testes de uma aplicação", PUBLISHING
        owner = known.get(container)
        if owner:
            return ("banco " if owner["kind"] == "database" else "") + owner["name"], owner["kind"]
        for a in self.db.q("SELECT name, slug, kind FROM apps ORDER BY LENGTH(slug) DESC"):
            if container in (f"tb-{a['slug']}-teste", f"tb-{a['slug']}-etapa"):
                return f"testes de {a['name']}", PUBLISHING
            if container.startswith((f"tb-{a['slug']}-", f"tb-{a['slug']}.")):
                return a["name"], "app"
        return f"container {container}" if container else "um container que já saiu", "container"


def busy_text(busy) -> str:
    """"Quem mais usa agora: varredura de vulnerabilidades (62%), loja (14%). Costuma passar…"."""
    if not busy:
        return ""
    return "Quem mais usa agora: " + ", ".join(f"{b['name']} ({b['pct']}%)" for b in busy) + ". " + ADVICE.get(busy[0]["kind"], "")
