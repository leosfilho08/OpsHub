"""Rede do Docker por organização: aplicações, bancos e serviços de uma organização não alcançam os das outras.

Cada organização separada tem a rede `tb-org-<id>`. Quem não é de nenhuma (ou é de uma ainda não separada) fica na rede comum.
Ligar a separação não reinicia nada: o painel conecta tudo à rede nova, só depois desconecta da comum, confere se as aplicações
continuam respondendo e desfaz se alguma parar. Na dúvida, falha fechado: sem a rede própria, a aplicação não sobe na comum."""
import contextlib
import re
import time
from collections.abc import Iterator
from typing import Any

from . import pipeline
from .area import Area
from .clientaccess import OWNER
from .words import count

PREFIXES = ("tb-org-", "tb-app-")


def mentions(text, name) -> bool:
    """O texto usa este nome de container como endereço?"""
    return re.search(rf"(?<![\w.-]){re.escape(name)}(?![\w-])", text) is not None


class OrgNetMixin(Area):
    net_check_seconds = 12

    # ------------------------------------------------------------------ em que rede cada coisa fica
    def org_network(self, app) -> str:
        """Rede da organização dona da aplicação, ou "" quando ela usa a comum. Um preview segue a aplicação de origem."""
        r = self.db.one(f"SELECT c.id FROM apps a JOIN clients c ON c.id={OWNER} WHERE a.id=? AND c.net_isolated=1", (app["id"],))  # nosec B608: OWNER é constante
        return f"tb-org-{r['id']}" if r else ""

    def app_network(self, app) -> str:
        """Rede própria da aplicação (opção "rede por aplicação") ou da organização; "" = rede comum."""
        if app["kind"] != "compose" and self.p.security.effective_policy(app)["runtime"]["network_isolation"]:
            return f"tb-app-{app['slug']}"
        return self.org_network(app)

    def _database_networks(self, did):
        apps = self.db.q("SELECT a.* FROM app_databases x JOIN apps a ON a.id=x.app_id WHERE x.database_id=?", (did,))
        orgs = [self.org_network(a) for a in apps]
        nets = {n for a, org in zip(apps, orgs) for n in (org, self.app_network(a)) if n}
        return nets | ({self.cfg.network} if not all(orgs) or not apps else set())

    def _service_networks(self, s) -> set[Any]:
        r = self.db.one("SELECT id FROM clients WHERE id=? AND net_isolated=1", (s["client_id"],)) if s["client_id"] else None
        return {f"tb-org-{r['id']}" if r else self.cfg.network}

    def _managed(self, net) -> bool:
        return net == self.cfg.network or net.startswith(PREFIXES)

    def _app_containers(self, a) -> list[Any]:
        """(motor, container) de tudo que a aplicação mantém ligado e que fala com bancos, serviços ou proxy. Cluster fica de fora."""
        if not a["current_deployment_id"] or a["kind"] == "cron":
            return []
        act, _ = self.p.machines.placements(a, persist=False)
        return [(self.engine.for_server(pl["server"]), pl["name"]) for pl in act if not pl.get("k8s")]

    # ------------------------------------------------------------------ conectar e desconectar
    def _connect(self, eng, container, want):
        """Liga o container às redes que faltam. → (redes que ele tinha | None se não existe, erro)"""
        have = eng.container_networks(container)
        if have is None:
            return None, ""
        for net in sorted(set(want) - have):
            ok, msg = eng.ensure_net(net)
            if ok:
                ok, msg = eng.connect_net(net, container)
            if not ok:
                return have, f"{container}: não consegui ligar à rede {net} ({msg})"
        return have, ""

    def _leave(self, eng, container, want) -> str:
        for net in sorted(eng.container_networks(container) or ()):
            if self._managed(net) and net not in want:
                ok, msg = eng.disconnect_net(net, container)
                if not ok:
                    return f"{container}: não consegui sair da rede {net} ({msg})"
        return ""

    def _apply_networks(self, plan) -> list[Any]:
        """plan: [(motor, container, redes)]. Primeiro liga todos, depois desliga: ninguém fica sem rede no meio. Falhou = volta ao que era."""
        before, err = [], ""
        for eng, name, want in plan:
            have, err = self._connect(eng, name, want)
            if have is not None:
                before.append((eng, name, {n for n in have if self._managed(n)}))
            if err:
                break
        for eng, name, want in ([] if err else plan):
            err = self._leave(eng, name, want)
            if err:
                break
        if err:
            self._undo_networks(before)
            raise self.Error(f"a rede não foi alterada. {err}", 502)
        return before

    def _undo_networks(self, before) -> None:
        for eng, name, have in before:
            self._connect(eng, name, have)
        for eng, name, have in before:
            self._leave(eng, name, have)

    def settle_database(self, d) -> None:
        """Depois de criar, recriar ou vincular: deixa o banco nas redes certas. Container novo sempre nasce na rede comum."""
        self._apply_networks([(self.engine, d["container"], self._database_networks(d["id"]))])
        self.join_extra_networks("database", d["id"], d["container"])

    def settle_service(self, s) -> None:
        self._apply_networks([(self.engine, s["container"], self._service_networks(s))])
        self.join_extra_networks("service", s["id"], s["container"])

    def settle_app_databases(self, app_id) -> None:
        for d in self.db.q("SELECT d.* FROM app_databases x JOIN databases d ON d.id=x.database_id WHERE x.app_id=?", (app_id,)):
            self.settle_database(d)

    def proxy_networks(self):
        """O proxy entra na rede de quem tem domínio; ele não repassa pacotes entre elas."""
        nets = {self.cfg.network}
        for a in self.db.q("SELECT * FROM apps WHERE domain!='' AND current_deployment_id IS NOT NULL"):
            nets.add(self.app_network(a) or self.cfg.network)
        for s in self.db.q("SELECT * FROM services WHERE domain!=''"):
            nets |= self._service_networks(s)
        return nets

    # ------------------------------------------------------------------ o que mudaria ao separar
    def _org_apps(self, cid) -> list[Any]:
        return self.db.q(f"SELECT a.* FROM apps a WHERE {OWNER}=? ORDER BY a.name", (cid,))  # nosec B608: OWNER é constante

    def _env_texts(self):
        """O que cada aplicação e serviço tem nas variáveis: é onde aparecem os endereços que ele usa."""
        out = {("app", a["id"]): "\n".join(map(str, self.p.apps.effective_env(a["id"]).values())) for a in self.db.q("SELECT id FROM apps")}
        return out | {("service", s["id"]): f"{s['env'] or ''}\n{s['command'] or ''}" for s in self.db.q("SELECT * FROM services")}

    def _service_users(self, text) -> dict[Any, Any]:
        """{serviço: quem o cita nas variáveis}. O cofre de segredos é do painel e nunca muda de lugar."""
        return {("service", s["id"]): {k for k, t in text.items() if k != ("service", s["id"]) and mentions(t, s["container"])}
                for s in self.db.q("SELECT id,container FROM services WHERE id NOT IN (SELECT service_id FROM secret_vaults WHERE service_id IS NOT NULL)")}

    def org_network_plan(self, cid) -> dict[str, Any]:
        """O que vai junto e o que deixaria de se falar quando a organização tem rede própria. Só enxerga endereços guardados em variáveis."""
        org = self.p.orgs._client(cid)
        apps = self.db.q(f"SELECT a.*, {OWNER} AS owner FROM apps a ORDER BY a.name")  # nosec B608: OWNER é constante
        services = self.db.q("SELECT * FROM services ORDER BY name")
        links = self.db.q("SELECT x.app_id, d.id, d.name, d.container FROM app_databases x JOIN databases d ON d.id=x.database_id")
        text = self._env_texts()
        inside = {("app", a["id"]) for a in apps if a["owner"] == cid} | {("service", s["id"]) for s in services if s["client_id"] == cid}
        users = self._service_users(text)
        while more := {k for k, who in users.items() if k not in inside and who and who <= inside}:      # um serviço vai junto quando só a organização o usa; ele pode puxar outro
            inside |= more
        title = {("app", a["id"]): a["name"] for a in apps} | {("service", s["id"]): s["name"] for s in services}
        problems = []
        targets = [(("service", s["id"]), s["container"], f"o serviço {s['name']}") for s in services]
        targets += [(("app", a["id"]), f"tb-{a['slug']}", f"a aplicação {a['name']}") for a in apps if a["kind"] != "cron"]
        for key, t in text.items():
            for other, container, label in targets:
                if key != other and (key in inside) != (other in inside) and mentions(t, container):
                    problems.append({"from": title[key], "to": title[other], "text": f"{title[key]} usa {label}, que fica do outro lado da separação"})
            for d in {x["container"]: x for x in links}.values():
                mine = key[0] == "app" and any(x["app_id"] == key[1] and x["id"] == d["id"] for x in links)
                owners = {("app", x["app_id"]) for x in links if x["id"] == d["id"]}
                reach = bool(owners & inside) if key in inside else not owners or bool(owners - inside)
                if not mine and not reach and mentions(t, d["container"]):
                    problems.append({"from": title[key], "to": d["name"], "text": f"{title[key]} usa o banco {d['name']} sem estar vinculado a ele: vincule na aba Variáveis e bancos"})
        shared = sorted({x["name"] for x in links if ("app", x["app_id"]) in inside and any(y["id"] == x["id"] and ("app", y["app_id"]) not in inside for y in links)})
        mine = [a for a in apps if a["owner"] == cid]
        cluster = [a["name"] for a in mine if self.p.machines.placements(a, persist=False)[0][0].get("k8s")]
        remote = [a["name"] for a in mine if a["name"] not in cluster and a["server_ids"]]
        return {"separated": bool(org["net_isolated"]), "problems": problems, "shared_databases": shared, "cluster": cluster, "remote": remote,
                "databases": sorted({x["name"] for x in links if ("app", x["app_id"]) in inside}),
                "services": [s["name"] for s in services if ("service", s["id"]) in inside], "service_ids": [k[1] for k in inside if k[0] == "service"],
                "pending_services": [s["name"] for s in services if ("service", s["id"]) in inside and s["client_id"] != cid],
                "apps": [a["name"] for a in mine], "wrong": self._org_strays(cid) if org["net_isolated"] else []}

    def _org_strays(self, cid) -> list[Any]:
        """Containers da organização ligados a uma rede que não é a dela (alguém mexeu pelo terminal, por exemplo)."""
        out = []
        for eng, name, want in self._org_plan(cid):
            have = eng.container_networks(name)
            if have is not None and {n for n in have if self._managed(n)} != set(want):
                out.append(name)
        return out

    # ------------------------------------------------------------------ mudar
    def _org_plan(self, *cids, app_ids=(), services=()) -> list[Any]:
        """Redes que cada container destas organizações (e destas aplicações) deveria ter agora."""
        apps = {a["id"]: a for cid in cids for a in self._org_apps(cid)}
        for i in app_ids:
            apps |= {a["id"]: a for a in self.db.q("SELECT * FROM apps WHERE id=? OR preview_of=?", (i, i))}
        plan = [(eng, name, {self.app_network(a) or self.cfg.network}) for a in apps.values() for eng, name in self._app_containers(a)]
        dbs = {d["id"]: d for i in apps for d in self.db.q("SELECT d.* FROM app_databases x JOIN databases d ON d.id=x.database_id WHERE x.app_id=?", (i,))}
        plan += [(self.engine, d["container"], self._database_networks(d["id"])) for d in dbs.values()]
        plan += [(self.engine, s["container"], self._service_networks(s)) for s in self.db.q("SELECT * FROM services") if s["client_id"] in cids or s["id"] in services]
        return plan

    @contextlib.contextmanager
    def _hold_apps(self, ids) -> Iterator[None]:
        """Nenhum pipeline começa enquanto a rede muda."""
        held = []
        try:
            for i in ids:
                try:
                    self.p.deploys._claim(i)
                except self.Error:
                    raise self.Error(f"{self.p.apps.get_app(i)['name']} está com uma publicação em andamento ou esperando aprovação; tente de novo quando terminar", 409) from None
                held.append(i)
            yield
        finally:
            for i in held:
                self.p.deploys.release(i)

    def _healthy(self, ids) -> set[Any]:
        """Aplicações web publicadas que respondem agora."""
        out = set()
        for i in ids:
            a = self.p.apps.get_app(i)
            if not a["current_deployment_id"] or a["kind"] not in ("web", "compose"):
                continue
            pls = [pl for pl in self.p.machines.placements(a, persist=False)[0] if not pl.get("k8s")]
            if pls and all(self.p.apps.code_ok(a, pipeline.http_get(pl["port"], a["health_path"], timeout=2, host=pl["host"])[0]) for pl in pls):
                out.add(i)
        return out

    def change_networks(self, cids, app_ids, change, revert, services=()) -> None:
        """Aplica `change` (só no banco do painel), leva os containers para as redes que resultam disso e confere. Se der errado, `revert`."""
        ids = sorted({a["id"] for cid in cids for a in self._org_apps(cid)} | {a["id"] for i in app_ids for a in self.db.q("SELECT id FROM apps WHERE id=? OR preview_of=?", (i, i))})
        with self._hold_apps(ids):
            up = self._healthy(ids)
            # as redes de antes entram no plano: quem sai da organização também precisa ser levado
            old = self._org_plan(*cids, app_ids=app_ids, services=services)
            change()
            try:
                self.p.machines.sync_proxy()
                new = {(id(e), n): (e, n, w) for e, n, w in self._org_plan(*cids, app_ids=[*ids, *app_ids], services=services)}
                for eng, name, _ in old:
                    if (id(eng), name) not in new:
                        new[(id(eng), name)] = (eng, name, self._container_networks_wanted(name))
                before = self._apply_networks(list(new.values()))
                self.p.machines.sync_proxy(reload=True)        # as conexões guardadas apontam para o endereço da rede antiga, que não responde mais
                end = time.time() + self.net_check_seconds
                while (bad := up - self._healthy(up)) and time.time() < end:
                    time.sleep(0.5)
                if bad:
                    self._undo_networks(before)
                    names = ", ".join(sorted(self.p.apps.get_app(i)["name"] for i in bad))
                    raise self.Error(f"a rede voltou a ser como era: {names} parou de responder depois da mudança. Confira nos logs qual endereço ela não alcançou", 409)
            except Exception:
                revert()
                self.p.machines.sync_proxy(reload=True)
                raise

    def _container_networks_wanted(self, name):
        """Para um serviço ou banco que saiu da organização durante a mudança."""
        s = self.db.one("SELECT * FROM services WHERE container=?", (name,))
        d = None if s else self.db.one("SELECT id FROM databases WHERE container=?", (name,))
        return self._service_networks(s) if s else self._database_networks(d["id"]) if d else {self.cfg.network}

    def _refuse_problems(self, problems, force) -> None:
        if problems and not force:
            raise self.Error("com a rede separada, isto para de funcionar: " + "; ".join(p["text"] for p in problems[:4]), 409, {"problems": problems})

    def org_separate(self, actor, cid, on=True, force=False) -> dict[str, Any]:
        self.require(actor, "admin")
        org, plan = self.p.orgs._client(cid), self.org_network_plan(cid)
        if on:
            self._refuse_problems(plan["problems"], force)
        old = [s["id"] for s in self.db.q("SELECT id FROM services WHERE client_id=?", (cid,))]

        def put(flag, services) -> None:
            self.db.x("UPDATE clients SET net_isolated=? WHERE id=?", (flag, cid))
            self.db.x("UPDATE services SET client_id=NULL WHERE client_id=?", (cid,))
            for i in services:
                self.db.x("UPDATE services SET client_id=? WHERE id=?", (cid, i))
        self.change_networks([cid], [], lambda: put(1 if on else 0, plan["service_ids"] if on else []), lambda: put(org["net_isolated"], old))
        if not on:
            self.drop_org_network(cid)
        self.db.audit(actor["username"], "organizacao.rede_separada" if on else "organizacao.rede_comum", org["name"],
                      count(len(plan["apps"]), "aplicação", "aplicações") + (f"; serviços: {', '.join(plan['services'])}" if on and plan["services"] else "") + ("; com avisos ignorados" if on and plan["problems"] else ""))
        return self.org_network_plan(cid)

    def _service_owners(self) -> dict[Any, Any]:
        """{serviço: organização | None} depois que aplicações mudaram de dona: ele acompanha quando todos que o usam estão do mesmo lado."""
        apart = {c["id"] for c in self.db.q("SELECT id FROM clients WHERE net_isolated=1")}
        side = {("app", a["id"]): a["owner"] if a["owner"] in apart else None for a in self.db.q(f"SELECT a.id, {OWNER} AS owner FROM apps a")}  # nosec B608: OWNER é constante
        side |= {("service", s["id"]): s["client_id"] for s in self.db.q("SELECT id,client_id FROM services")}
        users = self._service_users(self._env_texts())
        for _ in users:         # um serviço pode usar outro: repete até assentar
            changed = False
            for k, who in users.items():
                to = {side[w] for w in who}
                if len(to) == 1 and side[k] not in to:
                    side[k], changed = to.pop(), True
            if not changed:
                break
        return {k[1]: c for k, c in side.items() if k[0] == "service"}

    def assign_apps(self, moves, force=False):
        """moves: {aplicação: organização | None}. Muda a dona e leva os containers, já que cada organização pode ter a própria rede."""
        now = {i: self.p.apps.get_app(i)["client_id"] for i in moves}
        moves = {i: c for i, c in moves.items() if now[i] != c}
        if not moves:
            return
        svc_now = {s["id"]: s["client_id"] for s in self.db.q("SELECT id,client_id FROM services")}

        def put(owners, services) -> None:
            for t, rows in (("apps", owners), ("services", services)):
                for i, c in rows.items():
                    self.db.x(f"UPDATE {t} SET client_id=? WHERE id=?", (c, i))  # nosec B608: nomes fixos
        cids = {c for c in [*moves.values(), *(now[i] for i in moves)] if c}
        apart = {c for c in cids if self.p.orgs._client(c)["net_isolated"]}
        if not apart:
            return put(moves, {})
        back = {i: now[i] for i in moves}
        known = {p["text"] for c in apart for p in self.org_network_plan(c)["problems"]}
        try:
            put(moves, {})
            services = {i: c for i, c in self._service_owners().items() if c != svc_now[i] and apart & {c, svc_now[i]}}
            put({}, services)
            found = {p["text"]: p for c in apart for p in self.org_network_plan(c)["problems"] if p["text"] not in known}
        finally:
            put(back, svc_now)
        self._refuse_problems(list(found.values()), force)
        self.change_networks([], list(moves), lambda: put(moves, services), lambda: put(back, svc_now), services=list(services))

    def drop_org_network(self, cid) -> None:
        net = f"tb-org-{cid}"
        engines = [self.engine] + [self.engine.for_server(s) for s in self.db.q("SELECT * FROM servers WHERE kind!='kubernetes' AND status='online'")]
        for eng in engines:
            with contextlib.suppress(Exception):
                eng.remove_net(net)
