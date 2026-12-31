"""Publicação canário e blue-green: a versão nova recebe tráfego aos poucos (ou de uma vez, com a antiga de reserva),
é medida (erros e latência) e só então substitui a antiga. Se piorar, a produção continua na versão anterior."""
import json
import time
from typing import Any

from .area import Area
from . import halt

DEFAULT = {"steps": [10, 50], "step_seconds": 30, "probes": 20, "max_error_pct": 5.0, "max_latency_ms": 2000, "hold_seconds": 30}
LIMITS = {"step_seconds": (0, 3600), "probes": (3, 500), "max_error_pct": (0, 100), "max_latency_ms": (10, 60000), "hold_seconds": (0, 3600)}


def normalize(d) -> dict[str, Any]:
    """Valida o JSON de configuração do rollout e devolve com os padrões preenchidos."""
    d = d or {}
    if not isinstance(d, dict):
        raise ValueError("rollout deve ser um objeto")
    out = dict(DEFAULT)
    if d.get("probe_path"):
        pp = str(d["probe_path"])
        if not pp.startswith("/") or len(pp) > 200 or any(c in pp for c in " \n\r\"'"):
            raise ValueError("probe_path deve começar com / (ex.: /api/status)")
        out["probe_path"] = pp
    if "steps" in d:
        st = d["steps"]
        if not isinstance(st, list) or not 1 <= len(st) <= 6:
            raise ValueError("passos: de 1 a 6 percentuais, ex.: [10, 50]")
        try:
            st = [int(x) for x in st]
        except (TypeError, ValueError):
            raise ValueError("passos devem ser números") from None
        if any(not 1 <= x <= 99 for x in st) or st != sorted(set(st)):
            raise ValueError("passos: percentuais de 1 a 99, crescentes e sem repetir")
        out["steps"] = st
    for k, (lo, hi) in LIMITS.items():
        if k in d:
            try:
                v = float(d[k])
            except (TypeError, ValueError):
                raise ValueError(f"{k} deve ser número") from None
            if not lo <= v <= hi:
                raise ValueError(f"{k}: de {lo} a {hi}")
            out[k] = v if k == "max_error_pct" else int(v)
    return out


def pctl(values, p):
    if not values:
        return 0.0
    v = sorted(values)
    return v[min(len(v) - 1, int(round(p / 100 * (len(v) - 1))))]


class TrafficMixin(Area):
    def set_traffic(self, app_id, extras, extra_pct=None, only_extras=False) -> None:
        """extras: ['host:porta', ...] recebem extra_pct% do tráfego (ou 100% se only_extras)."""
        if extras is None:
            self.p.traffic.pop(app_id, None)
        else:
            self.p.traffic[app_id] = {"extras": list(extras), "pct": extra_pct, "only": only_extras}
        self.p.machines.sync_proxy()

    def traffic_entry(self, app_id, stable):
        """(upstreams, weights|None) considerando canário/blue-green em andamento."""
        t = self.p.traffic.get(app_id)
        if not t:
            return stable, None
        if t["only"]:
            return t["extras"], None
        n, m = max(1, len(stable)), max(1, len(t["extras"]))
        p = max(1, min(99, int(t["pct"] or 1)))
        return stable + t["extras"], [(100 - p) * m] * len(stable) + [p * n] * len(t["extras"])

    def rollout_view(self, dep_id) -> list[Any]:
        return self.db.q("SELECT step,weight,probes,errors,avg_ms,p95_ms,baseline_ms,ok,ts FROM rollout_steps WHERE deployment_id=? ORDER BY id", (dep_id,))


def probe(http_get, port, path, host, n, interval) -> tuple[int, list[Any]]:
    errs, lat = 0, []
    for i in range(n):
        st, _, ms = http_get(port, path, timeout=3, host=host)
        lat.append(ms)
        if not 200 <= st < 400:
            errs += 1
        if interval and i < n - 1:
            halt.sleep(interval)
    return errs, lat


