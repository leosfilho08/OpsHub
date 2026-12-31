"""Serviços instalados pelo catálogo: estado, endereço da página, ligar e desligar, liberar para a rede e mudar os dados de disco."""
import json
import socket
import time
from typing import Any
from concurrent.futures import ThreadPoolExecutor

from .area import Area
from .hostedvault import ITEM_KEY
from . import legacy
from .compose import DB_PORTS
from .storage import is_temporary

NOT_WEB = {21, 22, 25, 53, 123, 143, 445, 465, 587, 993, 1883, 1900, *DB_PORTS}


def http_scheme(port, timeout=1.0) -> str:
    """'http' ou 'https' se a porta responde como página; '' se não responde ou fala outra coisa."""
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=timeout) as s:
            s.settimeout(timeout)
            s.sendall(b"GET / HTTP/1.0\r\nHost: localhost\r\nConnection: close\r\n\r\n")
            data = b""
            while len(data) < 2048:
                chunk = s.recv(2048)
                if not chunk:
                    break
                data += chunk
                if b"\r\n\r\n" in data and b" 400 " not in data[:16]:
                    break
    except OSError:
        return ""
    if not data.startswith(b"HTTP/"):
        return "https" if data[:1] == b"\x15" else ""        # alerta de TLS: a porta só fala https
    return "https" if b" 400 " in data[:16] and b"https" in data.lower() else "http"


