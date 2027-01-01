"""Gerenciador dos containers Docker da máquina: lista TODOS (do painel e de terceiros), com ações e limites."""
import json
import re
import threading
import time
from typing import Any

from .area import Area

NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,127}$")
ACTIONS = {"start": "iniciado", "stop": "parado", "restart": "reiniciado", "pause": "pausado", "unpause": "retomado", "remove": "removido"}
MEM = re.compile(r"^\d{2,6}m$")
RESTART = ("no", "on-failure", "unless-stopped", "always")


STATS_TTL = 10


class DockerHostMixin(Area):
    _dstats: dict[str, Any] = {"data": {}, "at": 0.0, "busy": False}

    def _stats_cached(self):
        """`docker stats` leva 1-3 s; devolve o último resultado e renova em segundo plano (a tela nunca espera por ele)."""
        c = self._dstats
        if time.time() - c["at"] > STATS_TTL and not c["busy"]:
            def refresh() -> None:
                try:
                    c["data"], c["at"] = self.engine.stats(), time.time()
                finally:
                    c["busy"] = False
            c["busy"] = True
            if c["at"] == 0.0:       # primeira vez: espera um pouco para já mostrar CPU/memória
                t = threading.Thread(target=refresh, daemon=True)
                t.start()
                t.join(3)
            else:
                threading.Thread(target=refresh, daemon=True).start()
        return c["data"]

    def _owner_map(self) -> dict[Any, Any]:
        """container -> {kind, ref, name} para o que o painel gerencia."""
        m = {}
        for a in self.db.q("SELECT id,name,slug,compose_services FROM apps"):
            for c in json.loads(a["compose_services"] or "[]"):
                m[c["container"]] = {"kind": "app", "id": a["id"], "name": a["name"]}
            m[f"tb-{a['slug']}"] = {"kind": "app", "id": a["id"], "name": a["name"]}
            for r in self.db.q("SELECT idx FROM replicas WHERE app_id=? AND idx>0", (a["id"],)):
                m[f"tb-{a['slug']}-r{r['idx']}"] = {"kind": "app", "id": a["id"], "name": a["name"]}
        for d in self.db.q("SELECT id,name,container FROM databases"):
            m[d["container"]] = {"kind": "database", "id": d["id"], "name": d["name"]}
        for s in self.db.q("SELECT id,name,title,container FROM services"):
            m[s["container"]] = {"kind": "service", "id": s["id"], "name": s["title"] or s["name"]}
        m["tb-proxy"] = {"kind": "proxy", "id": 0, "name": "Proxy HTTPS (Caddy)"}
        m["tb-tunel"] = {"kind": "proxy", "id": 0, "name": "Túnel da Cloudflare"}
        return m

    def docker_overview(self) -> dict[str, Any]:
        ok, ver = self.engine.available()
        if not ok:
            return {"available": False, "detail": ver, "containers": [], "counts": {}}
        owners, stats = self._owner_map(), self._stats_cached()
        rows = []
        for c in self.engine.list_containers():
            cpu, mem = stats.get(c["name"], (None, None))
            managed = owners.get(c["name"]) or ({"kind": "monitoring", "id": 0, "name": "Monitoramento"} if c["labels"].get("com.docker.compose.project") == "monitoring" else None)
            rows.append({**c, "managed": managed, "cpu": cpu, "mem_mb": mem})
        rows.sort(key=lambda r: (r["managed"] is None, r["state"] != "running", r["name"]))
        counts = {"total": len(rows), "running": sum(r["state"] == "running" for r in rows), "paused": sum(r["state"] == "paused" for r in rows),
                  "stopped": sum(r["state"] not in ("running", "paused") for r in rows), "external": sum(r["managed"] is None for r in rows)}
        return {"available": True, "version": ver, "containers": rows, "counts": counts}

    def _container(self, name):
        if not NAME.match(name or ""):
            raise self.Error("nome de container inválido")
        for c in self.engine.list_containers():
            if c["name"] == name:
                return c
        raise self.Error("container não encontrado", 404)

    def docker_action(self, actor, name, action) -> dict[str, Any]:
        self.require(actor, "admin" if action == "remove" else "dev")
        if action not in ACTIONS:
            raise self.Error("ação inválida")
        self._container(name)
        if actor["role"] != "admin" and name not in self._owner_map():
            raise self.Error("este container não foi criado pela Opsteira; só um administrador pode mexer nele", 403)
        ok, out = self.engine.container_action(name, action)
        self.db.audit(actor["username"], f"docker.{action}", name, "" if ok else out)
        if not ok:
            raise self.Error(f"falhou: {out}", 500)
        return {"ok": True, "msg": f"{name} {ACTIONS[action]}"}

    def docker_logs(self, actor, name, tail=300) -> dict[str, Any]:
        self.require(actor, "dev")
        self._container(name)
        return {"logs": self.engine.logs(name, max(10, min(int(tail), 2000)))}

    def docker_limits(self, actor, name):
        self._container(name)
        return self.engine.container_limits(name)

    def docker_update(self, actor, name, d):
        self.require(actor, "admin")
        self._container(name)
        mem, cpus, rst = d.get("memory_mb"), d.get("cpus"), d.get("restart")
        if mem not in (None, "", 0):
            mem = f"{int(mem)}m"
            if not MEM.match(mem) or int(mem[:-1]) < 32:
                raise self.Error("memória: mínimo 32 MB")
        else:
            mem = None
        if cpus not in (None, "", 0):
            try:
                cpus = float(cpus)
            except (TypeError, ValueError):
                raise self.Error("CPUs inválido") from None
            if not 0.1 <= cpus <= 64:
                raise self.Error("CPUs: entre 0,1 e 64")
        else:
            cpus = None
        if rst not in (None, "") and rst not in RESTART:
            raise self.Error("política de reinício inválida")
        if not (mem or cpus or rst):
            raise self.Error("nada para alterar")
        ok, out = self.engine.container_update(name, mem, cpus, rst or None)
        self.db.audit(actor["username"], "docker.limites", name, f"mem={mem} cpus={cpus} restart={rst}")
        if not ok:
            raise self.Error(f"falhou: {out}", 500)
        return self.engine.container_limits(name)