def run_stage(run, image, http_get, wait_healthy, StageFailed) -> None:
    """Executa o estágio 'canary' ou 'bluegreen' dentro de Run. Devolve 'skipped' quando não há versão anterior para comparar."""
    p, a = run.p, run.app
    strat = a["strategy"]
    cfg = normalize(json.loads(a["rollout"] or "{}"))
    ppath = cfg.get("probe_path") or a["health_path"]
    plc = run._placements()
    stage = strat

    def body(log) -> str | None:
        if not run.prev or not run.prev.get("image"):
            log("primeiro deploy: não há versão anterior para comparar; seguindo para a publicação normal")
            return "skipped"
        proxied = bool(a["domain"]) and p.db.setting("proxy_enabled") == "1"
        log(("tráfego dividido pelo proxy (Caddy)" if proxied else "sem domínio/proxy ativo: a divisão de tráfego não é aplicada, mas a versão nova é medida por sondagem direta") + f" · estratégia {strat}")
        n_new = 1 if strat == "canary" else len(plc)
        news = []
        for i in range(n_new):
            name = f"tb-{run.slug}-canary" if strat == "canary" else f"tb-{run.slug}-green{i}"
            with p.apps.temp_port(500 + i * 7) as port:
                run._start(name, image, port, log)
            run.rollout_names.append(name)
            news.append((name, port))
            if not wait_healthy(port, a["health_path"], p.health_timeout, log):
                log(run.engine.logs(name, 30))
                raise StageFailed(f"a versão nova ({name}) não ficou saudável; produção NÃO foi alterada")
        extras = [f"{n}:{a['container_port']}" for n, _ in news]
        # linha de base: latência da versão atual
        base = []
        for pl in plc[:2]:
            _, lat = probe(http_get, pl["port"], ppath, pl["host"], 5, 0)
            base += lat
        baseline = sum(base) / len(base) if base else 0.0
        steps = cfg["steps"] if strat == "canary" else [100]
        for i, w in enumerate(steps):
            if proxied:
                p.network.set_traffic(a["id"], extras, w, only_extras=(w == 100))
            log(f"passo {i + 1}/{len(steps)}: {w}% do tráfego para a versão nova" + ("" if proxied else " (simulado, sem proxy)"))
            per = max(1, cfg["probes"] // len(news))
            errs, lat = 0, []
            interval = cfg["step_seconds"] / max(1, cfg["probes"]) if strat == "canary" else 0
            for name, port in news:
                e, l = probe(http_get, port, ppath, "127.0.0.1", per, interval)
                errs, lat = errs + e, lat + l
            total = max(1, per * len(news))
            err_pct = 100.0 * errs / total
            avg, p95 = (sum(lat) / len(lat) if lat else 0.0), pctl(lat, 95)
            ok = err_pct <= cfg["max_error_pct"] and p95 <= cfg["max_latency_ms"]
            p.db.x("INSERT INTO rollout_steps(deployment_id,step,weight,probes,errors,avg_ms,p95_ms,baseline_ms,ok,ts) VALUES(?,?,?,?,?,?,?,?,?,?)",
                   (run.id, i + 1, w, total, errs, avg, p95, baseline, 1 if ok else 0, time.time()))
            log(f"  {total} sondagens · erros {errs} ({err_pct:.1f}% / limite {cfg['max_error_pct']}%) · latência média {avg:.0f} ms, p95 {p95:.0f} ms (limite {cfg['max_latency_ms']} ms; versão atual {baseline:.0f} ms)")
            if not ok:
                raise StageFailed(("taxa de erro" if err_pct > cfg["max_error_pct"] else "latência") + f" acima do limite no passo {i + 1} ({w}%): a produção continua na versão anterior")
        if strat == "bluegreen" and cfg["hold_seconds"]:
            log(f"verde ativo; segurando {cfg['hold_seconds']} s com a versão antiga de reserva para voltar na hora se piorar")
            end = time.time() + cfg["hold_seconds"]
            while time.time() < end:
                e, _ = probe(http_get, news[0][1], a["health_path"], "127.0.0.1", 3, 1)
                if e >= 2:
                    raise StageFailed("a versão verde começou a falhar durante a espera; tráfego devolvido à versão antiga")
        log("✔ versão nova aprovada pelas métricas; seguindo para a troca definitiva (a versão antiga só sai depois da publicação)")
        return None
    run._stage(stage, body)
