"""Diagrama da plataforma: aplicações, bancos, servidores, proxy, infraestrutura e containers, com as ligações entre eles."""
import json
import re
import time
from typing import Any

from .area import Area
from .appfacts import AppFacts
from .dbengines import engine_label


class DiagramMixin(Area):
    def diagram(self) -> dict[str, Any]:
        """Blocos e ligações. A posição é decidida pela tela (colunas por tipo), então aqui só entra o que existe e quem fala com quem."""
        live = {c["name"]: c for c in self.engine.list_containers()} if self.engine.available()[0] else {}
        servers = [{"id": "server:local", "kind": "server", "ref": 0, "label": "Este computador", "sub": "onde o painel roda", "status": "ok"}]
        servers += [{"id": f"server:{s['id']}", "kind": "server", "ref": s["id"], "label": s["name"], "sub": "cluster Kubernetes" if s["kind"] == "kubernetes" else f"{s['ssh_user']}@{s['host']}", "status": "ok" if s["status"] == "online" else "bad"}
                    for s in self.db.q("SELECT * FROM servers ORDER BY name")]
        nodes, edges = self._diagram_apps({s["id"]: s["label"] for s in servers})
        nodes += self._diagram_databases(edges)
        if any(e["kind"] == "http" for e in edges):
            up = live.get("tb-proxy", {}).get("state") == "running"
            nodes.append({"id": "proxy", "kind": "proxy", "ref": 0, "label": "Proxy HTTPS", "sub": "certificados automáticos" if up else "parado: os domínios não abrem", "status": "ok" if up else "bad"})
        nodes += servers + self._diagram_infra(edges, servers) + self._diagram_containers(live)
        # relações para o painel lateral: quem está ligado a quem (nos dois sentidos)
        label = {n["id"]: n["label"] for n in nodes}
        links = {n["id"]: [] for n in nodes}
        for e in edges:
            for here, there, way in ((e["from"], e["to"], "out"), (e["to"], e["from"], "in")):
                if here in links and (way == "out" or here != there):
                    links[here].append({"id": there, "label": label.get(there, ""), "kind": e["kind"], "dir": way, "text": e["label"]})
        for n in nodes:
            n["links"] = links[n["id"]]
        return {"nodes": nodes, "edges": edges, "integrations": self.integration_status()}

    def _diagram_apps(self, server_names) -> tuple[list[Any], list[Any]]:
        nodes, edges = [], []
        viewer = {"id": 0, "username": "sistema", "role": "viewer"}
        apps = self.db.q("SELECT * FROM apps ORDER BY name")
        facts = AppFacts(self.db, apps)
        for a in apps:
            aid = f"app:{a['id']}"
            reps, last, test = facts.replicas(a), facts.last(a), facts.test_env(a)
            count = len(reps) or a["replicas"]
            sub = {"cron": f"agendada: {a['schedule'] or 'sem horário'}", "worker": "1 processo em segundo plano" if count == 1 else f"{count} processos em segundo plano",
                   "compose": f"{len(json.loads(a['compose_services'] or '[]'))} serviços do Compose"}.get(a["kind"], "1 cópia" if count == 1 else f"{count} cópias")
            if a["preview_of"]:
                sub, label = ("ambiente de teste", "teste") if a["environment"] else (f"prévia do PR #{a['pr_number']}: {a['pr_title'][:40]}", f"PR #{a['pr_number']}")
                edges.append({"id": f"app:{a['preview_of']}>{aid}", "from": f"app:{a['preview_of']}", "to": aid, "kind": "preview", "label": label, "removable": False})
            if a["domain"]:
                edges.append({"id": f"proxy>{aid}", "from": "proxy", "to": aid, "kind": "http", "label": a["domain"], "removable": False})
            where = []
            for sid in sorted({r["server_id"] or 0 for r in reps}):
                to, n = f"server:{sid or 'local'}", sum(1 for r in reps if (r["server_id"] or 0) == sid)
                where.append({"id": to, "label": server_names.get(to, "servidor removido"), "count": n})
                if to in server_names:
                    edges.append({"id": f"{aid}>{to}", "from": aid, "to": to, "kind": "runs", "label": "1 cópia" if n == 1 else f"{n} cópias", "removable": False})
            nodes.append({"id": aid, "kind": "app", "ref": a["id"], "label": a["name"], "sub": sub, "status": self.p.apps.app_view(a, viewer, full=False, facts=facts)["state"], "app_type": a["kind"],
                          "parent": f"app:{a['preview_of']}" if a["preview_of"] else None, "environment": a["environment"], "test": test["id"] if test and a["test_gate"] else None, "domain": a["domain"], "servers": where, "repo": self._repo_name(a["repo_url"]), "branch": a["branch"],
                          "detail": self._app_detail(a, last), "last": last and {"id": last["id"], "status": last["status"], "sha": (last["commit_sha"] or "")[:7]},
                          "cfg": {k: a[k] for k in ("domain", "container_port", "health_path", "strategy", "kind", "schedule")} | {"auto_deploy": bool(a["auto_deploy"])}})
        return nodes, edges

    def _diagram_databases(self, edges) -> list[Any]:
        nodes = []
        for d in self.db.q("SELECT * FROM databases ORDER BY name"):
            did, state = f"db:{d['id']}", self.engine.status(d["container"])
            nodes.append({"id": did, "kind": "db", "ref": d["id"], "label": d["name"], "sub": f"{engine_label(d['engine'])} · porta {d['port']}", "status": "ok" if state == "running" else "bad", "detail": self._db_detail(d, state)})
            for ln in self.db.q("SELECT app_id, env_name FROM app_databases WHERE database_id=?", (d["id"],)):
                edges.append({"id": f"app:{ln['app_id']}>{did}", "from": f"app:{ln['app_id']}", "to": did, "kind": "data", "label": ln["env_name"], "removable": True})
        return nodes

    def _diagram_infra(self, edges, servers) -> list[Any]:
        nodes = []
        for w in self.db.q("SELECT id,name FROM infra_workspaces ORDER BY name"):
            wid = f"infra:{w['id']}"
            last = self.db.one("SELECT action,status FROM infra_runs WHERE workspace_id=? ORDER BY id DESC LIMIT 1", (w["id"],))
            done = f"{last['action']}: {'falhou' if last['status'] == 'failed' else 'concluído' if last['status'] == 'success' else last['status']}" if last else "nunca executado"
            nodes.append({"id": wid, "kind": "infra", "ref": w["id"], "label": w["name"], "sub": f"OpenTofu · {done}", "status": "bad" if last and last["status"] == "failed" else "ok", "detail": {"Última execução": done}})
            edges += [{"id": f"{wid}>{s['id']}", "from": wid, "to": s["id"], "kind": "provision", "label": "criou este servidor", "removable": False}
                      for s in servers if s["label"].startswith(w["name"] + "-worker")]
        return nodes

    def _diagram_containers(self, live) -> list[Any]:
        """O que roda na máquina e não é aplicação nem banco do painel."""
        nodes, owners = [], self._owner_map()
        mon = [c for c in live.values() if c["labels"].get("com.docker.compose.project") == "monitoring"]
        if mon:
            up = sum(c["state"] == "running" for c in mon)
            nodes.append({"id": "monitoring", "kind": "monitoring", "ref": 0, "label": "Monitoramento", "sub": f"{up} de {len(mon)} containers ligados", "status": "ok" if up == len(mon) else "bad"})
        for name, c in live.items():
            if owners.get(name, {}).get("kind") in (None, "service") and c not in mon:
                nodes.append({"id": f"ext:{name}", "kind": "container", "ref": 0, "label": name, "sub": c["image"], "status": {"running": "ok", "paused": "paused"}.get(c["state"], "off")})
        return nodes

    @staticmethod
    def _repo_name(url):
        """Só o nome do repositório, sem endereço, pasta nem credencial."""
        return re.sub(r"\.git$", "", (url or "").rstrip("/")).split("/")[-1].split(":")[-1]

    def integration_status(self) -> list[dict[str, Any]]:
        """Resumo honesto do que está realmente integrado (lido do banco, sem chamadas de rede)."""
        db = self.db
        now = time.time()
        gh = bool(db.setting("github_token") or db.setting("github_app_id") or db.setting("gitlab_token"))
        apps = db.q("SELECT id,repo_url,domain FROM apps WHERE preview_of IS NULL")
        smp = db.one("SELECT MAX(ts) t FROM host_samples")["t"]
        ansible = db.one("SELECT status,started_at FROM ansible_runs ORDER BY id DESC LIMIT 1")
        ws = db.one("SELECT COUNT(*) n FROM infra_workspaces")["n"]
        notif = bool(db.setting("notify_webhook") or db.setting("wa_phone_id") or db.setting("tg_token") or (db.setting("smtp_host") and db.setting("smtp_to")))
        ok_engine = self.engine.available()[0]
        px = bool(db.setting("proxy_enabled") == "1" or any(a["domain"] for a in apps))
        return [
            {"id": "docker", "label": "Docker", "ok": bool(ok_engine), "detail": "motor de containers respondendo" if ok_engine else "Docker indisponível", "link": "#/docker"},
            {"id": "github", "label": "GitHub e GitLab", "ok": gh, "detail": "token configurado" if gh else "sem token: não mostra testes nem prévias de PR", "link": "#/integrations/codigo"},
            {"id": "proxy", "label": "Proxy HTTPS", "ok": px, "detail": "há domínios publicados" if px else "nenhum domínio configurado", "link": "#/network/dominios"},
            {"id": "monitoring", "label": "Monitoramento", "ok": bool(smp and now - smp < 120), "detail": "coletando métricas agora" if smp and now - smp < 120 else "sem coleta recente", "link": "#/monitoring"},
            {"id": "notify", "label": "Avisos", "ok": notif, "detail": "canal configurado" if notif else "nenhum canal de aviso", "link": "#/integrations/canais"},
            {"id": "ansible", "label": "Ansible", "ok": bool(ansible and ansible["status"] != "failed"), "detail": f"última execução {'falhou' if ansible['status'] == 'failed' else 'terminou bem'}" if ansible else "nenhuma execução", "link": "#/ansible"},
            {"id": "infra", "label": "OpenTofu", "ok": ws > 0, "detail": f"{ws} workspace{'s' if ws > 1 else ''}" if ws else "nenhum workspace", "link": "#/infra"},
        ]

    def _app_detail(self, a, last) -> dict[str, Any]:
        d = {"Tipo": {"web": "Aplicação web", "worker": "Worker (sem porta)", "cron": "Cron job", "compose": "Docker Compose"}.get(a["kind"], a["kind"]), "Branch": a["branch"], "Estratégia de publicação": {"rolling": "Rolling (padrão)", "canary": "Canário", "bluegreen": "Blue-green"}.get(a["strategy"], a["strategy"]),
             "Memória / CPU": f"{a['memory']} / {a['cpus']}"}
        if a["kind"] in ("web", "compose"):
            d["Porta do container"] = a["container_port"]
            d["Health check"] = a["health_path"]
            d["Domínio"] = a["domain"] or "—"
        if last:
            d["Último deploy"] = f"#{last['id']} {last['status']} · {(last['commit_sha'] or '')[:7]}"
        d["Aprovação manual"] = "sim" if a["require_approval"] else "não"
        d["CI exigido"] = "sim" if a["require_ci"] else "não"
        return d

    def _db_detail(self, d, stt) -> dict[str, Any]:
        return {"Motor": engine_label(d["engine"]), "Estado": "rodando" if stt == "running" else stt, "Porta local": d["port"], "Backup automático": f"a cada {d['backup_every_h']} h (guarda {d['backup_keep']})",
                "Último backup": time.strftime("%d/%m %H:%M", time.localtime(d["last_backup_at"])) if d["last_backup_at"] else "nunca"}
