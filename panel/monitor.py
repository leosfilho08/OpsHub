"""Monitoramento central: métricas do host, dos servidores, apps e bancos; alertas; DORA; exposição para o Prometheus."""
import json
import os
import shutil
import time
from typing import Any

from . import inbox, legacy
from .area import Area
from .busy import busy_text
from .db import ident
from .usagealerts import LIMITS

DEFAULT_THRESHOLDS = {"alert_cpu": 90, "alert_mem": 90, "alert_disk": 85}
_prev: dict[str, Any] = {"cpu": None}


def read_host(path="/") -> dict[str, Any] | None:
    """CPU/memória/disco/carga do computador do painel, lendo /proc (sem dependências). Devolve None se não for Linux."""
    try:
        with open("/proc/stat") as f:
            parts = [int(x) for x in f.readline().split()[1:]]
        idle, total = parts[3] + (parts[4] if len(parts) > 4 else 0), sum(parts)
        cpu = 0.0
        if _prev["cpu"]:
            di, dt = idle - _prev["cpu"][0], total - _prev["cpu"][1]
            cpu = round(100.0 * (1 - di / dt), 1) if dt > 0 else 0.0
        _prev["cpu"] = (idle, total)
        mem = {}
        with open("/proc/meminfo") as f:
            for line in f:
                k, v = line.split(":", 1)
                mem[k] = int(v.split()[0])
        total_mb = mem["MemTotal"] / 1024
        used_mb = (mem["MemTotal"] - mem.get("MemAvailable", mem.get("MemFree", 0))) / 1024
        du = shutil.disk_usage(path)
        return {"cpu": cpu, "load1": round(os.getloadavg()[0], 2), "mem_used_mb": round(used_mb, 1), "mem_total_mb": round(total_mb, 1),
                "disk_used_gb": round(du.used / 2**30, 2), "disk_total_gb": round((du.used + du.free) / 2**30, 2)}      # o que dá para usar: parte do disco pode estar reservada ao sistema
    except Exception:  # noqa: BLE001
        return None


CHART_POINTS = 80           # pontos por gráfico do resumo da aplicação
SPARK_POINTS = 40           # e pela linha pequena de cada aplicação no Monitoramento
HISTORY_SECONDS = 15


def downsample(rows, n=120):
    if len(rows) <= n:
        return rows
    step = len(rows) / n
    return [rows[int(i * step)] for i in range(n)]


def _prom_escape(v) -> str:
    return str(v).replace("\\", "\\\\").replace('"', '\\"').replace("\n", " ")


def alert_link(key):
    """Para onde o aviso leva: a tela onde o problema se resolve."""
    k = key or ""
    if k.startswith("test.failed:"):
        return f"#/apps/{k.split(':')[1]}/tests"
    if k.startswith("app.usage."):
        return f"#/apps/{k.split(':')[1]}/metrics"
    for pre, to in (("ansible.", "#/ansible"), ("backup", "#/backups"), ("tunnel", "#/network/dominios"), ("check", "#/checks"), ("finding", "#/checks"), ("sec:", "#/checks"), ("cert", "#/network/dominios"), ("server", "#/servers"), ("service", "#/catalog/installed"), ("host", "#/monitoring"), ("heartbeat", "#/settings/avisos"), ("vault", "#/vaults")):
        if k.startswith(pre):
            return to
    return "#/monitoring"


