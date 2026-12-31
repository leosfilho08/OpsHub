"""Réplicas, servidores, clusters e proxy com HTTPS."""
import re
import time
from typing import Any

from . import legacy, proxy as proxymod
from .area import Area
from .errors import PanelError
from .visits import LOG as VISITS_LOG

SLUG = re.compile(r"^[a-z0-9][a-z0-9-]{1,38}[a-z0-9]$")


class ServersMixin(Area):
    # ------------------------------------------------------------------ réplicas e servidores
    def placements(self, a, persist=True):
        """Onde cada réplica roda: distribui em rodízio entre os servidores escolhidos (vazio = este computador).
        Em um cluster Kubernetes há UM só item (o Deployment), e o número de réplicas vai dentro dele."""
        ids = [int(x) for x in (a["server_ids"] or "").split(",") if x]
        servers = [self.db.one("SELECT * FROM servers WHERE id=?", (i,)) for i in ids]
        servers = [x for x in servers if x] or [None]
        rows = {r["idx"]: r for r in self.db.q("SELECT * FROM replicas WHERE app_id=?", (a["id"],))}
        if servers[0] and servers[0].get("kind") == "kubernetes":
            kube = servers[0]
            r0 = rows.get(0)
            port = r0["host_port"] if r0 else a["host_port"]
            if persist and (not r0 or r0["server_id"] != kube["id"]):
                self.db.x("INSERT OR REPLACE INTO replicas(app_id,idx,server_id,host_port) VALUES(?,?,?,?)", (a["id"], 0, kube["id"], port))
            pl = self._placement(a, 0, kube, port)
            pl.update(k8s=True, replicas=a["replicas"], where=f"cluster {kube['name']}", host=kube["name"])
            stale = []
            for idx, r in rows.items():
                if idx >= 1 or (idx == 0 and r["server_id"] != kube["id"]):
                    srv = self.db.one("SELECT * FROM servers WHERE id=?", (r["server_id"],)) if r["server_id"] else None
                    sp = self._placement(a, idx, srv, r["host_port"])
                    if idx == 0:
                        sp["keep_row"] = True
                    stale.append(sp)
            return [pl], stale
        act = []
        stale = []
        for idx in range(a["replicas"]):
            srv = servers[idx % len(servers)]
            r = rows.get(idx)
            port = r["host_port"] if r else (a["host_port"] if idx == 0 else self.p.apps.free_port("apps"))
            if r and r["server_id"] and r["server_id"] != (srv["id"] if srv else None):
                old = self.db.one("SELECT * FROM servers WHERE id=?", (r["server_id"],))
                if old and old.get("kind") == "kubernetes":      # a aplicação saiu do cluster: remove o Deployment antigo
                    sp = self._placement(a, idx, old, r["host_port"])
                    sp.update(keep_row=True, k8s=True)
                    stale.append(sp)
            if persist and (not r or r["server_id"] != (srv["id"] if srv else None) or r["host_port"] != port):
                self.db.x("INSERT OR REPLACE INTO replicas(app_id,idx,server_id,host_port) VALUES(?,?,?,?)", (a["id"], idx, srv["id"] if srv else None, port))
            act.append(self._placement(a, idx, srv, port))
        for idx, r in rows.items():
            if idx >= a["replicas"]:
                srv = self.db.one("SELECT * FROM servers WHERE id=?", (r["server_id"],)) if r["server_id"] else None
                stale.append(self._placement(a, idx, srv, r["host_port"]))
        return act, stale

    def app_logs(self, app_id, tail=300):
        """Logs de onde a aplicação roda de verdade: todas as réplicas, nos servidores delas; cron mostra a última execução."""
        a = self.p.apps.get_app(app_id)
        if a["kind"] == "cron":
            last = self.db.one("SELECT id FROM cron_runs WHERE app_id=? ORDER BY id DESC LIMIT 1", (app_id,))
            return self.p.testing.job_run_log(last["id"])["log"] if last else "(a tarefa ainda não rodou; use Executar agora na aba da tarefa)"
        if a["kind"] == "compose":
            return self.p.apps.compose_logs(a, tail)
        act, _ = self.placements(a, persist=False)
        parts = [(pl, self.engine.for_server(pl["server"]).logs(pl["name"], tail // len(act))) for pl in act]
        if len(parts) == 1:
            return parts[0][1]
        return "\n\n".join(f"===== {pl['name']} ({pl['where']}) =====\n{text}" for pl, text in parts)

    @staticmethod
    def _placement(a, idx, srv, port) -> dict[str, Any]:
        return {"idx": idx, "server": srv, "port": port, "name": f"tb-{a['slug']}" if idx == 0 else f"tb-{a['slug']}-r{idx}",
                "bind": "0.0.0.0" if srv else "127.0.0.1", "host": srv["host"] if srv else "127.0.0.1", "where": srv["name"] if srv else "este computador"}

    def remove_replicas(self, app_id, stale) -> None:
        for pl in stale:
            self.engine.for_server(pl["server"]).stop(pl["name"])
            if not pl.get("keep_row"):
                self.db.x("DELETE FROM replicas WHERE app_id=? AND idx=?", (app_id, pl["idx"]))

    HOST = re.compile(r"^[A-Za-z0-9]([A-Za-z0-9.-]{0,251}[A-Za-z0-9])?$")

    def _server_name(self, name):
        name = str(name).strip().lower()
        if not SLUG.match(name):
            raise PanelError("nome: 3 a 40 caracteres, minúsculas, números e hífen", 400, {"field": "name"})
        return name

    def _server_name_free(self, name, server_id=0) -> None:
        if self.db.one("SELECT id FROM servers WHERE name=? AND id<>?", (name, server_id)):
            raise PanelError("já existe um servidor com esse nome", 409, {"field": "name"})

    def _server_fields(self, name, host, ssh_user, ssh_port) -> dict[str, Any]:
        """O cadastro de uma máquina com Docker, conferido campo a campo."""
        name, host, ssh_user = self._server_name(name), str(host).strip(), str(ssh_user).strip()
        if not self.HOST.match(host) or host.startswith("-"):
            raise PanelError("endereço do servidor inválido (nome DNS ou IP)", 400, {"field": "host"})
        if not re.match(r"^[a-z_][a-z0-9_-]{0,31}$", ssh_user):
            raise PanelError("usuário SSH inválido", 400, {"field": "ssh_user"})
        try:
            ssh_port = int(ssh_port)
        except (TypeError, ValueError):
            raise PanelError("porta SSH inválida", 400, {"field": "ssh_port"})
        if not 1 <= ssh_port <= 65535:
            raise PanelError("porta SSH inválida", 400, {"field": "ssh_port"})
        return {"name": name, "host": host, "ssh_user": ssh_user, "ssh_port": ssh_port}

    def add_server(self, actor, name, host, ssh_user, ssh_port=22) -> int:
        self.require(actor, "admin")
        f = self._server_fields(name, host, ssh_user, ssh_port)
        self._server_name_free(f["name"])
        sid = self.db.x("INSERT INTO servers(name,host,ssh_user,ssh_port,created_at) VALUES(?,?,?,?,?)", (*f.values(), time.time()))
        key = self.engine.trust_host(f["host"], f["ssh_user"], f["ssh_port"])
        self.db.audit(actor["username"], "servidor.adicionado", f["name"], f"{f['ssh_user']}@{f['host']}:{f['ssh_port']}" + (f" chave {key}" if key else ""))
        self.check_server(actor, sid)
        return sid

    KUBE_CTX = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._@:/-]{0,127}$")
    KUBE_REG = re.compile(r"^[a-z0-9][a-z0-9.:/_-]{0,200}$")
    KUBE_NAME = re.compile(r"^[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?$")

    def _cluster_fields(self, d) -> dict[str, Any]:
        """O cadastro de um cluster Kubernetes, conferido campo a campo."""
        name = self._server_name(d.get("name", ""))
        ctx = str(d.get("context", "")).strip()
        if not self.KUBE_CTX.match(ctx):
            raise PanelError("contexto do kubeconfig inválido (veja: kubectl config get-contexts)", 400, {"field": "context"})
        ns = str(d.get("namespace") or legacy.NAME).strip()
        if not self.KUBE_NAME.match(ns):
            raise PanelError("namespace inválido", 400, {"field": "namespace"})
        reg = str(d.get("registry", "")).strip().rstrip("/")
        if reg and (not self.KUBE_REG.match(reg) or "://" in reg):
            raise PanelError("registry inválido (ex.: ghcr.io/empresa ou localhost:5001)", 400, {"field": "registry"})
        mode = str(d.get("load_mode") or ("registry" if reg else "none"))
        if mode not in ("registry", "kind", "minikube", "none"):
            raise PanelError("modo de envio de imagem inválido")
        if mode == "registry" and not reg:
            raise PanelError("informe o registry para enviar as imagens", 400, {"field": "registry"})
        ing = str(d.get("ingress_class", "")).strip()
        if ing and not self.KUBE_NAME.match(ing):
            raise PanelError("classe de Ingress inválida", 400, {"field": "ingress_class"})
        iss = str(d.get("issuer", "")).strip()
        if iss and not self.KUBE_NAME.match(iss):
            raise PanelError("ClusterIssuer inválido", 400, {"field": "issuer"})
        return {"name": name, "host": ctx, "kube_context": ctx, "kube_namespace": ns, "kube_registry": reg, "kube_load_mode": mode, "kube_ingress_class": ing, "kube_issuer": iss}

    def add_cluster(self, actor, d) -> int:
        """Registra um cluster Kubernetes (contexto do kubeconfig da máquina do painel) como destino de publicação."""
        self.require(actor, "admin")
        f = {**self._cluster_fields(d), "ssh_user": "-", "ssh_port": 0, "created_at": time.time(), "kind": "kubernetes"}
        self._server_name_free(f["name"])
        sid = self.db.x(f"INSERT INTO servers({','.join(f)}) VALUES({','.join('?' * len(f))})", tuple(f.values()))      # nosec B608 (colunas fixas)
        self.db.audit(actor["username"], "cluster.adicionado", f["name"], f"contexto={f['kube_context']} namespace={f['kube_namespace']}")
        self.check_server(actor, sid)
        return sid

    def check_server(self, actor, server_id) -> dict[str, Any]:
        self.require(actor, "dev")
        srv = self.db.one("SELECT * FROM servers WHERE id=?", (server_id,))
        if not srv:
            raise PanelError("servidor não encontrado", 404)
        eng = self.engine.for_server(srv)
        ok, detail = eng.available()
        if ok:
            eng.ensure_network()
        self.db.x("UPDATE servers SET status=?, detail=?, checked_at=? WHERE id=?", ("online" if ok else "offline", str(detail)[:300], time.time(), server_id))
        return {"status": "online" if ok else "offline", "detail": detail}

    def servers(self) -> list[Any]:
        rows = self.db.q("SELECT * FROM servers ORDER BY name")
        for r in rows:
            r["apps"] = [x["name"] for x in self.db.q("SELECT DISTINCT a.name FROM replicas rp JOIN apps a ON a.id=rp.app_id WHERE rp.server_id=?", (r["id"],))]
        return rows

    def delete_server(self, actor, server_id) -> None:
        self.require(actor, "admin")
        srv = self.db.one("SELECT * FROM servers WHERE id=?", (server_id,))
        if not srv:
            raise PanelError("servidor não encontrado", 404)
        users = [a["name"] for a in self.db.q("SELECT name,server_ids FROM apps") if str(server_id) in (a["server_ids"] or "").split(",")]
        if users:
            raise PanelError("servidor em uso por: " + ", ".join(users), 409)
        self.db.x("DELETE FROM servers WHERE id=?", (server_id,))
        self.db.audit(actor["username"], "servidor.removido", srv["name"])

    # ------------------------------------------------------------------ domínios e HTTPS (proxy Caddy)
    def proxy_status(self) -> dict[str, Any]:
        g = self.db.setting
        return {"enabled": g("proxy_enabled") == "1", "http_port": int(g("proxy_http_port") or 80), "https_port": int(g("proxy_https_port") or 443), "email": g("proxy_email"),
                "running": self.engine.status("tb-proxy") == "running" if g("proxy_enabled") == "1" else False,
                "domains": [{"app": a["name"], "domain": d, "internal": proxymod.is_internal(d)} for a in self.db.q("SELECT name,domain,extra_domains FROM apps WHERE domain!='' ORDER BY name") for d, _ in self.p.network.app_domains(a)]}

    def _proxy_ports_free(self, ports) -> None:
        """O Docker só diz 'port is already allocated'; aqui a pessoa fica sabendo quem está com a porta."""
        try:
            rows = self.p.network.port_rows()
        except Exception:  # noqa: BLE001
            return
        for r in rows:
            if r["port"] in ports and r["proto"] == "tcp" and r["active"] and r["container"] != "tb-proxy":
                raise PanelError(f"a porta {r['port']} já está em uso por {r['name']}; escolha outra ou libere esta antes", 409)

    def proxy_configure(self, actor, enabled, http_port=80, https_port=443, email="") -> dict[str, Any]:
        self.require(actor, "admin")
        try:
            http_port, https_port = int(http_port), int(https_port)
        except (TypeError, ValueError):
            raise PanelError("portas inválidas")
        if not (1 <= http_port <= 65535 and 1 <= https_port <= 65535) or http_port == https_port:
            raise PanelError("portas inválidas")
        email = (email or "").strip()
        if email and not re.match(r"^[^@\s]+@[^@\s]+\.[^@\s]+$", email):
            raise PanelError("e-mail inválido")
        old = {k: self.db.setting(k) for k in ("proxy_enabled", "proxy_http_port", "proxy_https_port", "proxy_email")}
        if enabled:
            self._proxy_ports_free({http_port, https_port})
            if (str(http_port), str(https_port)) != (old["proxy_http_port"], old["proxy_https_port"]):
                self.engine.remove_proxy()          # a porta de um container só muda quando ele é criado de novo
        for k, v in (("proxy_enabled", "1" if enabled else "0"), ("proxy_http_port", str(http_port)), ("proxy_https_port", str(https_port)), ("proxy_email", email)):
            self.db.set_setting(k, v)
        self.db.audit(actor["username"], "proxy.configurado", "", f"ativo={enabled} http={http_port} https={https_port}")
        if not enabled:
            self.engine.remove_proxy()
            return {"ok": True}
        ok, msg = self.sync_proxy(force=True)
        if not ok:
            if old["proxy_enabled"] == "1":         # volta para o que funcionava
                for k, v in old.items():
                    self.db.set_setting(k, v)
                self.engine.remove_proxy()
                self.sync_proxy(force=True)
            raise PanelError(f"proxy não iniciou: {msg}", 500)
        return {"ok": True}

    def proxy_entries(self) -> list[Any]:
        out = []
        for a in self.db.q("SELECT * FROM apps WHERE domain!='' AND current_deployment_id IS NOT NULL AND kind IN ('web','compose') ORDER BY name"):
            ups = []
            act, _ = self.placements(a, persist=False)
            if act and act[0].get("k8s"):
                continue                      # em cluster, o domínio é servido pelo Ingress
            for pl in act:
                ups.append(f"{pl['host']}:{pl['port']}" if pl["server"] else f"{pl['name']}:{a['container_port']}")
            ups, weights = self.p.network.traffic_entry(a["id"], ups)
            auth = {"auth": (a["access_user"], a["access_hash"])} if a["access_user"] else {}
            if a["maintenance_at"]:
                auth["maintenance"] = self.p.network.maintenance_page(a)
            for domain, leads_to in self.p.network.app_domains(a):
                out.append({"domain": domain, "leads_to": leads_to} if leads_to else
                           {"domain": domain, "upstreams": ups, "health_path": "" if a["store_item"] else a["health_path"], **({"weights": weights} if weights else {}), **auth})
        for s in self.db.q("SELECT s.domain,s.container,s.domain_port,p.container_port FROM services s JOIN service_ports p ON p.service_id=s.id "
                           "WHERE s.domain!='' AND s.domain_port IN (0,p.container_port) AND p.proto='tcp' ORDER BY s.name"):
            out.append({"domain": s["domain"], "upstreams": [f"{s['container']}:{s['container_port']}"], "health_path": "" if s["domain_port"] else "/alive"})
        inside = self.p.network.tunnel_hosts()
        return [{**e, "tunnel": True} if e["domain"] in inside else e for e in out]

    _proxy_loaded = None        # o Caddyfile que o proxy está usando; None = não se sabe

    def sync_proxy(self, force=False, reload=False, settle=0):
        done = self._sync_proxy(force, reload, settle)
        self.p.network.tunnel_follow()
        return done

    def _sync_proxy(self, force, reload, settle):
        """Deixa o proxy igual aos domínios cadastrados. Só recarrega quando algo mudou: cada recarga do Caddy pode derrubar uma conexão
        que acabou de chegar, e publicar uma versão nova não muda o arquivo. `reload`: recarrega mesmo assim, para
        o proxy largar as conexões guardadas. `settle`: segundos a esperar antes de uma recarga."""
        if self.db.setting("proxy_enabled") != "1":
            return True, "proxy desativado"
        pdir = self.cfg.data_dir / "proxy"
        pdir.mkdir(parents=True, exist_ok=True)
        f = pdir / "Caddyfile"
        text = proxymod.render(self.proxy_entries(), self.db.setting("proxy_email"), self.p.network.down_page(), VISITS_LOG)
        f.write_text(text)

        def join() -> None:
            self.p.network._connect(self.engine, "tb-proxy", self.p.network.proxy_networks())
        try:
            if force or self.engine.status("tb-proxy") != "running":
                self.engine.ensure_network()
                ok, msg = self.engine.ensure_proxy(str(f.resolve()), int(self.db.setting("proxy_http_port") or 80), int(self.db.setting("proxy_https_port") or 443))
                if ok:
                    join()
                if ok and force:
                    self.engine.reload_proxy()
                self._proxy_loaded = text if ok else None
                return ok, msg
            join()
            if text == self._proxy_loaded and not reload:
                return True, "nada mudou"
            time.sleep(settle)
            ok, msg = self.engine.reload_proxy()
            self._proxy_loaded = text if ok else None
            return ok, msg
        except Exception as e:  # noqa: BLE001
            self._proxy_loaded = None
            return False, str(e)
