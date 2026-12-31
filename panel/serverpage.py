"""A página de um servidor: processador, memória, disco e containers na hora, e a correção do cadastro.

As medidas de outra máquina vêm de uma conexão SSH só, a mesma que o painel já usa para publicar. Nada é instalado nela."""
import time
from typing import Any

from .area import Area
from .errors import PanelError
from .monitor import read_host


class ServerPageMixin(Area):
    def _server(self, server_id):
        srv = self.db.one("SELECT * FROM servers WHERE id=?", (server_id,))
        if not srv:
            raise PanelError("servidor não encontrado", 404)
        return srv

    def server_page(self, actor, server_id) -> dict[str, Any]:
        """`server_id` 0 é a máquina do próprio painel."""
        self.require(actor, "dev")
        srv = self._server(server_id) if server_id else {"id": 0, "name": "Este computador", "kind": "local", "host": "", "status": "online", "detail": "", "checked_at": time.time()}
        eng = self.engine.for_server(srv if server_id else None)
        out = {**srv, "apps": self._server_apps(server_id), "usage": None, "docker": None, "containers": []}
        ok, detail = eng.available()
        if server_id:
            self.db.x("UPDATE servers SET status=?, detail=?, checked_at=? WHERE id=?", ("online" if ok else "offline", str(detail)[:300], time.time(), server_id))
        out.update(status="online" if ok else "offline", detail=str(detail)[:300], checked_at=time.time())
        if not ok:
            return out
        if srv["kind"] != "kubernetes":
            info = eng.daemon_info() or {}
            out["docker"] = {"version": str(detail), "system": info.get("OperatingSystem") or "", "arch": info.get("Architecture") or "", "folder": info.get("DockerRootDir") or ""}
            out["usage"] = eng.host_usage(srv, info.get("DockerRootDir")) if server_id else read_host(str(self.cfg.data_dir))
        owners, stats = self._owner_map(), eng.stats() if server_id else self._stats_cached()
        for c in eng.list_containers():
            cpu, mem = stats.get(c["name"], (None, None))
            out["containers"].append({"name": c["name"], "image": c["image"], "state": c["state"], "status": c["status"], "cpu": cpu, "mem_mb": mem, "owner": owners.get(c["name"])})
        out["containers"].sort(key=lambda c: (c["state"] != "running", -(c["mem_mb"] or 0), c["name"]))
        return out

    def _server_apps(self, server_id) -> list[Any]:
        """Aplicações com alguma réplica na máquina."""
        return self.db.q("SELECT DISTINCT a.id,a.name FROM replicas r JOIN apps a ON a.id=r.app_id WHERE COALESCE(r.server_id,0)=? ORDER BY a.name", (server_id,))

    def server_edit(self, actor, server_id, d) -> dict[str, Any]:
        """Corrige o cadastro. O endereço novo só é salvo se responder, e se as aplicações que já rodam ali estiverem nele."""
        self.require(actor, "admin")
        old = self._server(server_id)
        cluster = old["kind"] == "kubernetes"
        new = self._cluster_fields(d) if cluster else self._server_fields(d.get("name", ""), d.get("host", ""), d.get("ssh_user", ""), d.get("ssh_port"))
        self._server_name_free(new["name"], server_id)
        moved = any(new[k] != old[k] for k in (("kube_context", "kube_namespace") if cluster else ("host", "ssh_user", "ssh_port")))
        if moved:
            if not cluster:
                self.engine.trust_host(new["host"], new["ssh_user"], new["ssh_port"])
            eng = self.engine.for_server({**old, **new})
            ok, why = eng.available()
            if not ok:
                raise PanelError(f"o endereço novo não respondeu, então nada mudou: {str(why)[-200:]}", 409)
            here = {c["name"] for c in eng.list_containers()}
            lost = sorted({a["name"] for a in self.db.q("SELECT a.name,a.slug,r.idx FROM replicas r JOIN apps a ON a.id=r.app_id WHERE r.server_id=? AND a.current_deployment_id IS NOT NULL", (server_id,))
                           if (f"tb-{a['slug']}" if a["idx"] == 0 else f"tb-{a['slug']}-r{a['idx']}") not in here})
            if lost:
                raise PanelError(f"esse endereço é de outra máquina: {', '.join(lost)} não está nela. Cadastre-a como um servidor novo e mude as aplicações para lá", 409)
        self.db.x("UPDATE servers SET " + ", ".join(f"{k}=?" for k in new) + " WHERE id=?", (*new.values(), server_id))      # nosec B608 (colunas fixas)
        changed = [k for k in new if new[k] != old[k]]
        self.db.audit(actor["username"], "servidor.alterado", new["name"], ", ".join(f"{k}: {old[k]} para {new[k]}" for k in changed) or "sem mudança")
        self.check_server(actor, server_id)
        return {"ok": True}
