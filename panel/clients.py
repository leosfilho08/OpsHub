"""Organizações (tabela `clients`): agrupam aplicações e pessoas (orgs.py), podem ter rede própria (orgnet.py), ganham página de status pública (sem login) e relatório de uso para cobrança."""
import csv
import io
import re
import secrets
import time
from datetime import datetime, timezone
from typing import Any

from .area import Area
from .db import ident

SLUGRX = re.compile(r"^[a-z0-9][a-z0-9-]{1,38}[a-z0-9]$")
PRICE_KEYS = ("price_cpu_h", "price_gb_h", "price_backup_gb")
DAY = 86400


def _sample_hours(cfg) -> float:
    return max(1, int(getattr(cfg, "sample_seconds", 15) or 15)) / 3600.0


class ClientsMixin(Area):
    # ------------------------------------------------------------------ acumulador por hora (histórico longo, barato)
    def _usage_add(self, a, now, cpu, mem, up, total, lat) -> None:
        hour = int(now // 3600)
        self.db.x("INSERT OR IGNORE INTO usage_hourly(hour,app_id) VALUES(?,?)", (hour, a["id"]))
        self.db.x("UPDATE usage_hourly SET n=n+1, up_n=up_n+?, cpu_sum=cpu_sum+?, mem_sum=mem_sum+?, lat_sum=lat_sum+?, lat_n=lat_n+? WHERE hour=? AND app_id=?",
                  (1 if (total and up >= total) else 0, cpu or 0, mem or 0, lat or 0, 1 if lat else 0, hour, a["id"]))

    # ------------------------------------------------------------------ CRUD
    def _client_view(self, c, full=True) -> dict[str, Any]:
        apps = self.db.q("SELECT id,name FROM apps WHERE client_id=? AND preview_of IS NULL ORDER BY name", (c["id"],))
        v = {"id": c["id"], "name": c["name"], "slug": c["slug"], "title": c["title"], "contact": c["contact"], "status_public": bool(c["status_public"]),
             "price_cpu_h": c["price_cpu_h"], "price_gb_h": c["price_gb_h"], "price_backup_gb": c["price_backup_gb"], "apps": apps,
             "members": self.org_members(c["id"], full)}      # e-mail e último acesso só para quem administra
        v["separated"], v["max_apps"] = bool(c["net_isolated"]), c["max_apps"]
        v["status_path"] = f"/status/{c['slug']}-{c['status_token']}"
        base = self.db.setting("public_url")
        v["status_url"] = (base + v["status_path"]) if base else ""
        return v

    def clients(self, actor) -> list[dict[str, Any]]:
        self.require(actor, "dev")
        full = actor["role"] == "admin"
        return [self._client_view(c, full) for c in self.db.q("SELECT * FROM clients ORDER BY name")]

    def _client_fields(self, d, cur=None) -> dict[Any, Any]:
        out: dict[str, Any] = {}
        if "name" in d or not cur:
            n = str(d.get("name", "")).strip()
            if not 2 <= len(n) <= 60:
                raise self.Error("nome da organização: 2 a 60 caracteres", 400, {"field": "name"})
            out["name"] = n
        if "slug" in d or not cur:
            import unicodedata
            plain = unicodedata.normalize("NFKD", out.get("name", "")).encode("ascii", "ignore").decode().lower()
            sl = str(d.get("slug") or re.sub(r"[^a-z0-9]+", "-", plain).strip("-")).lower()
            if not SLUGRX.match(sl):
                raise self.Error("identificador: 3 a 40 caracteres (minúsculas, números e hífen)", 400, {"field": "slug" if d.get("slug") else "name"})
            out["slug"] = sl
        for k in ("title", "contact"):
            if k in d:
                v = str(d[k] or "").strip()
                if len(v) > 120:
                    raise self.Error(f"{k} longo demais")
                out[k] = v
        for k in PRICE_KEYS:
            if k in d:
                try:
                    f = float(d[k] or 0)
                except (TypeError, ValueError):
                    raise self.Error("preço inválido") from None
                if f < 0 or f > 1_000_000:
                    raise self.Error("preço fora do limite")
                out[k] = f
        if "max_apps" in d:
            try:
                out["max_apps"] = int(d["max_apps"] or 0)
            except (TypeError, ValueError):
                raise self.Error("limite de aplicações inválido", 400, {"field": "max_apps"}) from None
            if not 0 <= out["max_apps"] <= 100:
                raise self.Error("limite de aplicações: de 0 a 100", 400, {"field": "max_apps"})
        if "status_public" in d:
            out["status_public"] = 1 if d["status_public"] else 0
        return out

    def client_create(self, actor, d) -> dict[str, Any]:
        self.require(actor, "admin")
        f = self._client_fields(d)
        if self.db.one("SELECT id FROM clients WHERE slug=? OR name=?", (f["slug"], f["name"])):
            raise self.Error("já existe uma organização com esse nome ou identificador", 409, {"field": "name"})
        cid = self.db.x("INSERT INTO clients(name,slug,status_token,status_public,title,contact,price_cpu_h,price_gb_h,price_backup_gb,created_at,max_apps,net_isolated) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                        (f["name"], f["slug"], secrets.token_urlsafe(12), f.get("status_public", 1), f.get("title", ""), f.get("contact", ""), f.get("price_cpu_h", 0), f.get("price_gb_h", 0), f.get("price_backup_gb", 0), time.time(), f.get("max_apps", 0), 1 if d.get("separated", True) else 0))
        self.db.audit(actor["username"], "organizacao.criada", f["name"])
        return self._client_view(self.db.one("SELECT * FROM clients WHERE id=?", (cid,)))

    def _client(self, cid):
        c = self.db.one("SELECT * FROM clients WHERE id=?", (cid,))
        if not c:
            raise self.Error("organização não encontrada", 404)
        return c

    def client_update(self, actor, cid, d) -> dict[str, Any]:
        self.require(actor, "admin")
        c = self._client(cid)
        f = self._client_fields(d, c)
        if "slug" in f and f["slug"] != c["slug"] and self.db.one("SELECT id FROM clients WHERE slug=? AND id<>?", (f["slug"], cid)):
            raise self.Error("identificador já usado", 409)
        if f:
            self.db.x(f"UPDATE clients SET {', '.join(ident(k) + '=?' for k in f)} WHERE id=?", (*f.values(), cid))
        if "apps" in d:
            keep = {int(i) for i in d["apps"]}
            gone = {a["id"] for a in self.db.q("SELECT id FROM apps WHERE client_id=? AND preview_of IS NULL", (cid,))} - keep
            self.p.network.assign_apps({**{i: None for i in gone}, **{i: cid for i in keep}}, bool(d.get("force")))
        self.db.audit(actor["username"], "organizacao.alterada", c["name"], ", ".join(sorted(f)))
        return self._client_view(self._client(cid))

    def client_rotate_token(self, actor, cid) -> dict[str, Any]:
        self.require(actor, "admin")
        c = self._client(cid)
        self.db.x("UPDATE clients SET status_token=? WHERE id=?", (secrets.token_urlsafe(12), cid))
        self.db.audit(actor["username"], "organizacao.link_renovado", c["name"], "o link antigo deixou de funcionar")
        return self._client_view(self._client(cid))

    def client_delete(self, actor, cid) -> dict[str, Any]:
        self.require(actor, "admin")
        c = self._client(cid)
        if self.client_people(cid):       # sem o cliente, essas contas ficariam sem dono
            raise self.Error("há usuários ou convites ligados a esta organização: remova a ligação antes, em Usuários e em Acesso e login", 409)
        if c["net_isolated"]:
            self.p.network.org_separate(actor, cid, on=False)       # as aplicações continuam no ar, de volta à rede comum
        self.db.x("UPDATE apps SET client_id=NULL WHERE client_id=?", (cid,))
        self.db.x("DELETE FROM status_notices WHERE client_id=?", (cid,))
        self.db.x("DELETE FROM clients WHERE id=?", (cid,))
        self.db.audit(actor["username"], "organizacao.removida", c["name"])
        return {"ok": True}

    # ------------------------------------------------------------------ status público
    def _app_state(self, a) -> str:
        if a["stopped_at"]:
            return "none"
        if a["kind"] == "cron":
            last = self.db.one("SELECT status FROM cron_runs WHERE app_id=? ORDER BY id DESC LIMIT 1", (a["id"],))
            return "none" if not last else ("up" if last["status"] == "success" else "degraded")
        if not a["current_deployment_id"]:
            return "none"
        s = self.db.one("SELECT ts,up,total FROM samples WHERE app_id=? ORDER BY ts DESC LIMIT 1", (a["id"],))
        if not s or time.time() - s["ts"] > 600:
            return "none"
        if s["total"] and s["up"] >= s["total"]:
            return "up"
        return "degraded" if s["up"] > 0 else "down"

    def _daily_uptime(self, app_id, days=30, now=None) -> list[Any]:
        now = now or time.time()
        first = int((now // DAY - (days - 1)) * 24)
        rows = {r["hour"] // 24: r for r in self.db.q("SELECT hour/24 AS d, SUM(n) AS n, SUM(up_n) AS up_n, hour FROM usage_hourly WHERE app_id=? AND hour>=? GROUP BY hour/24", (app_id, first))}
        out = []
        for i in range(days):
            day = int(now // DAY) - (days - 1) + i
            r = rows.get(day)
            out.append({"day": datetime.fromtimestamp(day * DAY, timezone.utc).strftime("%Y-%m-%d"), "pct": round(100.0 * r["up_n"] / r["n"], 2) if r and r["n"] else None})
        return out

    def _incidents(self, app_ids, days=30, now=None) -> list[Any]:
        now = now or time.time()
        out = []
        for aid in app_ids:
            for r in self.db.q("SELECT since,resolved_at FROM alerts WHERE key=? AND since>? ORDER BY since DESC", (f"app.down:{aid}", now - days * DAY)):
                out.append({"app_id": aid, "start": r["since"], "end": r["resolved_at"], "minutes": round(((r["resolved_at"] or now) - r["since"]) / 60, 1)})
        return sorted(out, key=lambda x: -x["start"])[:20]

    # ------------------------------------------------------------------ relatório de uso
    def usage_report(self, actor, cid, start=None, end=None) -> dict[str, Any]:
        self.require(actor, "dev")
        c = self._client(cid)
        now = time.time()
        end = float(end or now)
        start = float(start or (end - 30 * DAY))
        if start >= end or end - start > 400 * DAY:
            raise self.Error("período inválido (máximo 400 dias)")
        h0, h1 = int(start // 3600), int(end // 3600)
        sh = _sample_hours(self.cfg)
        apps = self.db.q("SELECT * FROM apps WHERE client_id=? AND preview_of IS NULL ORDER BY name", (cid,))
        rows, tot = [], {"cpu_h": 0.0, "gb_h": 0.0, "backup_gb": 0.0, "deploys": 0, "runs": 0}
        for a in apps:
            u = self.db.one("SELECT SUM(n) n, SUM(up_n) up_n, SUM(cpu_sum) cpu, SUM(mem_sum) mem, SUM(lat_sum) lat, SUM(lat_n) lat_n FROM usage_hourly WHERE app_id=? AND hour>=? AND hour<=?", (a["id"], h0, h1)) or {}
            n = u.get("n") or 0
            hours = n * sh
            cpu_h = (u.get("cpu") or 0) / 100.0 * sh
            gb_h = (u.get("mem") or 0) / 1024.0 * sh
            dep = self.db.one("SELECT COUNT(*) n FROM deployments WHERE app_id=? AND status='success' AND finished_at>=? AND finished_at<=?", (a["id"], start, end))["n"]
            runs = self.db.one("SELECT COUNT(*) n, COALESCE(SUM(finished_at-started_at),0) s FROM cron_runs WHERE app_id=? AND started_at>=? AND started_at<=?", (a["id"], start, end))
            rows.append({"app": a["name"], "kind": a["kind"], "hours_observed": round(hours, 2), "uptime_pct": round(100.0 * (u.get("up_n") or 0) / n, 2) if n else None,
                         "avg_cpu_pct": round((u.get("cpu") or 0) / n, 2) if n else 0, "avg_mem_mb": round((u.get("mem") or 0) / n, 1) if n else 0,
                         "avg_latency_ms": round((u.get("lat") or 0) / u["lat_n"], 1) if u.get("lat_n") else None,
                         "cpu_hours": round(cpu_h, 3), "gb_hours": round(gb_h, 3), "deploys": dep, "job_runs": runs["n"], "job_seconds": round(runs["s"] or 0)})
            tot["cpu_h"] += cpu_h
            tot["gb_h"] += gb_h
            tot["deploys"] += dep
            tot["runs"] += runs["n"]
        ids = [a["id"] for a in apps]
        dbs = self.db.q(f"SELECT DISTINCT database_id FROM app_databases WHERE app_id IN ({','.join('?' * len(ids))})", tuple(ids)) if ids else []
        for d in dbs:
            sz = self.db.one("SELECT COALESCE(SUM(size),0) s FROM backups WHERE kind='database' AND ref_id=? AND status='success' AND created_at<=?", (d["database_id"], end))["s"]
            tot["backup_gb"] += sz / 1024 ** 3
        cost = {"cpu": tot["cpu_h"] * c["price_cpu_h"], "memory": tot["gb_h"] * c["price_gb_h"], "backup": tot["backup_gb"] * c["price_backup_gb"]}
        cost["total"] = sum(cost.values())
        return {"client": {"id": c["id"], "name": c["name"]}, "start": start, "end": end, "apps": rows,
                "totals": {k: round(v, 3) for k, v in tot.items()}, "prices": {k: c[k] for k in PRICE_KEYS},
                "cost": {k: round(v, 2) for k, v in cost.items()},
                "note": "CPU-hora = (uso médio de CPU ÷ 100) × horas observadas; GB-hora = memória média em GB × horas observadas; backup = GB armazenados no fim do período. Horas sem amostra (painel desligado) não são cobradas."}

    def usage_csv(self, actor, cid, start=None, end=None):
        r = self.usage_report(actor, cid, start, end)
        buf = io.StringIO()
        w = csv.writer(buf)
        w.writerow(["cliente", r["client"]["name"]])
        w.writerow(["periodo_inicio", datetime.fromtimestamp(r["start"]).strftime("%Y-%m-%d %H:%M"), "periodo_fim", datetime.fromtimestamp(r["end"]).strftime("%Y-%m-%d %H:%M")])
        w.writerow([])
        w.writerow(["aplicacao", "tipo", "horas_observadas", "disponibilidade_pct", "cpu_media_pct", "memoria_media_mb", "latencia_media_ms", "cpu_horas", "gb_horas", "deploys", "execucoes_jobs", "segundos_jobs"])
        for a in r["apps"]:
            w.writerow([csv_safe(a["app"]), a["kind"], a["hours_observed"], a["uptime_pct"], a["avg_cpu_pct"], a["avg_mem_mb"], a["avg_latency_ms"], a["cpu_hours"], a["gb_hours"], a["deploys"], a["job_runs"], a["job_seconds"]])
        w.writerow([])
        w.writerow(["total_cpu_horas", r["totals"]["cpu_h"], "preco", r["prices"]["price_cpu_h"], "custo", r["cost"]["cpu"]])
        w.writerow(["total_gb_horas", r["totals"]["gb_h"], "preco", r["prices"]["price_gb_h"], "custo", r["cost"]["memory"]])
        w.writerow(["backup_gb", r["totals"]["backup_gb"], "preco", r["prices"]["price_backup_gb"], "custo", r["cost"]["backup"]])
        w.writerow(["custo_total", r["cost"]["total"]])
        return buf.getvalue()


def csv_safe(v) -> str:
    """Evita injeção de fórmula ao abrir o CSV no Excel/Sheets."""
    s = str(v)
    return "'" + s if s.startswith(tuple("=+-@\t\r")) else s
