"""Visão geral, métricas e commits."""
import json
import time
from typing import Any

from . import diagnose, gitops
from .area import Area
from .accounts import env_steps, scan_link
from .appfacts import WARNINGS
from .pipelinebase import STAGE_LABELS


APP_SERIES = "ROUND(AVG(cpu),2) cpu,ROUND(AVG(mem_mb),1) mem_mb,MIN(healthy) healthy"
# na aba Métricas cada ponto guarda o pior momento do intervalo (um pico não some) e quantas leituras deram certo
METRIC_SERIES = """ROUND(MAX(cpu),2) cpu,ROUND(MAX(mem_mb),1) mem_mb,MIN(healthy) healthy,ROUND(MAX(latency_ms),1) latency_ms,
                   MIN(up) up,MAX(total) total,SUM(healthy) ok,COUNT(*) n"""
METRIC_POINTS = 240


class InsightsMixin(Area):
    def commits(self, app_id) -> dict[str, Any]:
        a = self.p.apps.get_app(app_id)
        rows = gitops.commits(self.cfg.repos_dir / a["slug"])
        deployed = {r["commit_sha"]: r for r in self.db.q("SELECT commit_sha, status, id FROM deployments WHERE app_id=? AND status IN ('success','failed') ORDER BY id", (app_id,))}
        per_day, authors = {}, {}
        for c in rows:
            per_day[c["date"][:10]] = per_day.get(c["date"][:10], 0) + 1
            authors[c["author"]] = authors.get(c["author"], 0) + 1
            d = deployed.get(c["sha"])
            c["deploy"] = {"id": d["id"], "status": d["status"]} if d else None
        return {"commits": rows[:50], "per_day": per_day, "authors": authors, "total": len(rows)}

    def metrics(self, app_id, hours=6) -> list[Any]:
        self.p.apps.get_app(app_id)
        return self.p.monitoring._series("samples", METRIC_SERIES, "app_id=? AND ts>?", (app_id, time.time() - hours * 3600), hours, METRIC_POINTS)

    def overview(self, actor) -> dict[str, Any]:
        apps, staff = self.p.apps.app_views(self.p.orgs.visible_apps(actor), actor), actor.get("client_id") is None
        for a in apps:
            a.update(self.app_trouble(a))
        since = time.time() - 30 * 86400
        deps = self.db.q(f"SELECT d.app_id,d.status,d.trigger,d.started_at,d.finished_at,{WARNINGS} FROM deployments d WHERE d.started_at>? AND d.status IN ('success','failed')", (since,))      # nosec B608: WARNINGS é constante
        dbs = "SELECT id FROM databases"
        if not staff:
            mine = {a["id"] for a in apps}
            deps = [d for d in deps if d["app_id"] in mine]
            dbs = f"SELECT DISTINCT database_id FROM app_databases WHERE app_id IN ({','.join(map(str, mine)) or 'NULL'})"  # nosec B608: só números
        ok = [d for d in deps if d["status"] == "success"]
        dur = [d["finished_at"] - d["started_at"] for d in deps if d["finished_at"]]
        return {"apps": apps,
                "dora": {"deploys_30d": len(deps), "success_rate": round(100 * len(ok) / len(deps)) if deps else None,
                         "success_30d": len(ok), "warnings_30d": len([d for d in ok if d["warnings"]]), "rollbacks_30d": len([d for d in deps if d["trigger"] == "rollback"]),
                         "avg_pipeline_s": round(sum(dur) / len(dur)) if dur else None},
                "activity": self._recent_activity([a["id"] for a in apps]),
                "focus": self._focus(apps, staff),
                "last_backup": self.db.one("SELECT MAX(created_at) ts FROM backups WHERE kind='database' AND status='ok'")["ts"] if staff else None,
                # servidor, bancos e catálogo são da plataforma, não das organizações
                "host": self._host_now() if staff else None, "databases_state": self._databases_state() if staff else None,
                "services": self.p.catalog.services_on_air() if staff else None,
                "databases": len(self.db.q(dbs)), "running_pipelines": len([a for a in apps if a["state"] == "running"])}

    def _host_now(self) -> dict[str, Any] | None:
        """Uso do computador do painel na última leitura, em %, com o limite de aviso de cada recurso. None antes da primeira leitura."""
        s = self.db.one("SELECT * FROM host_samples ORDER BY ts DESC LIMIT 1")
        if not s:
            return None
        th = self.p.monitoring.thresholds()
        return {"ts": s["ts"], "cpu": {"pct": s["cpu"], "limit": th["alert_cpu"], "busy": json.loads(s["busy"] or "[]")},
                "mem": {"pct": round(100 * s["mem_used_mb"] / max(s["mem_total_mb"], 1), 1), "limit": th["alert_mem"]},
                "disk": {"pct": round(100 * s["disk_used_gb"] / max(s["disk_total_gb"], 0.01), 1), "limit": th["alert_disk"]}}

    def _databases_state(self) -> dict[str, Any]:
        """Quantos bancos estão no ar, quantos pararam e quantos estão com o backup atrasado."""
        rows = self.db.q("""SELECT d.backup_every_h,d.last_backup_at,d.created_at,
                            (SELECT up FROM ctr_samples WHERE kind='db' AND ref_id=d.id ORDER BY ts DESC LIMIT 1) up FROM databases d""")
        return {"up": len([d for d in rows if d["up"]]), "down": len([d for d in rows if d["up"] == 0]), "late": len([d for d in rows if self.p.monitoring.backup_late(d)])}

    def _focus(self, apps, staff=True) -> dict[str, Any] | None:
        """A publicação que a Visão geral mostra etapa por etapa: a que está andando; sem ela, a que falhou, a que espera aprovação ou a mais nova."""
        last = [(a, a["last_deployment"]) for a in apps if a["last_deployment"]]
        if not last:
            return None
        rank = {"running": 0, "queued": 0, "failed": 1, "waiting": 2}
        app, dep = min(last, key=lambda x: (rank.get(x[1]["status"], 3), -x[1]["id"]))
        d = self.db.one(f"SELECT d.id,d.status,d.trigger,d.commit_sha,d.commit_msg,d.commit_author,d.branch,d.started_at,d.finished_at,{WARNINGS} FROM deployments d WHERE d.id=?", (dep["id"],))  # nosec B608: WARNINGS é constante
        stages = self.db.q("SELECT name,status,known,started_at,finished_at,doing FROM stages WHERE deployment_id=? ORDER BY ord", (dep["id"],))
        return {**d, "idle_tests": self.p.testing.idle_view(self.p.apps.get_app(app["id"]), stages, d["trigger"]) if staff else None, "app_id": app["id"], "app": app["name"], "problem": app["problem"], "live_sha": (app["current"] or {}).get("commit_sha"), "slow": self.p.deploys.slow_stage(dep["id"]),
                "stages": [{**s, "label": STAGE_LABELS.get(s["name"], s["name"])} for s in stages]}

    def app_trouble(self, view) -> dict[str, Any]:
        """Por que a última publicação falhou e desde quando a aplicação não responde."""
        ld = view["last_deployment"]
        return {"problem": self._why_failed(ld["id"]) if ld and ld["status"] == "failed" else None,
                "last_ok_ts": self.db.one("SELECT MAX(ts) ts FROM samples WHERE app_id=? AND healthy=1", (view["id"],))["ts"] if view["state"] == "down" else None}

    def app_summary(self, actor, app_id, hours=6) -> dict[str, Any]:
        """Aba Resumo: situação, consumo e as últimas publicações, em uma chamada só."""
        a, now = self.p.apps.get_app(app_id), time.time()
        view = self.p.apps.app_view(a, actor, full=False)
        last = view["sample"] if view["sample"] and view["sample"]["ts"] > now - hours * 3600 else None
        state, why = self.p.monitoring.app_situation(a, last)
        unwell = not view["current"] or view["state"] == "down" or (view["last_deployment"] or {}).get("status") == "failed"       # no ar e bem: o código tem outro jeito de achar o banco
        return {"need": self.p.apps.db_need(a) if unwell and actor.get("client_id") is None else None, **self.app_trouble(view), "health": {"state": state, "why": why}, "deployments": self.p.deploys.deployments(app_id, 5),
                "uptime_24h": self.db.one("SELECT ROUND(100.0*AVG(healthy),2) v FROM samples WHERE app_id=? AND ts>?", (app_id, now - 86400))["v"],
                "series": self.p.monitoring._series("samples", APP_SERIES, "app_id=? AND ts>?", (app_id, now - hours * 3600), hours) if last else [],
                "databases": self._summary_databases(app_id) if actor.get("client_id") is None else [], "volumes": len(view["volumes"])}

    def _summary_databases(self, app_id) -> list[Any]:
        return self.db.q("""SELECT d.id,d.name,d.engine,(SELECT MAX(created_at) FROM backups b WHERE b.kind='database' AND b.ref_id=d.id AND b.status='ok') last_backup
                            FROM app_databases x JOIN databases d ON d.id=x.database_id WHERE x.app_id=? ORDER BY d.name""", (app_id,))

    def _why_failed(self, dep_id) -> dict[str, Any] | None:
        """O motivo da falha em uma frase: a explicação do diagnóstico ou, sem ela, a linha do erro."""
        d = self.p.assistant.diagnosis_for(dep_id)
        if not d:
            return None
        stage = diagnose.STAGE_LABEL.get(d.get("stage"), "")
        if d.get("matched"):
            return {"stage": stage, "cause": d["cause"]}
        where = f"parou na etapa {stage}" if stage else ""
        return {"stage": stage, "cause": ": ".join(x for x in (where, d.get("first_error")) if x)}

    def _recent_activity(self, app_ids, limit=8) -> list[Any]:
        """As últimas publicações de todas as aplicações que a pessoa pode ver."""
        if not app_ids:
            return []
        ids = ",".join(str(int(i)) for i in app_ids)
        return self.db.q(f"""SELECT d.id,d.app_id,a.name app,d.status,d.trigger,d.started_at,d.finished_at,d.created_by,d.commit_msg,d.commit_sha,d.rollback_of,{WARNINGS} FROM deployments d
                             JOIN apps a ON a.id=d.app_id WHERE d.app_id IN ({ids}) ORDER BY d.id DESC LIMIT ?""", (limit,))  # nosec B608: só números

    def security_overview(self) -> dict[str, Any]:
        rows = []
        for a in self.db.q("SELECT * FROM apps ORDER BY name"):
            s = self.db.one("""SELECT s.status, s.log, d.id AS dep, d.commit_sha FROM stages s JOIN deployments d ON d.id=s.deployment_id
                               WHERE d.app_id=? AND s.name='security' AND s.status!='skipped' ORDER BY d.id DESC LIMIT 1""", (a["id"],))
            rows.append({"app": a["name"], "app_id": a["id"], "trivy": bool(a["trivy"]), "scan": s})
        checks = [
            {"name": "Painel aberto na rede local só com HTTPS" if self.p.network.lan_on() else "Painel acessível só no próprio computador", "ok": self.cfg.bind in ("127.0.0.1", "localhost"), "hint": "defina PANEL_BIND=127.0.0.1 e publique atrás de HTTPS (proxy) para acesso remoto", "steps": env_steps("PANEL_BIND=127.0.0.1")},
            {"name": "Políticas de senha ativas (10+ caracteres, maiúscula, minúscula, número)", "ok": True, "hint": ""},
            {"name": "Bloqueio após 5 falhas de login", "ok": True, "hint": ""},
            {"name": "Containers das apps com no-new-privileges e capacidades mínimas", "ok": True, "hint": ""},
            {"name": "Webhooks do GitHub (HMAC) e do GitLab (token) verificados em tempo constante", "ok": True, "hint": ""},
            {"name": "Trivy ativo em todas as aplicações", "ok": all(r["trivy"] for r in rows) if rows else False, "hint": "ative nas configurações de cada aplicação", "go": scan_link([{"id": r["app_id"], "trivy": r["trivy"]} for r in rows])},
        ]
        return {"apps": rows, "checks": checks, "failed_logins_24h": len(self.db.q("SELECT id FROM audit WHERE action='login.falhou' AND ts>?", (time.time() - 86400,)))}
