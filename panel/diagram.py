"""Diagrama da plataforma: nós (repositórios, aplicações, bancos, servidores, proxy, containers) e ligações, com posições salvas."""
import json
import re

COORD = 100000


class DiagramMixin:
    def diagram(self):
        nodes, edges = [], []
        owners = self._owner_map()
        live = {c["name"]: c for c in self.engine.list_containers()} if self.engine.available()[0] else {}
        servers = {s["id"]: s for s in self.db.q("SELECT * FROM servers")}
        has_domain = False
        used_servers = set()
        for a in self.db.q("SELECT * FROM apps ORDER BY name"):
            aid = f"app:{a['id']}"
            smp = self.db.one("SELECT healthy FROM samples WHERE app_id=? ORDER BY ts DESC LIMIT 1", (a["id"],))
            if a["id"] in self._running:
                st = "running"
            elif not a["current_deployment_id"]:
                st = "new"
            else:
                st = "ok" if (smp is None or smp["healthy"]) else "bad"
            reps = self.db.q("SELECT * FROM replicas WHERE app_id=? ORDER BY idx", (a["id"],))
            last = self.db.one("SELECT id,status,commit_sha,commit_msg,started_at,trigger FROM deployments WHERE app_id=? ORDER BY id DESC LIMIT 1", (a["id"],))
            typ = {"web": "web", "worker": "worker", "cron": "cron", "compose": "compose"}.get(a["kind"], "web")
            if typ == "cron":
                sub = f"cron · {a['schedule'] or 'sem agenda'}"
            elif typ == "worker":
                sub = f"worker · {len(reps) or a['replicas']} instância(s)"
            elif typ == "compose":
                sub = f"compose · {len(json.loads(a['compose_services'] or '[]'))} serviço(s)" + (f" · {a['domain']}" if a["domain"] else "")
            else:
                sub = f"{len(reps) or a['replicas']} réplica(s) · :{a['container_port']}" + (f" · {a['domain']}" if a["domain"] else "")
            if a["preview_of"]:
                sub = f"preview do PR #{a['pr_number']} · {a['pr_title'][:30]}"
            nodes.append({"id": aid, "kind": "app", "ref": a["id"], "label": a["name"], "sub": sub, "status": st, "app_type": typ, "preview": bool(a["preview_of"]),
                          "detail": self._app_detail(a, reps, last), "last": last and {"id": last["id"], "status": last["status"], "sha": (last["commit_sha"] or "")[:7]},
                          "cfg": {"domain": a["domain"], "container_port": a["container_port"], "health_path": a["health_path"], "strategy": a["strategy"], "kind": a["kind"], "schedule": a["schedule"],
                                  "has_ci": bool(a["require_ci"]), "approval": bool(a["require_approval"]), "replicas": len(reps) or a["replicas"], "auto_deploy": bool(a["auto_deploy"])}})
            if a["preview_of"]:
                edges.append({"id": f"app:{a['preview_of']}>{aid}", "from": f"app:{a['preview_of']}", "to": aid, "kind": "preview", "label": f"PR #{a['pr_number']}", "removable": False})
            rid = f"repo:{a['id']}"
            nodes.append({"id": rid, "kind": "repo", "ref": a["id"], "label": re.sub(r"^https?://(www\.)?", "", re.sub(r"\.git$", "", self._redact(a["repo_url"])))[-38:], "sub": f"branch {a['branch']}", "status": "ok"})
            edges.append({"id": f"{rid}>{aid}", "from": rid, "to": aid, "kind": "deploy", "label": "pipeline" + (" + CI" if a["require_ci"] else ""), "removable": False})
            if a["domain"]:
                has_domain = True
                edges.append({"id": f"proxy>{aid}", "from": "proxy", "to": aid, "kind": "http", "label": a["domain"], "removable": False})
            for sid in {r["server_id"] for r in reps}:
                used_servers.add(sid)
                edges.append({"id": f"{aid}>server:{sid or 'local'}", "from": aid, "to": f"server:{sid or 'local'}", "kind": "runs", "label": f"{sum(1 for r in reps if r['server_id'] == sid)}x", "removable": False})
        for d in self.db.q("SELECT * FROM databases ORDER BY name"):
            did = f"db:{d['id']}"
            stt = self.engine.status(d["container"])
            nodes.append({"id": did, "kind": "db", "ref": d["id"], "label": d["name"], "sub": f"{d['engine']} · 127.0.0.1:{d['port']}", "status": "ok" if stt == "running" else "bad",
                          "detail": self._db_detail(d, stt)})
            for ln in self.db.q("SELECT app_id, env_name FROM app_databases WHERE database_id=?", (d["id"],)):
                edges.append({"id": f"app:{ln['app_id']}>{did}", "from": f"app:{ln['app_id']}", "to": did, "kind": "data", "label": ln["env_name"], "removable": True})
        if has_domain:
            nodes.append({"id": "proxy", "kind": "proxy", "ref": 0, "label": "Proxy HTTPS (Caddy)", "sub": "certificados automáticos", "status": "ok" if live.get("tb-proxy", {}).get("state") == "running" else "bad"})
        for sid in used_servers | ({None} if not used_servers else set()):
            if sid is None or sid not in servers:
                nodes.append({"id": "server:local", "kind": "server", "ref": 0, "label": "Este computador", "sub": "Docker local", "status": "ok"})
            else:
                s = servers[sid]
                nodes.append({"id": f"server:{sid}", "kind": "server", "ref": sid, "label": s["name"], "sub": f"{s['ssh_user']}@{s['host']}", "status": "ok" if s["status"] == "online" else "bad"})
        if not any(n["id"] == "server:local" for n in nodes):
            nodes.append({"id": "server:local", "kind": "server", "ref": 0, "label": "Este computador", "sub": "Docker local", "status": "ok"})
        mon = [c for c in live.values() if c["labels"].get("com.docker.compose.project") == "monitoring"]
        if mon:
            nodes.append({"id": "monitoring", "kind": "monitoring", "ref": 0, "label": "Monitoramento", "sub": f"{sum(c['state'] == 'running' for c in mon)}/{len(mon)} containers · Prometheus, Grafana, Alertmanager", "status": "ok" if all(c["state"] == "running" for c in mon) else "bad"})
            nodes.append({"id": "panel", "kind": "panel", "ref": 0, "label": "OpsHub", "sub": "métricas e alertas", "status": "ok"})
            edges.append({"id": "monitoring>panel", "from": "monitoring", "to": "panel", "kind": "metrics", "label": "scrape / alertas", "removable": False})
        for name, c in live.items():
            if name not in owners and c["labels"].get("com.docker.compose.project") != "monitoring":
                nodes.append({"id": f"ext:{name}", "kind": "container", "ref": 0, "label": name, "sub": c["image"], "status": "ok" if c["state"] == "running" else "paused" if c["state"] == "paused" else "bad", "external": True})
        for w in self.db.q("SELECT id,name FROM infra_workspaces ORDER BY name"):
            wid = f"infra:{w['id']}"
            last = self.db.one("SELECT action,status,started_at FROM infra_runs WHERE workspace_id=? ORDER BY id DESC LIMIT 1", (w["id"],))
            nodes.append({"id": wid, "kind": "infra", "ref": w["id"], "label": w["name"], "sub": "OpenTofu/Terraform" + (f" · último: {last['action']} {last['status']}" if last else " · nunca executado"),
                          "status": "bad" if last and last["status"] == "failed" else "ok", "detail": {"Código": "infra/…", "Última execução": f"{last['action']} ({last['status']})" if last else "—"}})
            for n in list(nodes):
                if n["kind"] == "server" and n["label"].startswith(w["name"] + "-worker"):
                    edges.append({"id": f"{wid}>{n['id']}", "from": wid, "to": n["id"], "kind": "provision", "label": "provisiona", "removable": False})
        pos = {r["id"]: {"x": r["x"], "y": r["y"]} for r in self.db.q("SELECT * FROM diagram_pos")}
        for n in nodes:
            if n["id"] in pos:
                n.update(pos[n["id"]])
        # relações para o inspetor: quem está ligado a quem (nos dois sentidos)
        label = {n["id"]: n["label"] for n in nodes}
        for n in nodes:
            n["links"] = [{"id": e["to"] if e["from"] == n["id"] else e["from"], "label": label.get(e["to"] if e["from"] == n["id"] else e["from"], ""), "kind": e["kind"], "dir": "out" if e["from"] == n["id"] else "in", "text": e["label"]}
                          for e in edges if n["id"] in (e["from"], e["to"])]
        return {"nodes": nodes, "edges": edges, "integrations": self.integration_status()}

    def integration_status(self):
        """Resumo honesto do que está realmente integrado (lido do banco, sem chamadas de rede)."""
        db = self.db
        now = __import__("time").time()
        gh = bool(db.setting("github_token") or db.setting("gitlab_token"))
        apps = db.q("SELECT id,repo_url,domain FROM apps WHERE preview_of IS NULL")
        smp = db.one("SELECT MAX(ts) t FROM samples")["t"]
        ansible = db.one("SELECT status,started_at FROM ansible_runs ORDER BY id DESC LIMIT 1")
        ws = db.one("SELECT COUNT(*) n FROM infra_workspaces")["n"]
        notif = bool(db.setting("notify_urls") or db.setting("notify_webhook") or db.setting("wa_phone_id"))
        ok_engine = self.engine.available()[0]
        px = bool(db.setting("proxy_enabled") == "1" or any(a["domain"] for a in apps))
        return [
            {"id": "docker", "label": "Docker", "ok": bool(ok_engine), "detail": "motor de containers respondendo" if ok_engine else "Docker indisponível", "link": "#/docker"},
            {"id": "github", "label": "GitHub / GitLab", "ok": gh, "detail": "token configurado" if gh else "sem token: sem CI, status em commits nem previews", "link": "#/github"},
            {"id": "proxy", "label": "Proxy HTTPS", "ok": px, "detail": "há domínios publicados" if px else "nenhum domínio configurado", "link": "#/settings/plataforma"},
            {"id": "monitoring", "label": "Monitoramento", "ok": bool(smp and now - smp < 120), "detail": "coletando métricas agora" if smp and now - smp < 120 else "sem coleta recente", "link": "#/monitoring"},
            {"id": "notify", "label": "Notificações", "ok": notif, "detail": "canal configurado" if notif else "nenhum canal (Slack/Teams/WhatsApp)", "link": "#/settings/plataforma"},
            {"id": "ansible", "label": "Ansible", "ok": bool(ansible and ansible["status"] == "success"), "detail": f"última execução: {ansible['status']}" if ansible else "nenhuma execução", "link": "#/ansible"},
            {"id": "infra", "label": "OpenTofu", "ok": ws > 0, "detail": f"{ws} workspace(s)" if ws else "nenhum workspace", "link": "#/infra"},
        ]

    def _app_detail(self, a, reps, last):
        d = {"Tipo": {"web": "Aplicação web", "worker": "Worker (sem porta)", "cron": "Cron job", "compose": "Docker Compose"}.get(a["kind"], a["kind"]), "Branch": a["branch"], "Estratégia de deploy": {"rolling": "Rolling (padrão)", "canary": "Canário", "bluegreen": "Blue-green"}.get(a["strategy"], a["strategy"]),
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

    def _db_detail(self, d, stt):
        import time
        return {"Motor": d["engine"], "Estado": "rodando" if stt == "running" else stt, "Porta local": d["port"], "Backup automático": f"a cada {d['backup_every_h']} h (guarda {d['backup_keep']})",
                "Último backup": time.strftime("%d/%m %H:%M", time.localtime(d["last_backup_at"])) if d["last_backup_at"] else "nunca"}

    @staticmethod
    def _redact(url):
        return re.sub(r"//[^@/]+@", "//", url or "")

    def diagram_save(self, actor, positions):
        self.require(actor, "dev")
        if not isinstance(positions, dict) or len(positions) > 500:
            raise self.Error("posições inválidas")
        for k, v in positions.items():
            if not re.match(r"^[A-Za-z0-9:_.-]{1,140}$", str(k)) or not isinstance(v, dict):
                raise self.Error("posição inválida")
            try:
                x, y = float(v["x"]), float(v["y"])
            except (KeyError, TypeError, ValueError):
                raise self.Error("posição inválida") from None
            if abs(x) > COORD or abs(y) > COORD:
                raise self.Error("posição fora dos limites")
            self.db.x("INSERT OR REPLACE INTO diagram_pos(id,x,y) VALUES(?,?,?)", (k, x, y))
        return {"ok": True}

    def diagram_reset(self, actor):
        self.require(actor, "dev")
        self.db.x("DELETE FROM diagram_pos")
        self.db.audit(actor["username"], "diagrama.reorganizado")
        return {"ok": True}
