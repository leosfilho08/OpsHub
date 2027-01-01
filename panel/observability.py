"""Prometheus, Alertmanager e Grafana vistos pelo painel: quem está sendo lido, o que falhou, por quê e o que fazer.

Também entrega ao Prometheus a lista de aplicações que publicam métricas próprias. As aplicações escutam só em 127.0.0.1, onde um
container não chega; por isso o Prometheus lê `/metrics` delas através do painel, no mesmo endereço e com o mesmo token do resto."""
import json
import re
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
from typing import Any

from .area import Area
from . import legacy, security

MON_DIR = Path(__file__).resolve().parent.parent / "monitoring"
MAX_METRICS = 4 * 1024 * 1024
METRIC_LINE = re.compile(r"^[a-zA-Z_:][a-zA-Z0-9_:]*(\{.*\})?[ \t]+[-+]?(\d|\.\d|NaN|Inf)", re.M)
KNOWN_SECONDS, RETRY_SECONDS, STACK_SECONDS = 600, 30, 10
RETIRED_RULES = {"AplicacaoForaDoAr"}      # regras que saíram do alerts.yml: um alerta aberto por elas não teria mais quem o fechasse
UP_COMMAND = "`./scripts/opsteira.sh up`"

PANEL_JOBS = ("opsteira-panel", *legacy.METRICS_JOBS)       # depois do primeiro, os de um Prometheus que ainda não releu a configuração
# job do prometheus.yml: (nome na tela, para que serve)
JOBS = {
    "prometheus": ("Prometheus", "O próprio coletor"),
    **dict.fromkeys(PANEL_JOBS, ("Painel Opsteira", "Aplicações, bancos, backups, servidores e deploys")),
    "cadvisor": ("Containers", "CPU e memória de cada container"),
    "node": ("Servidor", "CPU, memória e disco da máquina"),
    "apps": ("Métricas próprias", "O que a aplicação publica em /metrics"),
}


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k) -> None:
        return None


def fetch(url, timeout=3, limit=MAX_METRICS):
    """(status, tipo, texto) sem seguir redirecionamento. Status 0 = sem resposta, com o motivo no texto."""
    try:
        req = urllib.request.Request(security.http_only(url), headers={"Accept": "application/json, text/plain;version=0.0.4, */*;q=0.1"})
        with urllib.request.build_opener(_NoRedirect).open(req, timeout=timeout) as r:
            body = r.read(limit + 1)
            if len(body) > limit:
                return 0, "", "resposta grande demais"
            return r.status, r.headers.get("Content-Type", ""), body.decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        return e.code, "", ""
    except Exception as e:  # noqa: BLE001
        return 0, "", str(getattr(e, "reason", e))


def is_metrics(status, ctype, text) -> bool:
    return status == 200 and "html" not in ctype and bool(METRIC_LINE.search(text))


def explain_scrape(job, error) -> tuple[str, str]:
    """(por que falhou, o que fazer) a partir do erro que o Prometheus devolve em inglês."""
    e, panel = (error or "").lower(), job in PANEL_JOBS
    if "401" in e or "403" in e:
        return "O token que o Prometheus usa não é o do painel.", f"Rode {UP_COMMAND} na pasta do projeto: ele grava o token de novo."
    if "no such file" in e or "credentials" in e or "permission denied" in e:
        return "O Prometheus não conseguiu ler o arquivo do token.", f"Rode {UP_COMMAND} na pasta do projeto: ele grava o token de novo."
    if "refused" in e:
        if panel:
            return "O painel não está escutando no endereço que o Prometheus procura.", "Confira `PANEL_METRICS_BIND` e `PANEL_METRICS_PORT=9101` no arquivo de configuração do painel e reinicie."
        return "O endereço existe, mas nada responde nessa porta: o container está parado ou reiniciando.", f"Rode {UP_COMMAND} na pasta do projeto."
    if "deadline" in e or "timeout" in e or "no route" in e:
        if panel:
            return "O pedido não chega ao painel. Quase sempre é o firewall da máquina.", "Libere a rede do Docker: `sudo ufw allow from 172.16.0.0/12 to any port 9101 proto tcp`"
        return "Demorou demais para responder.", "Se a máquina estiver muito ocupada, espere um minuto. Se continuar, reinicie o container."
    if "no such host" in e or "lookup" in e:
        return "O Prometheus não encontrou esse nome na rede: o container não está rodando.", f"Rode {UP_COMMAND} na pasta do projeto."
    status = re.search(r"http status (\d{3})", e)
    if status:
        if job == "apps":
            return f"A aplicação respondeu {status[1]} em /metrics.", "Veja os logs da aplicação."
        return f"Respondeu com erro {status[1]}.", "Veja os logs desse container."
    return "A leitura falhou: " + (error or "sem detalhe")[:200], "Veja os logs do Prometheus com `./scripts/opsteira.sh logs prometheus`."


