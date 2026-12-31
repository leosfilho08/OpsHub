"""Consumo por aplicação (CPU/memória medidos × limites configurados), recomendações e cache de build em registry próprio.

Só leitura das amostras que o painel já coleta; nada novo é medido. As recomendações são sugestões: quem muda o limite é uma pessoa (dev/admin)."""
import re
import time
from typing import Any

from .area import Area
from .words import count


MEM_RX = re.compile(r"^(\d+(?:\.\d+)?)\s*([kmg]?)b?$", re.I)
CACHE_RX = re.compile(r"^[a-z0-9]([a-z0-9.-]{0,60}[a-z0-9])?(:\d{2,5})?(/[a-z0-9][a-z0-9._-]{0,40}){0,3}$")


def mem_mb(text):
    m = MEM_RX.match((text or "").strip())
    if not m:
        return None
    n, u = float(m.group(1)), m.group(2).lower()
    return n * {"": 1 / (1024 * 1024), "k": 1 / 1024, "m": 1, "g": 1024}[u]


class UsageMixin(Area):
    def app_usage(self, app_id, days=7) -> dict[str, Any]:
        a = self.db.one("SELECT * FROM apps WHERE id=?", (app_id,))
        if not a:
            raise self.Error("aplicação não encontrada", 404)
        days = max(1, min(int(days or 7), 90))
        now = time.time()
        since_h = int((now - days * 86400) // 3600)
        h = self.db.one("SELECT COUNT(*) hours, COALESCE(SUM(n),0) n, COALESCE(SUM(cpu_sum),0) cs, COALESCE(SUM(mem_sum),0) ms FROM usage_hourly WHERE app_id=? AND hour>=?",
                        (app_id, since_h))
        peak = self.db.one("SELECT MAX(cpu) cpu, MAX(mem_mb) mem FROM samples WHERE app_id=? AND ts>=?", (app_id, now - 86400))
        n = h["n"] or 0
        if peak and peak["mem"] is not None and h["n"] and h["ms"] / h["n"] > peak["mem"]:
            peak = {"cpu": max(peak["cpu"] or 0, h["cs"] / h["n"]), "mem": h["ms"] / h["n"]}     # pico nunca abaixo da média (amostras recentes podem ter sido podadas)
        avg_cpu = (h["cs"] / n) if n else None          # % de 1 núcleo
        avg_mem = (h["ms"] / n) if n else None
        limit_mem, limit_cpu = mem_mb(a["memory"]), None
        try:
            limit_cpu = float(a["cpus"]) if a["cpus"] else None
        except ValueError:
            limit_cpu = None
        replicas = max(1, int(a["replicas"] or 1))
        out = {"app_id": app_id, "days": days, "hours_measured": h["hours"], "has_data": bool(n),
               "limits": {"memory": a["memory"], "memory_mb": limit_mem, "cpus": a["cpus"], "replicas": replicas},
               "cpu": {"avg_pct": round(avg_cpu, 1) if avg_cpu is not None else None, "peak_pct": round(peak["cpu"], 1) if peak and peak["cpu"] is not None else None},
               "memory": {"avg_mb": round(avg_mem, 1) if avg_mem is not None else None, "peak_mb": round(peak["mem"], 1) if peak and peak["mem"] is not None else None},
               "totals": {"cpu_hours": round((avg_cpu or 0) / 100 * h["hours"], 3),
                          "gb_hours": round((avg_mem or 0) / 1024 * h["hours"], 3)}, "alerts": self.alert_limits_view(a), "tips": []}
        # limites são por container; as amostras somam as réplicas
        per_mem_peak = (out["memory"]["peak_mb"] or 0) / replicas
        per_mem_avg = (avg_mem or 0) / replicas
        per_cpu_avg = (avg_cpu or 0) / replicas
        tips = out["tips"]
        if not n:
            tips.append({"level": "info", "text": "Ainda não há medições suficientes: o painel coleta a cada alguns segundos enquanto a aplicação roda."})
        else:
            if limit_mem:
                if per_mem_peak >= 0.9 * limit_mem:
                    tips.append({"level": "warn", "text": f"O pico de memória ({per_mem_peak:.0f} MB por container) chegou perto do limite de {a['memory']}. Suba o limite para evitar que o container seja morto por falta de memória."})
                elif per_mem_peak and per_mem_peak < 0.25 * limit_mem and days >= 3:
                    tips.append({"level": "info", "text": f"A memória usa só {per_mem_peak:.0f} MB no pico, bem abaixo de {a['memory']}. Dá para reduzir o limite e sobrar mais para outras aplicações."})
            if limit_cpu:
                if per_cpu_avg >= 0.8 * limit_cpu * 100:
                    tips.append({"level": "warn", "text": f"A CPU média ({per_cpu_avg:.0f}% de um núcleo) está perto do limite de {count(a['cpus'], 'núcleo', 'núcleos')}. Aumente o limite ou o número de réplicas."})
                elif per_cpu_avg < 5 and days >= 3 and replicas > 1:
                    tips.append({"level": "info", "text": f"A CPU média é baixa ({per_cpu_avg:.1f}%) com {replicas} réplicas; talvez uma réplica já baste (economiza memória)."})
            if not tips:
                tips.append({"level": "ok", "text": "Consumo dentro dos limites configurados."})
        c = self.db.one("SELECT price_cpu_h, price_gb_h FROM clients WHERE id=?", (a["client_id"],)) if a["client_id"] else None
        if c:
            out["cost"] = {"cpu": round(out["totals"]["cpu_hours"] * c["price_cpu_h"], 2), "memory": round(out["totals"]["gb_hours"] * c["price_gb_h"], 2)}
        return out

    def usage_overview(self, days=7) -> dict[str, Any]:
        rows = []
        for a in self.db.q("SELECT id,name FROM apps WHERE preview_of IS NULL ORDER BY name"):
            u = self.app_usage(a["id"], days)
            rows.append({"id": a["id"], "name": a["name"], "cpu_avg_pct": u["cpu"]["avg_pct"], "mem_avg_mb": u["memory"]["avg_mb"], "mem_peak_mb": u["memory"]["peak_mb"],
                         "limits": u["limits"], "warn": any(t["level"] == "warn" for t in u["tips"])})
        return {"days": days, "apps": rows}

    # ------------------------------------------------------------------ cache de build em registry
    def build_cache_get(self) -> dict[str, Any]:
        return {"ref": self.db.setting("build_cache_ref") or ""}

    def build_cache_set(self, actor, d) -> dict[str, Any]:
        self.require(actor, "admin")
        ref = str(d.get("ref", "")).strip().lower().rstrip("/")
        if ref and (not CACHE_RX.match(ref) or ".." in ref):
            raise self.Error("endereço inválido; use algo como 127.0.0.1:5000/cache (host[:porta]/caminho, sem https://)")
        self.db.set_setting("build_cache_ref", ref)
        self.db.audit(actor["username"], "build.cache_configurado", ref or "(desligado)", "")
        return {"ok": True, **self.build_cache_get()}

    def build_cache_ref_for(self, app) -> str:
        base = self.db.setting("build_cache_ref") or ""
        if not base or not CACHE_RX.match(base):
            return ""
        slug = re.sub(r"[^a-z0-9._-]", "-", str(app["slug"]).lower())[:40] or "app"
        return f"{base}/{slug}:buildcache"
