"""Avisos de uso por aplicação: memória e processador perto do limite, e resposta lenta.

Usa as amostras que o painel já coleta. Um pico não avisa: precisa durar os últimos cinco minutos inteiros. Depois de aberto, o aviso só
fecha quando a média desses minutos volta para baixo do limite, para não ficar abrindo e fechando."""
import json
from typing import Any

from .area import Area
from .usage import mem_mb

WINDOW = 300
ENOUGH = 4                        # amostras: no modo econômico, o painel coleta a cada 45 segundos
# ajuste: (nome na aplicação, valor inicial, menor, maior). Zero desliga
LIMITS = {"alert_app_mem": ("mem", 90, 10, 100), "alert_app_cpu": ("cpu", 90, 10, 100), "alert_app_ms": ("ms", 1000, 50, 1900)}
KEY = "app.usage."


def _over(row, now, limit, active) -> bool:
    """`row` traz n, since, lo (menor) e avg (média) da janela."""
    if not row or not row["n"] or not limit:
        return False
    if active:
        return row["avg"] >= limit
    return row["n"] >= ENOUGH and now - row["since"] >= WINDOW * 0.8 and row["lo"] >= limit


class UsageAlertsMixin(Area):
    def _alert_limits(self, a) -> dict[Any, Any]:
        """Os limites desta aplicação: os dela e, no que ela não trocou, os gerais."""
        own, general = json.loads(a["alert_limits"] or "{}"), self.thresholds()
        return {name: own.get(name, general[key]) for key, (name, *_) in LIMITS.items()}

    def alert_limits_view(self, a) -> dict[str, Any]:
        general = self.thresholds()
        return {"own": json.loads(a["alert_limits"] or "{}"), "general": {name: general[key] for key, (name, *_) in LIMITS.items()}}

    def set_app_alert_limits(self, actor, app_id, d) -> None:
        """Campo vazio volta a seguir o limite geral."""
        self.require(actor, "dev")
        a = self.p.apps.get_app(app_id)
        own = {name: self._limit_value(d[name], name, lo, hi) for name, _, lo, hi in LIMITS.values() if d.get(name) not in (None, "")}
        self.db.x("UPDATE apps SET alert_limits=? WHERE id=?", (json.dumps(own) if own else "", app_id))
        self.db.audit(actor["username"], "alertas.limites", a["name"], ",".join(f"{k}={v:g}" for k, v in own.items()) or "segue o geral")

    def _limit_value(self, raw, name, lo, hi) -> float:
        try:
            v = float(raw)
        except (TypeError, ValueError):
            raise self.Error(f"{name}: número inválido") from None
        if v != 0 and not lo <= v <= hi:
            raise self.Error(f"{name}: use um valor entre {lo} e {hi}, ou 0 para desligar")
        return v

    # ------------------------------------------------------------------ avaliar
    def usage_alerts(self, a, act, now) -> None:
        """`act` são os lugares onde a aplicação roda, como na coleta."""
        limits, since = self._alert_limits(a), now - WINDOW
        active = {r["key"] for r in self.db.q("SELECT key FROM alerts WHERE resolved_at IS NULL AND key GLOB ?", (f"{KEY}*:{a['id']}",))}
        copies = a["replicas"] if act and act[0].get("k8s") else 1        # no cluster, a leitura soma todas as cópias
        memory, cores = (mem_mb(a["memory"]) or 0) * copies, self._cores(a["cpus"]) * copies
        self._usage_alert(a, "mem", self._worst(a, act, "mem_mb", since, memory), limits["mem"], active, now, f"{a['name']}: memória perto do limite",
                          lambda r: f"{r['name']} usa {r['avg'] * memory / 100:.0f} MB de {memory:.0f} MB ({r['avg']:.0f}%) há 5 minutos. Se chegar ao limite, o container é encerrado. Suba a memória em Configurar, Pipeline.")
        self._usage_alert(a, "cpu", self._worst(a, act, "cpu", since, cores * 100), limits["cpu"], active, now, f"{a['name']}: processador no limite",
                          lambda r: f"{r['name']} usa {r['avg']:.0f}% do processador permitido há 5 minutos, e a aplicação pode ficar lenta. Aumente o limite ou o número de cópias.")
        slow = self.db.one("SELECT COUNT(*) n, MIN(ts) since, MIN(latency_ms) lo, AVG(latency_ms) avg FROM samples WHERE app_id=? AND ts>? AND healthy=1", (a["id"], since)) if a["kind"] != "worker" else None
        self._usage_alert(a, "ms", slow, limits["ms"], active, now, f"{a['name']}: resposta lenta",
                          lambda r: f"o health check leva {r['avg']:.0f} ms em média há 5 minutos (limite de {limits['ms']:.0f} ms)")

    def _usage_alert(self, a, name, row, limit, active, now, title, detail) -> None:
        key = f"{KEY}{name}:{a['id']}"
        firing = _over(row, now, limit, key in active)
        if firing or key in active:
            self.set_alert(key, firing, "warning", title, detail(row) if firing else "")

    @staticmethod
    def _cores(text) -> float:
        try:
            return float(text or 0)
        except ValueError:
            return 0

    def _worst(self, a, act, column, since, limit):
        """O container mais perto do limite, em porcentagem dele. Um só no limite já é problema, mesmo com os outros folgados."""
        if not limit:
            return None
        names = [pl["name"] for pl in act]
        rows = [{"name": r["name"], "n": r["n"], "since": r["since"], "lo": 100 * r["lo"] / limit, "avg": 100 * r["mean"] / limit}
                for r in self.db.q(f"SELECT name, COUNT(*) n, MIN(ts) since, MIN({column}) lo, AVG({column}) mean FROM ctr_samples WHERE kind='app' AND ref_id=? AND ts>? AND up=1 GROUP BY name", (a["id"], since))  # nosec B608 - coluna fixa
                if r["name"] in names]
        return max(rows, key=lambda r: r["lo"], default=None)