def _timestamp(text):
    """Data da API do Prometheus ou do Alertmanager em segundos; 0 se não der para ler."""
    try:
        return datetime.fromisoformat(re.sub(r"\.\d+", "", text or "").replace("Z", "+00:00")).timestamp()
    except ValueError:
        return 0


class ObservabilityMixin(Area):
    mon_dir = MON_DIR
    mon_fetch = staticmethod(fetch)

    # ------------------------------------------------------------------ métricas próprias das aplicações
    def _metrics_apps(self) -> list[Any]:
        return self.db.q("SELECT * FROM apps WHERE current_deployment_id IS NOT NULL AND stopped_at IS NULL AND kind NOT IN ('cron','worker') ORDER BY name")

    def _metrics_urls(self, a) -> dict[Any, Any]:
        """{réplica: endereço do /metrics}, só do que o painel alcança por HTTP direto (em cluster não há porta aberta)."""
        return {pl["idx"]: f"http://{pl['host']}:{pl['port']}/metrics" for pl in self.p.machines.placements(a, persist=False)[0]
                if not pl.get("k8s") and not (pl["server"] and pl["server"]["status"] == "offline")}

    def app_metrics(self) -> list[Any]:
        """[(aplicação, endereços, estado)] com estado 'yes', 'no', 'down' ou 'cluster'. A resposta vale 10 minutos ou até a próxima publicação,
        para não encher de 404 o log de quem não publica métricas."""
        known, now = self.__dict__.setdefault("_app_metrics", {}), time.time()

        def look(a):
            urls = self._metrics_urls(a)
            if not urls:
                return a, urls, "cluster"
            hit = known.get(a["id"])
            if hit and hit[0] > now and hit[1] == a["current_deployment_id"]:
                return a, urls, hit[2]
            answers = [self.mon_fetch(u, 2) for u in urls.values()]
            state = "yes" if any(is_metrics(*r) for r in answers) else "no" if any(r[0] for r in answers) else "down"
            known[a["id"]] = (now + (RETRY_SECONDS if state == "down" else KNOWN_SECONDS), a["current_deployment_id"], state)
            return a, urls, state
        apps = self._metrics_apps()
        if not apps:
            return []
        with ThreadPoolExecutor(min(8, len(apps))) as ex:
            return list(ex.map(look, apps))

    def metrics_targets(self, address) -> list[dict[str, Any]]:
        """Lista no formato http_sd do Prometheus. `address` é por onde ele acabou de falar com o painel."""
        return [{"targets": [address], "labels": {"app": a["name"], "replica": str(i), "instance": f"{a['name']}-{i}", "__metrics_path__": f"/app-metrics/{a['id']}/{i}"}}
                for a, urls, state in self.app_metrics() if state == "yes" for i in urls]

    def metrics_relay(self, app_id, idx):
        """(status, texto) do /metrics de uma réplica. O endereço sai do cadastro, nunca do pedido."""
        a = next((x for x in self._metrics_apps() if x["id"] == app_id), None)
        url = self._metrics_urls(a).get(idx) if a else None
        if not url:
            return 404, "aplicação ou réplica não encontrada"
        status, ctype, text = self.mon_fetch(url, 5)
        return (200, text) if is_metrics(status, ctype, text) else (502, "a aplicação não devolveu métricas")

    # ------------------------------------------------------------------ situação do Prometheus, do Alertmanager e do Grafana
    def _mon_get(self, key, path):
        """(dados, motivo da falha). Dados None quando não respondeu como se espera."""
        status, _, text = self.mon_fetch(self.db.setting(key).rstrip("/") + path)
        if status != 200:
            return None, f"respondeu {status}" if status else text or "sem resposta"
        try:
            return json.loads(text), ""
        except ValueError:
            return None, "o endereço respondeu, mas não é o programa esperado"

    def monitoring_stack(self):
        hit = self.__dict__.get("_mon_stack")
        if hit and hit[0] > time.time():
            return hit[1]
        out = self._read_stack()
        self._mon_stack = (time.time() + STACK_SECONDS, out)
        return out

    def _read_stack(self) -> dict[str, Any]:
        ask = {"targets": ("prometheus_url", "/api/v1/targets?state=active"), "rules": ("prometheus_url", "/api/v1/rules?type=alert"),
               "alertmanager": ("alertmanager_url", "/api/v2/status"), "grafana": ("grafana_url", "/api/health")}
        ask = {k: v for k, v in ask.items() if self.db.setting(v[0])}
        with ThreadPoolExecutor(5) as ex:
            jobs = {k: ex.submit(self._mon_get, *v) for k, v in ask.items()}
            metrics = ex.submit(self.app_metrics)
            got = {k: f.result() for k, f in jobs.items()}
            own = metrics.result()
        programs = []
        for key, probe, name, what in (("prometheus_url", "targets", "Prometheus", "Lê os números e confere as regras de alerta"),
                                       ("alertmanager_url", "alertmanager", "Alertmanager", "Entrega ao painel os alertas do Prometheus"),
                                       ("grafana_url", "grafana", "Grafana", "Desenha os gráficos")):
            if probe not in got:
                programs.append({"name": name, "what": what, "state": "off", "why": "Nenhum endereço cadastrado.", "fix": "Informe em Integrações, Grafana e Prometheus."})
                continue
            data, err = got[probe]
            programs.append({"name": name, "what": what, "url": self.db.setting(key), "state": "down" if data is None else "ok", "why": "" if data is not None else f"O painel não conseguiu falar com ele ({err[:120]}).",
                             "fix": "" if data is not None else f"Rode {UP_COMMAND} na pasta do projeto. Se ele estiver em outra máquina, confira o endereço em Integrações, Grafana e Prometheus."})
        targets = (got.get("targets") or (None,))[0]
        rules = (got.get("rules") or (None,))[0]
        return {"programs": programs, "scrapes": None if targets is None else self._scrapes(targets), "rules": None if rules is None else self._rules(rules),
                "apps": [{"id": a["id"], "name": a["name"], "metrics": state} for a, _, state in own]}

    @staticmethod
    def _scrapes(doc) -> list[Any]:
        rows = []
        for t in (doc.get("data") or {}).get("activeTargets") or []:
            lab = t.get("labels") or {}
            job = lab.get("job", "")
            name, what = JOBS.get(job, (job, "Coleta acrescentada no prometheus.yml"))
            if job == "apps" and lab.get("app"):
                name = f"{lab['app']} (réplica {lab.get('replica', '0')})"
            health = t.get("health")
            why, fix = explain_scrape(job, t.get("lastError")) if health == "down" else ("Ainda não foi lido: a primeira leitura sai em até 15 segundos." if health != "up" else "", "")
            at = _timestamp(t.get("lastScrape"))
            rows.append({"job": job, "name": name, "what": what, "state": {"up": "ok", "down": "down"}.get(health, "wait"), "why": why, "fix": fix, "error": t.get("lastError") or "", "at": at if at > 0 else None})
        order = {"down": 0, "wait": 1, "ok": 2}
        return sorted(rows, key=lambda r: (order[r["state"]], r["name"]))

    @staticmethod
    def _rules(doc) -> list[Any]:
        rows = []
        for r in (r for g in (doc.get("data") or {}).get("groups") or [] for r in g.get("rules") or []):
            ann, lab = r.get("annotations") or {}, r.get("labels") or {}
            hits = [": ".join(filter(None, ((x.get("annotations") or {}).get(k, "") for k in ("titulo", "summary")))) for x in r.get("alerts") or []]
            broken = r.get("health") == "err"
            rows.append({"name": r.get("name", ""), "title": ann.get("nome") or r.get("name", ""), "severity": lab.get("severity", "warning"), "echo": lab.get("origem") == "painel",
                         "state": "broken" if broken else r.get("state") or "inactive", "checked": r.get("health") == "ok", "hits": [x for x in hits if x][:10],
                         "why": r.get("lastError", "")[:200] if broken else "", "fix": ann.get("acao", "")})
        order = {"broken": 0, "firing": 1, "pending": 2}
        return sorted(rows, key=lambda r: (order.get(r["state"], 3), r["title"]))

    # ------------------------------------------------------------------ rotina de fundo
    def monitoring_tick(self) -> None:
        if self.db.setting("prometheus_url"):
            self._apply_monitoring_files()
            self._close_stale_alerts()

    def _apply_monitoring_files(self) -> None:
        """Depois de uma atualização do painel, o Prometheus e o Alertmanager continuam com a configuração antiga: o arquivo novo só entra
        quando o container reinicia. Mexe apenas nos containers criados por esta pasta, e uma vez por mudança."""
        for service, setting, path, field, files in (("prometheus", "prometheus_url", "/api/v1/status/runtimeinfo", ("data", "lastConfigTime"), ("prometheus.yml", "alerts.yml")),
                                                     ("alertmanager", "alertmanager_url", "/api/v2/status", ("uptime",), ("alertmanager.yml",))):
            if not self.db.setting(setting):
                continue
            changed = max((f.stat().st_mtime for f in (self.mon_dir / n for n in files) if f.is_file()), default=0)
            data, _ = self._mon_get(setting, path)
            for k in field:
                data = data.get(k) if isinstance(data, dict) else None
            loaded = _timestamp(data)
            mark = f"mon_applied_{service}"
            if not loaded or changed <= loaded + 1 or self.db.setting(mark) == str(changed):
                continue
            container = self.engine.compose_container(self.mon_dir, service)
            if container:
                self.db.set_setting(mark, str(changed))
                ok, out = self.engine.restart(container)
                self.db.audit("painel", "monitoramento.configuracao_aplicada", service, "" if ok else out)

    def _close_stale_alerts(self) -> None:
        """Fecha alertas do Prometheus que ele mesmo já não sustenta: o aviso de fim se perde se o Alertmanager reiniciar no meio.
        Só fecha na segunda conferência seguida, porque logo depois de reiniciar as regras ainda não têm dados."""
        active = self.db.q("SELECT key FROM alerts WHERE resolved_at IS NULL AND key LIKE 'prom:%'")
        doc = self._mon_get("prometheus_url", "/api/v1/rules?type=alert")[0] if active else None
        if doc is None:
            self._stale_alerts = set()
            return
        rules = {r["name"]: r for r in self._rules(doc)}

        def over(key):
            name = key.split(":")[1]
            r = rules.get(name)
            return r["echo"] or (r["checked"] and r["state"] == "inactive") if r else bool(rules) and name in RETIRED_RULES
        stale = {r["key"] for r in active if over(r["key"])}
        for key in stale & self.__dict__.get("_stale_alerts", set()):
            self.set_alert(key, False)
        self._stale_alerts = stale
