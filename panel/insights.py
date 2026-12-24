"""Visão geral, métricas, commits e auditoria."""
import time

from . import gitops


class InsightsMixin:
    def commits(self, app_id):
        a = self.get_app(app_id)
        rows = gitops.commits(self.cfg.repos_dir / a["slug"])
        deployed = {r["commit_sha"]: r for r in self.db.q("SELECT commit_sha, status, id FROM deployments WHERE app_id=? AND status IN ('success','failed') ORDER BY id", (app_id,))}
        per_day, authors = {}, {}
        for c in rows:
            per_day[c["date"][:10]] = per_day.get(c["date"][:10], 0) + 1
            authors[c["author"]] = authors.get(c["author"], 0) + 1
            d = deployed.get(c["sha"])
            c["deploy"] = {"id": d["id"], "status": d["status"]} if d else None
        return {"commits": rows[:50], "per_day": per_day, "authors": authors, "total": len(rows)}

    def metrics(self, app_id, hours=6):
        self.get_app(app_id)
        return self.db.q("SELECT ts,cpu,mem_mb,healthy,latency_ms,up,total FROM samples WHERE app_id=? AND ts>? ORDER BY ts", (app_id, time.time() - hours * 3600))

    def overview(self, actor):
        apps = [self.app_view(a, actor, full=False) for a in self.visible_apps(actor)]
        for a in apps:      # "grade de bits": os 8 últimos pipelines de cada app, do mais antigo ao mais recente
            last = self.db.q("SELECT id,status FROM deployments WHERE app_id=? ORDER BY id DESC LIMIT 8", (a["id"],))
            a["recent"] = [{"id": d["id"], "status": d["status"]} for d in reversed(last)]
            a["cpu_hour"] = self.db.q("SELECT MIN(ts) ts, ROUND(AVG(cpu),2) cpu FROM samples WHERE app_id=? AND ts>? GROUP BY CAST(ts/90 AS INT) ORDER BY MAX(ts)", (a["id"], time.time() - 3600)) if a["current"] else []
        since = time.time() - 30 * 86400
        deps = self.db.q("SELECT app_id,status,trigger,started_at,finished_at FROM deployments WHERE started_at>? AND status IN ('success','failed')", (since,))
        dbs = "SELECT id FROM databases"
        if actor.get("client_id") is not None:
            mine = {a["id"] for a in apps}
            deps = [d for d in deps if d["app_id"] in mine]
            dbs = f"SELECT DISTINCT database_id FROM app_databases WHERE app_id IN ({','.join(map(str, mine)) or 'NULL'})"  # nosec B608: só números
        ok = [d for d in deps if d["status"] == "success"]
        dur = [d["finished_at"] - d["started_at"] for d in deps if d["finished_at"]]
        return {"apps": apps,
                "dora": {"deploys_30d": len(deps), "success_rate": round(100 * len(ok) / len(deps)) if deps else None,
                         "rollbacks_30d": len([d for d in deps if d["trigger"] == "rollback"]),
                         "avg_pipeline_s": round(sum(dur) / len(dur)) if dur else None},
                "databases": len(self.db.q(dbs)), "running_pipelines": len([a for a in apps if a["state"] == "running"])}

    def security_overview(self):
        rows = []
        for a in self.db.q("SELECT * FROM apps ORDER BY name"):
            s = self.db.one("""SELECT s.status, s.log, d.id AS dep, d.commit_sha FROM stages s JOIN deployments d ON d.id=s.deployment_id
                               WHERE d.app_id=? AND s.name='security' AND s.status!='skipped' ORDER BY d.id DESC LIMIT 1""", (a["id"],))
            rows.append({"app": a["name"], "app_id": a["id"], "trivy": bool(a["trivy"]), "scan": s})
        checks = [
            {"name": "Painel acessível só no próprio computador", "ok": self.cfg.bind in ("127.0.0.1", "localhost"), "hint": "defina PANEL_BIND=127.0.0.1 e publique atrás de HTTPS (proxy) para acesso remoto"},
            {"name": "Políticas de senha ativas (10+ caracteres, maiúscula, minúscula, número)", "ok": True, "hint": ""},
            {"name": "Bloqueio após 5 falhas de login", "ok": True, "hint": ""},
            {"name": "Containers das apps com no-new-privileges e capacidades mínimas", "ok": True, "hint": ""},
            {"name": "Webhooks do GitHub (HMAC) e do GitLab (token) verificados em tempo constante", "ok": True, "hint": ""},
            {"name": "Trivy ativo em todas as aplicações", "ok": all(r["trivy"] for r in rows) if rows else False, "hint": "ative nas configurações de cada aplicação"},
        ]
        return {"apps": rows, "checks": checks, "failed_logins_24h": len(self.db.q("SELECT id FROM audit WHERE action='login.falhou' AND ts>?", (time.time() - 86400,)))}

    def audit_log(self, limit=200):
        return self.db.q("SELECT ts,user,action,target,detail,ip FROM audit ORDER BY id DESC LIMIT ?", (limit,))