class ServicesMixin(Area):
    def _service_web(self, r, ports, status, stale=0):
        """A porta que abre a tela do serviço. Pergunta a cada porta se ela responde como página; se nenhuma responde ainda, dá o melhor palpite.
        `stale`: por quantos segundos uma resposta vencida ainda serve, para telas que se atualizam sozinhas não esperarem as portas."""
        tcp = [p for p in ports if p["proto"] == "tcp"]
        if status != "running" or not tcp:
            return None
        hit = self.p._svc_web.get(r["id"])
        if hit and hit[0] + stale > time.time() and hit[1] == [p["host_port"] for p in tcp]:
            return hit[2]
        with ThreadPoolExecutor(min(8, len(tcp))) as ex:
            schemes = list(ex.map(lambda p: http_scheme(p["host_port"]), tcp))
        found = next(({"port": p["host_port"], "scheme": s, "ready": True} for p, s in zip(tcp, schemes) if s), None)
        if not found and not r["is_db"]:
            guess = next((p for p in tcp if p["container_port"] not in NOT_WEB), None)
            found = {"port": guess["host_port"], "scheme": "https" if guess["container_port"] in (443, 8443) else "http", "ready": False} if guess else None
        self.p._svc_web[r["id"]] = (time.time() + (60 if found and found["ready"] else 3), [p["host_port"] for p in tcp], found)
        return found

    def _svc(self, sid):
        r = self.db.one("SELECT * FROM services WHERE id=?", (sid,))
        if not r:
            raise self.Error("serviço não encontrado", 404)
        return r

    def services_list(self) -> list[Any]:
        """Na ordem em que a loja declarou as portas: a primeira costuma ser a da tela."""
        out, logos = [], self._service_logos()
        for r in self.db.q("SELECT * FROM services ORDER BY name"):
            ports = self.db.q("SELECT host_port,container_port,proto FROM service_ports WHERE service_id=? ORDER BY host_port", (r["id"],))
            st = self.engine.status(r["container"]) if r["status"] != "error" else "error"
            out.append({"id": r["id"], "name": r["name"], "title": r["title"], "image": r["image"], "container": r["container"], "status": st, "wanted": r["status"] == "running", "is_db": bool(r["is_db"]),
                        "source": r["source"], "logo": logos.get((r["source"], r["item_key"]), ""), "expose": bool(r["expose"]), "ports": ports, "storage": self.p.data._storage_label(r["storage_id"]), "data_base": r["data_base"], "temporary": is_temporary(r["data_base"]),
                        "web": self._service_web(r, ports, st), "domain": r["domain"] or "", "has_files": (r["mounts"] or "[]") != "[]" and r["item_key"] != ITEM_KEY, "update": r["update_image"] or "", "update_checked": r["update_checked"] or 0, "created_at": r["created_at"],
                        "env_keys": sorted(json.loads(r["env"] or "{}").keys())})
        return out

    def services_on_air(self) -> dict[str, Any]:
        """Os serviços que deveriam estar no ar, com a mesma leitura do Monitoramento e do Grafana (`services_now`), e quantos estão desligados."""
        now = self.p.monitoring.services_now()
        rows = {r["id"]: r for r in self.db.q("SELECT * FROM services WHERE status='running'")}
        ports = {sid: self.db.q("SELECT host_port,container_port,proto FROM service_ports WHERE service_id=? ORDER BY host_port", (sid,)) for sid in rows}

        def web(s, last):
            up = s["id"] in rows and last and last[0]["up"]
            return self._service_web(rows[s["id"]], ports[s["id"]], "running", stale=60) if up else None
        with ThreadPoolExecutor(8) as ex:       # a primeira consulta às portas pode levar 1 s por serviço
            webs = list(ex.map(lambda x: web(*x), now))
        out = [{"id": s["id"], "name": s["name"], "title": s["title"] or s["name"], "up": last[0]["up"] if last else None, "cpu": last[0]["cpu"] if last else None,
                "mem_mb": last[0]["mem_mb"] if last else None, "web": w, "domain": rows.get(s["id"], {}).get("domain") or "", "expose": bool(rows.get(s["id"], {}).get("expose"))}
               for (s, last), w in zip(now, webs)]
        return {"list": out, "off": self.db.one("SELECT COUNT(*) n FROM services WHERE status='stopped'")["n"]}

    def service_action(self, actor, sid, action) -> dict[str, Any]:
        self.require(actor, "admin")
        r = self._svc(sid)
        if action not in ("start", "stop", "restart"):
            raise self.Error("ação inválida")
        if self.db.one("SELECT 1 FROM catalog_installs WHERE name=? AND kind IN ('move','update') AND status IN ('queued','running')", (r["name"],)):
            raise self.Error("há uma mudança em andamento neste serviço; espere terminar", 409)
        self.p._svc_web.pop(sid, None)
        if action in ("start", "restart") and self.engine.status(r["container"]) == "absent":
            ok, out = self._service_start(r)
        else:
            ok, out = self.engine.container_action(r["container"], action)
        self.db.audit(actor["username"], f"servico.{action}", r["name"], "" if ok else out)
        if not ok:
            raise self.Error(f"falhou: {out}", 500)
        self.db.x("UPDATE services SET status=? WHERE id=?", ("stopped" if action == "stop" else "running", sid))
        return {"ok": True}

    def _service_start(self, r, mounts=None) -> tuple[Any, Any]:
        """Recria o container com a configuração guardada."""
        ports = [(p["host_port"], p["container_port"], p["proto"]) for p in self.db.q("SELECT * FROM service_ports WHERE service_id=? ORDER BY host_port", (r["id"],))]
        self.p._svc_web.pop(r["id"], None)
        ok, out = self.engine.start_service(r["container"], r["image"], json.loads(r["env"] or "{}"), ports, [tuple(m) for m in (mounts if mounts is not None else json.loads(r["mounts"] or "[]"))],
                                         json.loads(r["command"]) if r["command"] else None, "1g", "0.0.0.0" if r["expose"] else "127.0.0.1")  # nosec B104 - escolha de quem instalou
        if ok:
            self.p.network.settle_service(r)
        return ok, out

    def _service_free(self, r) -> None:
        """O cofre de segredos tem a própria tela, e uma mudança em andamento não pode ser atropelada."""
        if self.db.one("SELECT 1 FROM secret_vaults WHERE service_id=?", (r["id"],)):
            raise self.Error("este serviço é o cofre de segredos do painel; cuide dele na página Cofres de segredos", 409)
        if self.db.one("SELECT 1 FROM catalog_installs WHERE name=? AND status IN ('queued','running')", (r["name"],)):
            raise self.Error("há uma instalação ou mudança em andamento neste serviço; espere terminar", 409)

    def service_expose(self, actor, sid, on) -> None:
        """Abre (ou fecha) as portas para a rede. O container é recriado com os mesmos dados, portas e variáveis."""
        self.require(actor, "admin")
        r = self._svc(sid)
        self._service_free(r)
        ok, out = self._service_start(dict(r, expose=1 if on else 0))
        if not ok:
            self._service_start(r)
            raise self.Error(f"não consegui mudar o acesso; ficou como estava. Motivo: {out}", 500)
        self.db.x("UPDATE services SET expose=?, status='running' WHERE id=?", (1 if on else 0, sid))
        self.db.audit(actor["username"], "servico.acesso", r["name"], "EXPOSTO na rede" if on else "só neste computador")

    def _move_check(self, r, storage_id) -> tuple[Any, Any]:
        self._service_free(r)
        old = self.db.one("SELECT * FROM storage_locations WHERE id=?", (r["storage_id"],)) if r["storage_id"] else None
        if not old or not legacy.own_folder(old["path"], r["data_base"], f"svc-{r['name']}"):
            raise self.Error("este serviço não guarda dados num local cadastrado", 409)
        new = self.p.machines.storage_check_for_install(int(storage_id or 0))
        if new["id"] == old["id"]:
            raise self.Error("escolha um local diferente do atual")
        if is_temporary(new["path"]):
            raise self.Error("este local também é uma pasta temporária; escolha outro")
        return old, new

    def service_move(self, r, old, new, say) -> None:
        """Copia os dados para outro local e religa o serviço lá. A cópia antiga NÃO é apagada; se algo falhar, ele volta para onde estava."""
        rel = legacy.own_folder(old["path"], r["data_base"], f"svc-{r['name']}")
        mounts = [(new["path"] + src[len(old["path"]):] if src.startswith(r["data_base"] + "/") else src, dst) for src, dst in json.loads(r["mounts"] or "[]")]
        self.engine.container_action(r["container"], "stop")
        say("Copiando os dados")
        ok, out = self.engine.copy_dir(old["path"], new["path"], rel, r["image"])
        if ok:
            say("Ligando o serviço no local novo")
            ok, out = self._service_start(r, mounts)
        if not ok:
            self._service_start(r)
            raise self.Error(f"não consegui mudar o local; o serviço voltou para onde estava. Motivo: {out}", 500)
        self.db.x("UPDATE services SET storage_id=?, data_base=?, mounts=?, status='running' WHERE id=?", (new["id"], f"{new['path']}/{rel}", json.dumps(mounts), r["id"]))

    def service_logs(self, actor, sid) -> dict[str, Any]:
        self.require(actor, "admin")
        return {"logs": self.engine.logs(self._svc(sid)["container"], 300)}

    def service_reveal(self, actor, sid) -> dict[str, Any]:
        self.require(actor, "admin")
        r = self._svc(sid)
        self.db.audit(actor["username"], "servico.variaveis_reveladas", r["name"])
        return {"env": json.loads(r["env"] or "{}")}

    def service_remove(self, actor, sid, delete_data=False) -> None:
        self.require(actor, "admin")
        r = self._svc(sid)
        if self.db.one("SELECT 1 FROM secret_vaults WHERE service_id=?", (sid,)):
            raise self.Error("este serviço é o cofre de segredos do painel; remova-o na página Cofres de segredos", 409)
        self._service_free(r)
        self.engine.stop(r["container"])
        note = "dados preservados"
        if delete_data and r["data_base"] and r["storage_id"]:
            loc = self.db.one("SELECT * FROM storage_locations WHERE id=?", (r["storage_id"],))
            rel = legacy.own_folder(loc["path"], r["data_base"], f"svc-{r['name']}") if loc else None
            if rel:
                ok, out = self.engine.remove_dirs(loc["path"], rel, r["image"])
                if not ok:
                    raise self.Error(f"o serviço foi parado, mas não consegui apagar os dados: {out}", 500)
                note = "dados APAGADOS do disco"
        self.db.x("DELETE FROM service_ports WHERE service_id=?", (sid,))
        self.db.x("DELETE FROM services WHERE id=?", (sid,))
        self.db.x("DELETE FROM network_links WHERE kind='service' AND ref_id=?", (sid,))
        self.p.machines.sync_proxy()
        self.db.audit(actor["username"], "servico.removido", r["name"], note + (f" ({r['data_base']})" if r["data_base"] else ""))