class MonitorMixin(Area):
    host_reader = staticmethod(read_host)
    _history = None             # o último histórico montado, para as telas abertas ao mesmo tempo

    # ------------------------------------------------------------------ coleta
    def sample_host(self, now):
        h = self.host_reader(str(self.cfg.data_dir))
        if h:
            busy = self.busy_now() if h["cpu"] >= self.thresholds()["alert_cpu"] else []        # só com o processador alto: a leitura leva um segundo
            self.db.x("INSERT INTO host_samples(ts,cpu,load1,mem_used_mb,mem_total_mb,disk_used_gb,disk_total_gb,busy) VALUES(?,?,?,?,?,?,?,?)",
                      (now, h["cpu"], h["load1"], h["mem_used_mb"], h["mem_total_mb"], h["disk_used_gb"], h["disk_total_gb"], json.dumps(busy, ensure_ascii=False) if busy else ""))
        return h

    def sample_databases(self, now, stats) -> None:
        rows = []
        for d in self.db.q("SELECT * FROM databases"):
            up = 1 if self.p.data.database_now(d)["status"] == "running" else 0
            cpu, mem = stats.get(d["container"], (0.0, 0.0))
            rows.append((now, "db", d["id"], d["container"], "local", cpu, mem, up))
        self.db.many("INSERT INTO ctr_samples(ts,kind,ref_id,name,server,cpu,mem_mb,up) VALUES(?,?,?,?,?,?,?,?)", rows)

    def sample_services(self, now, stats) -> None:
        """Serviços do catálogo. O que a pessoa parou de propósito não é falha e fica de fora."""
        rows = []
        for s in self.db.q("SELECT id,container FROM services WHERE status='running'"):
            cpu, mem = stats.get(s["container"], (0.0, 0.0))
            rows.append((now, "svc", s["id"], s["container"], "local", cpu, mem, 1 if self.engine.status(s["container"]) == "running" else 0))
        self.db.many("INSERT INTO ctr_samples(ts,kind,ref_id,name,server,cpu,mem_mb,up) VALUES(?,?,?,?,?,?,?,?)", rows)

    def services_now(self) -> list[tuple[Any, Any]]:
        """Serviços do catálogo que deveriam estar no ar, cada um com as duas últimas amostras (a mais nova primeiro)."""
        return [(s, self.db.q("SELECT ts,cpu,mem_mb,up FROM ctr_samples WHERE kind='svc' AND ref_id=? AND ts>? ORDER BY ts DESC LIMIT 2", (s["id"], s["created_at"] or 0)))
                for s in self.db.q("SELECT id,name,title,container,created_at FROM services WHERE status='running' ORDER BY name")]

    def app_situation(self, a, last) -> tuple[str, str]:
        """(estado, frase) do que está acontecendo com a aplicação agora, para quem lê a tela."""
        if a["current_deployment_id"] is None:
            return "off", "Ainda não foi publicada. Faça a primeira publicação."
        if a["stopped_at"]:
            return "off", "Parada de propósito. Use Ligar para voltar ao ar."
        if a["kind"] == "cron":
            return "off", "Tarefa agendada: roda no horário marcado e termina."
        if not last:
            return "wait", "Aguardando a primeira leitura, que sai em até 15 segundos."
        if last["up"] and last["up"] == last["total"]:
            return "ok", ""
        if last["up"]:
            return "warn", f"{last['up']} de {last['total']} partes respondem. Veja os logs das que pararam."
        if a["kind"] == "worker":
            return "bad", "O container não está em execução. Veja os logs da aplicação."
        codes = [c for c in self.p._health.get(a["id"], {}).get("codes", []) if c]
        if codes:
            return "bad", f"O container responde, mas {a['health_path']} devolve o código {codes[0]}." + (" Troque o caminho do health check na configuração da aplicação." if codes[0] == 404 else " Veja os logs da aplicação.")
        return "bad", "Nada responde na porta da aplicação. O container pode ter parado: veja os logs."

    def sample_proxy(self) -> tuple[bool, bool]:
        enabled = self.db.setting("proxy_enabled") == "1"
        return enabled, (self.engine.status("tb-proxy") == "running") if enabled else False

    def check_servers_tick(self) -> None:
        for s in self.db.q("SELECT * FROM servers"):
            eng = self.engine.for_server(s)
            ok, detail = eng.available()
            self.db.x("UPDATE servers SET status=?, detail=?, checked_at=? WHERE id=?", ("online" if ok else "offline", str(detail)[:300], time.time(), s["id"]))

    # ------------------------------------------------------------------ alertas
    def thresholds(self) -> dict[Any, Any]:
        return {k: float(self.db.setting(k) or v) for k, v in {**DEFAULT_THRESHOLDS, **{k: x[1] for k, x in LIMITS.items()}}.items()}

    def set_thresholds(self, actor, d) -> None:
        self.require(actor, "admin")
        new = {}
        for k in (*DEFAULT_THRESHOLDS, *LIMITS):
            if d.get(k) is None:
                continue
            if k in LIMITS:
                new[k] = self._limit_value(d[k], k, *LIMITS[k][2:])
                continue
            try:
                new[k] = float(d[k])
            except (TypeError, ValueError):
                raise self.Error(f"{k}: número inválido") from None
            if not 10 <= new[k] <= 100:
                raise self.Error(f"{k}: use um valor entre 10 e 100")
        for k, v in new.items():
            self.db.set_setting(k, str(v))
        self.db.audit(actor["username"], "alertas.limites", "", ",".join(f"{k}={v:g}" for k, v in new.items()))

    def set_alert(self, key, firing, severity="warning", title="", detail="", ev_fire="alert.firing", ev_res="alert.resolved") -> None:
        row = self.db.one("SELECT * FROM alerts WHERE key=? AND resolved_at IS NULL", (key,))
        if firing and not row:
            self.db.x("INSERT INTO alerts(key,severity,title,detail,since) VALUES(?,?,?,?,?)", (key, severity, title, detail, time.time()))
            self.p.notifier.send(ev_fire, title, detail, link=alert_link(key), severity="critical" if severity == "critical" else "warning", about=f"alert:{key}")
        elif firing and row and (row["detail"] != detail):
            self.db.x("UPDATE alerts SET detail=? WHERE id=?", (detail, row["id"]))
        elif not firing and row:
            self.db.x("UPDATE alerts SET resolved_at=? WHERE id=?", (time.time(), row["id"]))
            self.p.notifier.settled(f"alert:{key}")
            self.p.notifier.send(ev_res, f"Resolvido: {row['title']}", "", link=alert_link(key))

    def drop_app_alerts(self, app_id, tests=True) -> None:
        """A aplicação foi apagada ou parada de propósito: os alertas dela saem da tela sem mandar um "resolvido", que daria a entender que ela voltou."""
        for r in self.db.q("SELECT id, key FROM alerts WHERE resolved_at IS NULL AND (key GLOB ? OR key GLOB ?)", (f"app.*:{app_id}", f"test.failed:{app_id}:*" if tests else "")):
            self.db.x("UPDATE alerts SET resolved_at=? WHERE id=?", (time.time(), r["id"]))
            self.p.notifier.settled(f"alert:{r['key']}")
        if tests:                   # apagada: o que estava com aviso foi junto
            inbox.settle_problems(self.db, app_id)

    @staticmethod
    def backup_late(d) -> bool:
        return d["backup_every_h"] > 0 and (time.time() - (d["last_backup_at"] or d["created_at"] or time.time())) > 2 * d["backup_every_h"] * 3600

    @staticmethod
    def _busy_text(samples) -> str:
        """Da leitura mais nova que tem os nomes: a última pode ter caído em um instante de folga."""
        return busy_text(next((json.loads(s["busy"]) for s in samples if s["busy"]), []))

    def evaluate_alerts(self) -> None:
        th = self.thresholds()
        last = self.db.q("SELECT * FROM host_samples ORDER BY ts DESC LIMIT 3")
        if len(last) == 3:                      # 3 amostras seguidas acima do limite (evita picos)
            def avg(f): return sum(r[f] for r in last) / 3
            mem_pct = 100 * avg("mem_used_mb") / max(avg("mem_total_mb"), 1)
            disk_pct = 100 * avg("disk_used_gb") / max(avg("disk_total_gb"), 0.01)
            self.set_alert("host.cpu", avg("cpu") >= th["alert_cpu"], "warning", "CPU do servidor do painel alta", f"média de {avg('cpu'):.0f}% (limite {th['alert_cpu']:.0f}%). {self._busy_text(last)}".strip())
            self.set_alert("host.mem", mem_pct >= th["alert_mem"], "warning", "Memória do servidor do painel alta", f"{mem_pct:.0f}% em uso (limite {th['alert_mem']:.0f}%)")
            self.set_alert("host.disk", disk_pct >= th["alert_disk"], "critical", "Disco do servidor do painel cheio", f"{disk_pct:.0f}% usado (limite {th['alert_disk']:.0f}%); builds e imagens Docker ocupam muito espaço")
        for d in self.db.q("SELECT * FROM databases"):
            s = self.db.one("SELECT up FROM ctr_samples WHERE kind='db' AND ref_id=? ORDER BY ts DESC LIMIT 1", (d["id"],))
            down = bool(s) and not s["up"]
            why = self.p.data.database_now(d)["trouble"] if down else None
            self.set_alert(f"db.down:{d['id']}", down, "critical", f"Banco {d['name']} não inicia" if why else f"Banco {d['name']} parado",
                           f"{why['cause']} {why['fix'][0]}" if why else f"o container {d['container']} não está em execução")
            self.set_alert(f"backup.old:{d['id']}", self.backup_late(d), "warning", f"Backup do banco {d['name']} atrasado", f"o último backup tem mais de {2 * d['backup_every_h']} h (esperado a cada {d['backup_every_h']} h)")
        for s in self.db.q("SELECT * FROM servers"):
            self.set_alert(f"server.offline:{s['id']}", s["status"] == "offline", "critical", f"Servidor {s['name']} inacessível", s["detail"] or "sem resposta do Docker por SSH")
        services = self.services_now()
        for s, last in services:
            self.set_alert(f"service.down:{s['id']}", len(last) == 2 and not any(r["up"] for r in last), "critical", f"{s['title'] or s['name']} está fora do ar", f"o container {s['container']} não está em execução; ligue de novo em Catálogo, Instalados")
        kept = {f"service.down:{s['id']}" for s, _ in services}
        for r in self.db.q("SELECT key FROM alerts WHERE resolved_at IS NULL AND key LIKE 'service.down:%'"):
            if r["key"] not in kept:            # parado de propósito ou removido
                self.set_alert(r["key"], False)
        enabled, running = self.sample_proxy()
        self.set_alert("proxy.down", enabled and not running, "critical", "Proxy HTTPS parado", "o container tb-proxy não está em execução; os domínios das aplicações estão fora do ar")

    def alerts(self, limit=50) -> dict[str, Any]:
        active = self.db.q("SELECT * FROM alerts WHERE resolved_at IS NULL ORDER BY since DESC")
        recent = self.db.q("SELECT * FROM alerts WHERE resolved_at IS NOT NULL ORDER BY resolved_at DESC LIMIT ?", (limit,))
        return {"active": active, "recent": recent, "thresholds": self.thresholds()}

    # ------------------------------------------------------------------ painel central
    def _series(self, table, columns, where, args, hours, points=CHART_POINTS) -> list[Any]:
        """No máximo `points` pontos, resumidos pelo próprio SQLite; com poucas amostras, todas elas."""
        many = self.db.one(f"SELECT COUNT(*) n FROM {ident(table)} WHERE {where}", args)["n"] > points
        width = hours * 3600 / points if many else 0.001
        return self.db.q(f"SELECT ROUND(MAX(ts),1) ts,{columns} FROM {ident(table)} WHERE {where} GROUP BY CAST(ts/? AS INT) ORDER BY 1", (*args, width))

    def _app_history(self, hours, now):
        """{app: (última amostra, % no ar em 24 h, pontos do gráfico)}. O SQLite resume; antes, milhares de linhas vinham para o Python a cada
        atualização da tela. As amostras só mudam a cada coleta, então o resultado vale até a próxima."""
        newest = (self.db.one("SELECT ts FROM host_samples ORDER BY ts DESC LIMIT 1") or {"ts": 0})["ts"]
        key, cached = (hours, newest, int(now // HISTORY_SECONDS)), self._history
        if cached and cached[0] == key:
            return cached[1]
        out, since = {}, now - hours * 3600
        last = {r.pop("app_id"): r for r in self.db.q("""SELECT app_id,ts,cpu,mem_mb,healthy,latency_ms,up,total FROM samples WHERE rowid IN
            (SELECT (SELECT rowid FROM samples WHERE app_id=a.id AND ts>? ORDER BY ts DESC LIMIT 1) FROM apps a)""", (since,))}
        up = {r["app_id"]: r["v"] for r in self.db.q("SELECT app_id, ROUND(100.0*AVG(healthy),2) v FROM samples WHERE ts>? GROUP BY app_id", (now - 86400,))}
        series = {}
        # com poucas amostras, todas elas; com muitas, SPARK_POINTS médias
        for r in self.db.q("""WITH n AS (SELECT app_id, COUNT(*) many FROM samples WHERE ts>? GROUP BY app_id)
            SELECT s.app_id, ROUND(MAX(s.ts),1) ts, ROUND(AVG(s.cpu),2) cpu FROM samples s JOIN n ON n.app_id=s.app_id WHERE s.ts>?
            GROUP BY s.app_id, CAST(s.ts/CASE WHEN n.many>? THEN ? ELSE 0.001 END AS INT) ORDER BY 2""", (since, since, SPARK_POINTS, hours * 3600 / SPARK_POINTS)):
            series.setdefault(r.pop("app_id"), []).append(r)
        for a in self.db.q("SELECT id FROM apps"):
            out[a["id"]] = (last.get(a["id"]), up.get(a["id"]), series.get(a["id"], []))
        self._history = (key, out)
        return out

    def monitoring_overview(self, hours=6) -> dict[str, Any]:
        now = time.time()
        since = now - hours * 3600
        host = [dict(r) for r in downsample(self.db.q("SELECT * FROM host_samples WHERE ts>? ORDER BY ts", (since,)))]
        out: dict[str, Any] = {"host": {"latest": host[-1] if host else None, "series": host}, "thresholds": self.thresholds()}
        servers = [{"name": "este computador", "host": "local", "status": "online", "id": None}] + [
            {"name": s["name"], "host": s["host"], "status": s["status"], "id": s["id"], "checked_at": s["checked_at"]} for s in self.db.q("SELECT * FROM servers ORDER BY name")]
        apps = []
        history = self._app_history(hours, now)
        for a in self.db.q("SELECT * FROM apps ORDER BY name"):
            last, uptime, series = history.get(a["id"], (None, None, []))
            state, why = self.app_situation(a, last)
            apps.append({"id": a["id"], "name": a["name"], "kind": a["kind"], "published": a["current_deployment_id"] is not None, "replicas": a["replicas"], "up": last["up"] if last else None,
                         "total": last["total"] if last else None, "cpu": last["cpu"] if last else None, "mem_mb": last["mem_mb"] if last else None,
                         "latency_ms": last["latency_ms"] if last else None, "uptime_24h": uptime,
                         "series": series, "domain": a["domain"], "state": state, "why": why})
        for sv in servers:
            reps = self.db.q("SELECT a.name FROM replicas r JOIN apps a ON a.id=r.app_id WHERE r.server_id IS ?", (sv["id"],))
            sv["replicas"] = len(reps) if sv["id"] else len(self.db.q("SELECT 1 FROM replicas WHERE server_id IS NULL"))
        services = self.p.catalog.services_on_air()
        dbs = []
        for d in self.db.q("SELECT * FROM databases ORDER BY name"):
            last = self.db.one("SELECT cpu,mem_mb,up FROM ctr_samples WHERE kind='db' AND ref_id=? AND ts>? ORDER BY ts DESC LIMIT 1", (d["id"], since))
            lb = self.db.one("SELECT created_at,size FROM backups WHERE kind='database' AND ref_id=? AND status='ok' ORDER BY id DESC LIMIT 1", (d["id"],))
            dbs.append({"id": d["id"], "name": d["name"], "engine": d["engine"], "up": last["up"] if last else None, "cpu": last["cpu"] if last else None, "mem_mb": last["mem_mb"] if last else None,
                        "last_backup": lb})
        out.update(servers=servers, apps=apps, services=services, databases=dbs, alerts=self.alerts(10), deploys=self.deploy_stats(14), proxy=self.p.machines.proxy_status(),
                   backups={"total_bytes": self.p.copies.backups_size(), "failed_24h": len(self.db.q("SELECT id FROM backups WHERE status='failed' AND created_at>?", (now - 86400,)))})
        return out

    def deploy_stats(self, days=14) -> dict[str, Any]:
        now = time.time()
        rows = self.db.q("SELECT d.id,d.app_id,d.status,d.trigger,d.started_at,d.finished_at FROM deployments d WHERE d.started_at>? AND d.status IN ('success','failed') ORDER BY d.id", (now - days * 86400,))
        per_day = {}
        for i in range(days - 1, -1, -1):
            per_day[time.strftime("%Y-%m-%d", time.localtime(now - i * 86400))] = {"ok": 0, "failed": 0}
        for r in rows:
            k = time.strftime("%Y-%m-%d", time.localtime(r["started_at"]))
            if k in per_day:
                per_day[k]["ok" if r["status"] == "success" else "failed"] += 1
        real = [r for r in rows if r["trigger"] not in ("rollback", "scale")]
        failed = [r for r in real if r["status"] == "failed"]
        mttr, next_ok = [], {}
        for r in reversed(rows):   # tempo entre a falha e o próximo sucesso da mesma aplicação
            nxt = next_ok.get(r["app_id"])
            if r["status"] == "success":
                next_ok[r["app_id"]] = r
            elif r["trigger"] not in ("rollback", "scale") and nxt and nxt["finished_at"] and r["finished_at"]:
                mttr.append(nxt["finished_at"] - r["finished_at"])
        dur = [r["finished_at"] - r["started_at"] for r in rows if r["finished_at"]]
        return {"per_day": [{"day": k, **v} for k, v in per_day.items()], "total": len(real), "frequency_per_day": round(len(real) / days, 2),
                "failure_rate": round(100 * len(failed) / len(real)) if real else None, "avg_pipeline_s": round(sum(dur) / len(dur)) if dur else None,
                "mttr_s": round(sum(mttr) / len(mttr)) if mttr else None, "rollbacks": len([r for r in rows if r["trigger"] == "rollback"])}

    # ------------------------------------------------------------------ Alertmanager → painel
    def alertmanager_webhook(self, payload) -> dict[str, Any]:
        """Recebe o webhook do Alertmanager e transforma cada alerta do Prometheus em alerta do painel (com resolução)."""
        alerts = payload.get("alerts") if isinstance(payload, dict) else None
        if not isinstance(alerts, list) or len(alerts) > 200:
            raise self.Error("payload do Alertmanager inválido")
        n = 0
        for al in alerts:
            if not isinstance(al, dict):
                continue
            lab, ann = al.get("labels") or {}, al.get("annotations") or {}
            name = str(lab.get("alertname", "")).strip()[:100]
            if not name:
                continue
            ident = "-".join(f"{k}={lab[k]}" for k in sorted(lab) if k not in ("alertname", "severity", "prometheus"))[:150]
            if lab.get("origem") == "painel" and al.get("status") == "firing":
                continue        # o painel já avisa disso sozinho; a regra existe para quem usa só o Prometheus
            sev = "critical" if lab.get("severity") == "critical" else "warning"
            title = str(ann.get("titulo") or f"[Prometheus] {name}")[:200]
            detail = ". ".join(x.strip().rstrip(".") for x in (str(ann.get("summary") or ann.get("description") or ident), str(ann.get("acao") or "")) if x.strip())[:400]
            self.set_alert(f"prom:{name}:{ident}", al.get("status") == "firing", sev, title, detail)
            n += 1
        return {"ok": True, "processed": n}

    # ------------------------------------------------------------------ Prometheus
    def prometheus_text(self, current_only=False):
        """Métricas do painel. Numa instalação antiga saem também com o nome anterior, a não ser que o Prometheus peça só as atuais (`current_only`)."""
        L = []

        def metric(name, typ, help_, rows) -> None:
            L.append(f"# HELP {name} {help_}")
            L.append(f"# TYPE {name} {typ}")
            for labels, val in rows:
                lab = ",".join(f'{k}="{_prom_escape(v)}"' for k, v in labels.items())
                L.append(f"{name}{{{lab}}} {val}" if lab else f"{name} {val}")
        deps = self.db.q("SELECT status, COUNT(*) n FROM deployments GROUP BY status")
        metric("opsteira_deployments_total", "counter", "Publicações por status", [({"status": r["status"]}, r["n"]) for r in deps])
        metric("opsteira_apps", "gauge", "Aplicações cadastradas", [({}, len(self.db.q("SELECT id FROM apps")))])
        metric("opsteira_pipelines_running", "gauge", "Pipelines em execução", [({}, len(self.p._running))])
        metric("opsteira_servers", "gauge", "Servidores cadastrados", [({}, len(self.db.q("SELECT id FROM servers")))])
        metric("opsteira_replicas", "gauge", "Réplicas desejadas (soma)", [({}, sum(a["replicas"] for a in self.db.q("SELECT replicas FROM apps")))])
        h = self.db.one("SELECT * FROM host_samples ORDER BY ts DESC LIMIT 1")
        if h:
            metric("opsteira_host_cpu_percent", "gauge", "CPU do servidor do painel", [({}, h["cpu"])])
            metric("opsteira_host_load1", "gauge", "Carga média 1 min", [({}, h["load1"])])
            metric("opsteira_host_memory_used_bytes", "gauge", "Memória usada", [({}, int(h["mem_used_mb"] * 1048576))])
            metric("opsteira_host_memory_total_bytes", "gauge", "Memória total", [({}, int(h["mem_total_mb"] * 1048576))])
            metric("opsteira_host_disk_used_bytes", "gauge", "Disco usado", [({}, int(h["disk_used_gb"] * 2**30))])
            metric("opsteira_host_disk_total_bytes", "gauge", "Disco total", [({}, int(h["disk_total_gb"] * 2**30))])
        rows = {"up": [], "total": [], "cpu": [], "mem": [], "lat": [], "ok": []}
        work = []
        for a in self.db.q("SELECT * FROM apps"):
            s = self.db.one("SELECT * FROM samples WHERE app_id=? ORDER BY ts DESC LIMIT 1", (a["id"],))
            lab = {"app": a["name"]}
            if s and a["current_deployment_id"] is not None and a["kind"] != "cron" and not a["stopped_at"]:
                work.append(({"app": a["name"], "type": "aplicacao"}, 1 if s["up"] else 0))
                rows["up"].append((lab, s["up"])); rows["total"].append((lab, s["total"])); rows["cpu"].append((lab, s["cpu"]))
                rows["mem"].append((lab, int(s["mem_mb"] * 1048576))); rows["lat"].append((lab, round(s["latency_ms"] / 1000, 4)))
            d = self.db.one("SELECT status FROM deployments WHERE app_id=? AND status IN ('success','failed') ORDER BY id DESC LIMIT 1", (a["id"],))
            if d:
                rows["ok"].append((lab, 1 if d["status"] == "success" else 0))
        metric("opsteira_app_replicas_up", "gauge", "Réplicas saudáveis", rows["up"])
        metric("opsteira_app_replicas_total", "gauge", "Réplicas configuradas", rows["total"])
        metric("opsteira_app_cpu_percent", "gauge", "CPU somada das réplicas", rows["cpu"])
        metric("opsteira_app_memory_bytes", "gauge", "Memória somada das réplicas", rows["mem"])
        metric("opsteira_app_latency_seconds", "gauge", "Maior latência do health check", rows["lat"])
        metric("opsteira_app_last_deploy_success", "gauge", "1 se o último pipeline terminou com sucesso", rows["ok"])
        work += [({"app": s["name"], "type": "catalogo"}, last[0]["up"]) for s, last in self.services_now() if last]
        metric("opsteira_workload_up", "gauge", "1 se a aplicação ou o serviço do catálogo está no ar", work)
        dbrows, bk, late = [], [], []
        for d in self.db.q("SELECT * FROM databases"):
            s = self.db.one("SELECT up FROM ctr_samples WHERE kind='db' AND ref_id=? ORDER BY ts DESC LIMIT 1", (d["id"],))
            if s:
                dbrows.append(({"database": d["name"], "engine": d["engine"]}, s["up"]))
            bk.append(({"database": d["name"]}, int(d["last_backup_at"] or 0)))
            late.append(({"database": d["name"]}, 1 if self.backup_late(d) else 0))
        metric("opsteira_database_up", "gauge", "Banco em execução", dbrows)
        metric("opsteira_database_last_backup_timestamp_seconds", "gauge", "Momento do último backup (0 = nunca)", bk)
        metric("opsteira_database_backup_late", "gauge", "1 se o último backup passou de duas vezes o intervalo configurado", late)
        metric("opsteira_backups_failed_24h", "gauge", "Backups com falha nas últimas 24 h", [({}, len(self.db.q("SELECT id FROM backups WHERE status='failed' AND created_at>?", (time.time() - 86400,))))])
        metric("opsteira_server_up", "gauge", "Servidor acessível por SSH/Docker", [({"server": s["name"]}, 1 if s["status"] == "online" else 0) for s in self.db.q("SELECT * FROM servers")])
        act = self.db.q("SELECT severity, COUNT(*) n FROM alerts WHERE resolved_at IS NULL GROUP BY severity")
        metric("opsteira_alerts_firing", "gauge", "Alertas ativos", [({"severity": r["severity"]}, r["n"]) for r in act] or [({"severity": "none"}, 0)])
        st = self.deploy_stats(30)
        metric("opsteira_deploys_per_day", "gauge", "Frequência de publicações (30 dias)", [({}, st["frequency_per_day"])])
        fc, ports, last = self.checks_prometheus()
        metric("opsteira_findings", "gauge", "Achados abertos das verificações por severidade e categoria", [({"severity": s, "category": c}, n) for (s, c), n in sorted(fc.items())])
        metric("opsteira_port_up", "gauge", "Porta publicada da réplica aceita conexões", [({"app": a, "replica": str(i), "port": str(p)}, 1 if up else 0) for (a, i, p), up in sorted(ports.items())])
        metric("opsteira_checks_last_run_timestamp_seconds", "gauge", "Momento da última rodada de verificações", [({}, int(last))])
        gh = self.p.git.github_prometheus()
        metric("opsteira_github_ci_success_ratio", "gauge", "Proporção de workflows com sucesso (últimos 20)", gh["ratio"])
        metric("opsteira_github_last_ci_success", "gauge", "1 se o último workflow da branch passou", gh["ok"])
        metric("opsteira_github_open_pulls", "gauge", "Pull requests abertos", gh["pulls"])
        an = self.p.ansible.ansible_prometheus()
        metric("opsteira_ansible_last_run_timestamp_seconds", "gauge", "Início da última execução real do Ansible (0 = nunca)", [({}, an["last_ts"])])
        if an["last_ok"] is not None:
            metric("opsteira_ansible_last_run_success", "gauge", "1 se a última execução do Ansible não teve falhas", [({}, an["last_ok"])])
        metric("opsteira_ansible_changed_tasks", "gauge", "Tarefas alteradas na última execução", [({}, an["changed"])])
        metric("opsteira_ansible_drift_tasks", "gauge", "Mudanças pendentes indicadas pelo último --check", [({}, an["drift"])])
        metric("opsteira_ansible_runs_total", "counter", "Execuções do Ansible registradas", [({}, an["runs"])])
        text = "\n".join(L) + "\n"
        return text if current_only or not legacy.is_old(self.db) else legacy.with_old_metrics(text, legacy.born_as(self.db))

    def metrics_token(self):
        import secrets as _s
        t = self.db.setting("metrics_token")
        if not t:
            t = _s.token_urlsafe(32)
            self.db.set_setting("metrics_token", t)
        return t
