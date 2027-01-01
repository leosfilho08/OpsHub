"""Prometheus, Alertmanager e Grafana vistos pelo painel: descoberta das aplicações, explicação das falhas e alertas sem repetição."""
import json
import os
import re
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

import pytest
import yaml

from helpers import deploy, new_app
from panel.api import PanelServer, create_metrics_app
from panel.errors import PanelError
from panel.observability import explain_scrape, fetch, is_metrics

MON = Path(__file__).resolve().parents[2] / "monitoring"
METRICS = (200, "text/plain; version=0.0.4", '# HELP x y\napp_http_requests_total{path="/",status="200"} 3\n')
PAGE = (200, "text/html", "<h1>oi</h1>")


def web(answers, calls=None):
    """Substitui a rede: {parte do endereço: (status, tipo, texto) ou objeto que vira JSON}."""
    def go(url, timeout=3, limit=0):
        if calls is not None:
            calls.append(url)
        for part, a in answers.items():
            if part in url:
                return a if isinstance(a, tuple) else (200, "application/json", json.dumps(a))
        return 0, "", "Connection refused"
    return go


def rules_doc(*rules):
    return {"data": {"groups": [{"rules": [{"health": "ok", "state": "inactive", "alerts": [], "annotations": {}, "labels": {}, **r} for r in rules]}]}}


@pytest.fixture
def stack(panel):
    for k, port in (("prometheus_url", 9090), ("alertmanager_url", 9093), ("grafana_url", 3001)):
        panel.db.set_setting(k, f"http://mon:{port}")
    return panel


def service(panel, status="running"):
    panel.engine.start_service("tb-svc-midia", "img", {}, [], [])
    return panel.db.x("INSERT INTO services(name,title,image,container,env,mounts,status,created_at) VALUES('midia','Jellyfin','img','tb-svc-midia','{}','[]',?,?)", (status, time.time() - 60))


# ------------------------------------------------------------------ "no ar" não depende de /metrics
def test_apps_and_catalog_services_count_without_metrics_endpoint(panel, admin, repo, engine):
    deploy(panel, new_app(panel, admin, repo))
    new_app(panel, admin, repo, name="rascunho")
    sid = service(panel)
    panel.sample_once()
    txt = panel.prometheus_text()
    assert 'opsteira_workload_up{app="demo-app",type="aplicacao"} 1' in txt and 'opsteira_workload_up{app="midia",type="catalogo"} 1' in txt
    assert 'opsteira_workload_up{app="rascunho"' not in txt          # nunca publicada: não está "fora do ar"
    panel.db.x("UPDATE services SET status='stopped' WHERE id=?", (sid,))
    assert 'app="midia"' not in panel.prometheus_text()               # parado de propósito não é falha


def test_applications_and_catalog_services_are_counted_apart_with_the_same_numbers(panel, admin, repo, engine):
    """A Visão geral, o Monitoramento e o Grafana leem a mesma amostra; um serviço nunca entra na conta das aplicações."""
    deploy(panel, new_app(panel, admin, repo))
    sid = service(panel)
    panel.db.x("INSERT INTO services(name,title,image,container,env,mounts,status,created_at) VALUES('blog','Blog','img','tb-svc-blog','{}','[]','stopped',?)", (time.time(),))
    for running in (True, False):
        if not running:
            engine.container_action("tb-svc-midia", "stop")
            time.sleep(0.01)
        panel.sample_once()
        ov, mon, txt = panel.overview(admin), panel.monitoring_overview(), panel.prometheus_text()
        assert [a["name"] for a in ov["apps"]] == ["demo-app"] == [a["name"] for a in mon["apps"]]
        for sv in (ov["services"], mon["services"]):
            assert [(s["id"], s["title"], s["up"]) for s in sv["list"]] == [(sid, "Jellyfin", int(running))] and sv["off"] == 1
        assert f'opsteira_workload_up{{app="midia",type="catalogo"}} {int(running)}' in txt


def test_grafana_counts_each_kind_under_the_name_used_by_the_panel():
    d = json.loads((MON / "grafana/dashboards/opsteira-overview.json").read_text())
    expr = {p["title"]: p["targets"][0]["expr"] for p in d["panels"] if p.get("targets")}
    js = "".join((MON.parent / "ui/src/views" / f).read_text() for f in ("monitoring.ts", "catalog/on-air.ts"))
    for title, kind in (("Aplicações no ar", "aplicacao"), ("Serviços do catálogo no ar", "catalogo")):
        assert f'type="{kind}"' in expr[title] and f"'{title}'" in js


def test_catalog_service_down_alerts_after_two_samples_and_resolves(panel, engine):
    sid = service(panel)
    key = f"service.down:{sid}"
    engine.container_action("tb-svc-midia", "stop")
    panel.sample_once()
    assert key not in {a["key"] for a in panel.alerts()["active"]}
    time.sleep(0.01)
    panel.sample_once()
    alert = next(a for a in panel.alerts()["active"] if a["key"] == key)
    assert alert["title"] == "Jellyfin está fora do ar" and "Catálogo, Instalados" in alert["detail"]
    panel.db.x("DELETE FROM services WHERE id=?", (sid,))
    panel.sample_once()
    assert key not in {a["key"] for a in panel.alerts()["active"]}


def test_overview_says_why(panel, admin, repo, engine):
    aid = deploy(panel, new_app(panel, admin, repo))["app_id"]
    new_app(panel, admin, repo, name="rascunho")
    panel.sample_once()
    apps = {a["name"]: a for a in panel.monitoring_overview()["apps"]}
    assert apps["demo-app"]["state"] == "ok" and apps["rascunho"]["state"] == "off" and "primeira publicação" in apps["rascunho"]["why"]
    a, down = panel.db.one("SELECT * FROM apps WHERE id=?", (aid,)), {"up": 0, "total": 1}
    panel._health[aid]["codes"] = [404]
    assert "404" in panel.app_situation(a, down)[1] and "health check" in panel.app_situation(a, down)[1]
    panel._health[aid]["codes"] = [0]
    assert panel.app_situation(a, down) == ("bad", "Nada responde na porta da aplicação. O container pode ter parado: veja os logs.")


# ------------------------------------------------------------------ descoberta e leitura de /metrics
def test_metrics_format_detection():
    assert is_metrics(*METRICS) and not is_metrics(*PAGE) and not is_metrics(404, "text/plain", METRICS[2]) and not is_metrics(200, "text/plain", "ok")


def test_only_apps_that_publish_metrics_become_targets(panel, admin, repo, engine):
    aid = deploy(panel, new_app(panel, admin, repo, replicas=2))["app_id"]
    calls = []
    panel.mon_fetch = web({"/metrics": PAGE}, calls)
    assert panel.metrics_targets("painel:9101") == [] and panel.app_metrics()[0][2] == "no"
    seen = len(calls)
    panel.app_metrics()
    assert len(calls) == seen                       # não repete a pergunta a cada consulta
    panel._app_metrics.clear()
    panel.mon_fetch = web({"/metrics": METRICS})
    got = panel.metrics_targets("painel:9101")
    assert [t["labels"]["__metrics_path__"] for t in got] == [f"/app-metrics/{aid}/0", f"/app-metrics/{aid}/1"]
    assert got[0]["targets"] == ["painel:9101"] and got[0]["labels"]["app"] == "demo-app"


def test_listener_serves_discovery_and_relay_only_with_token(panel, admin, repo, engine):
    aid = deploy(panel, new_app(panel, admin, repo))["app_id"]
    panel.mon_fetch = web({"/metrics": METRICS})
    srv = PanelServer(create_metrics_app(panel), "127.0.0.1", 0)
    threading.Thread(target=srv.serve_forever, daemon=True).start()

    def get(path, tok=None):
        req = urllib.request.Request(f"http://127.0.0.1:{srv.server_port}{path}", headers={"Authorization": f"Bearer {tok}"} if tok else {})
        try:
            with urllib.request.urlopen(req, timeout=5) as r:
                return r.status, r.read().decode()
        except urllib.error.HTTPError as e:
            return e.code, ""
    tok = panel.metrics_token()
    assert get("/sd/apps")[0] == get(f"/app-metrics/{aid}/0")[0] == 401
    assert json.loads(get("/sd/apps", tok)[1])[0]["targets"] == [f"127.0.0.1:{srv.server_port}"]
    assert get(f"/app-metrics/{aid}/0", tok) == (200, METRICS[2])
    assert get(f"/app-metrics/{aid}/9", tok)[0] == get("/app-metrics/99/0", tok)[0] == get("/app-metrics/1/../../x", tok)[0] == 404
    panel.mon_fetch = web({"/metrics": PAGE})
    assert get(f"/app-metrics/{aid}/0", tok)[0] == 502      # nunca repassa uma página
    srv.shutdown()


def test_fetch_refuses_other_schemes():
    assert fetch("file:///etc/passwd")[0] == 0


# ------------------------------------------------------------------ explicação
@pytest.mark.parametrize("job,error,why,fix", [
    ("opsteira-panel", "server returned HTTP status 401 Unauthorized", "token", "opsteira.sh up"),
    ("opsteira-panel", "context deadline exceeded", "firewall", "ufw"),
    ("opsteira-panel", "dial tcp 172.17.0.1:9101: connect: connection refused", "não está escutando", "PANEL_METRICS_BIND"),
    ("node", "dial tcp: lookup node-exporter on 127.0.0.11:53: no such host", "não está rodando", "opsteira.sh up"),
    ("cadvisor", "connect: connection refused", "parado", "opsteira.sh up"),
    ("apps", "server returned HTTP status 502 Bad Gateway", "502", "logs"),
    ("outro", "algo novo", "algo novo", "logs"),
])
def test_scrape_errors_are_explained(job, error, why, fix):
    got = explain_scrape(job, error)
    assert why in got[0] and fix in got[1]


def test_stack_report(stack, admin, repo, engine):
    targets = {"data": {"activeTargets": [
        {"labels": {"job": "node"}, "health": "up", "lastError": "", "lastScrape": "2026-12-25T12:00:00.123456789-03:00"},
        {"labels": {"job": "opsteira-panel"}, "health": "down", "lastError": "HTTP status 401", "lastScrape": "2026-12-25T15:00:00Z"},
        {"labels": {"job": "apps", "app": "loja", "replica": "1"}, "health": "unknown", "lastScrape": "0001-01-01T00:00:00Z"}]}}
    rules = rules_doc({"name": "A"}, {"name": "B", "state": "firing", "annotations": {"nome": "Banco parado", "acao": "Ligue"}, "alerts": [{"annotations": {"titulo": "Banco loja parado", "summary": "parou"}}]})
    stack.mon_fetch = web({"/targets": targets, "/rules": rules, "/api/v2/status": {}, "/api/health": (0, "", "refused")})
    r = stack._read_stack()
    assert {p["name"]: p["state"] for p in r["programs"]} == {"Prometheus": "ok", "Alertmanager": "ok", "Grafana": "down"}
    assert [(s["name"], s["state"]) for s in r["scrapes"]] == [("Painel Opsteira", "down"), ("loja (réplica 1)", "wait"), ("Servidor", "ok")]
    assert r["scrapes"][1]["at"] is None and r["scrapes"][2]["at"] == 1798210800
    assert r["rules"][0]["title"] == "Banco parado" and r["rules"][0]["hits"] == ["Banco loja parado: parou"] and r["rules"][0]["fix"] == "Ligue"


def test_stack_report_without_anything_configured(panel):
    r = panel._read_stack()
    assert {p["state"] for p in r["programs"]} == {"off"} and r["scrapes"] is None and r["rules"] is None


# ------------------------------------------------------------------ alertas
def fire(name, status="firing", **labels):
    return {"alerts": [{"status": status, "labels": {"alertname": name, "severity": "critical", **labels}, "annotations": {"titulo": "Título claro", "summary": "O que houve", "acao": "O que fazer"}}]}


def test_alert_text_comes_from_the_rule_and_echo_is_not_repeated(panel):
    panel.alertmanager_webhook(fire("ErrosHTTP5xx", app="loja"))
    assert [(a["title"], a["detail"]) for a in panel.alerts()["active"]] == [("Título claro", "O que houve. O que fazer")]
    assert panel.alertmanager_webhook(fire("PainelBancoParado", origem="painel"))["processed"] == 0
    assert len(panel.alerts()["active"]) == 1


def test_stale_prometheus_alerts_close_on_the_second_look(stack):
    for name in ("AplicacaoForaDoAr", "Calma", "Disparada", "DeOutroPrometheus"):
        stack.alertmanager_webhook(fire(name))
    stack.mon_fetch = web({"/rules": rules_doc({"name": "Calma"}, {"name": "Disparada", "state": "firing"})})
    stack._close_stale_alerts()
    assert len(stack.alerts()["active"]) == 4
    stack._close_stale_alerts()
    assert {a["key"].split(":")[1] for a in stack.alerts()["active"]} == {"Disparada", "DeOutroPrometheus"}


def test_nothing_closes_while_prometheus_is_silent_or_starting(stack):
    stack.alertmanager_webhook(fire("Calma"))
    for answer in ({}, {"/rules": rules_doc({"name": "Calma", "health": "unknown"})}, {}):
        stack.mon_fetch = web(answer)
        stack._close_stale_alerts()
    assert len(stack.alerts()["active"]) == 1


# ------------------------------------------------------------------ configuração nova
def test_new_files_restart_only_our_containers_once(stack, engine, tmp_path):
    (tmp_path / "prometheus.yml").write_text("a")
    os.utime(tmp_path / "prometheus.yml", (2_000_000_000, 2_000_000_000))
    stack.mon_dir = tmp_path
    stack.mon_fetch = web({"runtimeinfo": {"data": {"lastConfigTime": "2026-12-25T12:00:00Z"}}, "/api/v2/status": {"uptime": "2026-12-25T12:00:00Z"}})
    stack._apply_monitoring_files()
    assert not [h for h in engine.history if h[0] == "restart"]       # o Prometheus não é o desta pasta
    engine.compose_container = lambda folder, name: f"monitoring-{name}-1" if folder == tmp_path else ""
    stack._apply_monitoring_files()
    stack._apply_monitoring_files()
    assert [h for h in engine.history if h[0] == "restart"] == [("restart", "monitoring-prometheus-1")]


# ------------------------------------------------------------------ versões dos programas
@pytest.fixture
def running(stack, engine):
    """Grafana numa versão antiga e Prometheus na do arquivo, os dois criados por esta pasta."""
    from panel.monversions import wanted_images
    stack.mon_dir, done = MON, []
    now = {"grafana": "grafana/grafana:11.3.1", "prometheus": wanted_images((MON / "docker-compose.yml").read_text())["prometheus"]}
    engine.compose_here = lambda folder: {s: {"name": f"monitoring-{s}-1", "image": i} for s, i in now.items()} if folder == MON else {}
    engine.container_env = lambda name, key: "senha-do-grafana" if name == "monitoring-grafana-1" else ""
    engine.compose_refresh = lambda folder, file, services, env: done.append((file, services, env)) or (True, "")
    stack.refreshed = done
    yield stack


def test_grafana_only_leaves_out_data_sources_nobody_uses():
    """Cada tipo de fonte de dados é um programa ligado o tempo todo. Desligar um que está em uso deixaria os painéis vazios."""
    env = yaml.safe_load((MON / "docker-compose.yml").read_text())["services"]["grafana"]["environment"]
    default = re.fullmatch(r"\$\{GRAFANA_DISABLE_PLUGINS-(.*)\}", env["GF_PLUGINS_DISABLE_PLUGINS"])      # com "-", vazio em monitoring/.env liga todas
    off = set(default[1].split(","))
    used = {d["type"] for f in (MON / "grafana/provisioning/datasources").glob("*.yml") for d in yaml.safe_load(f.read_text())["datasources"]}
    used |= set(re.findall(r'"datasource": *\{[^}]*"type": *"([^"]+)"', "".join(f.read_text() for f in (MON / "grafana/dashboards").glob("*.json"))))
    assert len(off) == 14 and "prometheus" in used and not off & used


def test_versions_compare_the_file_with_what_is_running(running, admin):
    from panel.monversions import NAMES, wanted_images
    wanted = wanted_images((MON / "docker-compose.yml").read_text())
    assert set(wanted) == set(NAMES) == set(yaml.safe_load((MON / "docker-compose.yml").read_text())["services"])
    assert running.monitoring_versions(admin) == {"old": [{"name": "Grafana", "from": "11.3.1", "to": wanted["grafana"].split(":")[1]}], "running": False, "error": ""}


def test_update_keeps_the_grafana_password_and_reports_failure(running, admin, engine):
    running._mon_update_job("admin")
    assert running.refreshed == [("docker-compose.yml", ["grafana", "prometheus"], {"GRAFANA_ADMIN_PASSWORD": "senha-do-grafana"})]
    engine.compose_refresh = lambda *a: (False, "sem internet")
    running._mon_update_job("admin")
    assert running.monitoring_versions(admin)["error"] == "sem internet"
    assert [r["detail"] for r in running.db.q("SELECT detail FROM audit WHERE action='monitoramento.versoes' ORDER BY id")] == ["", "sem internet"]


def test_only_one_update_at_a_time_and_only_for_admins(running, admin):
    running._mon_update = {"running": True, "error": ""}
    with pytest.raises(PanelError, match="em andamento"):
        running.monitoring_update(admin)
    running.create_user(admin, "dev1", "Dev-Senha-12345", "dev", "")
    with pytest.raises(PanelError):
        running.monitoring_versions(running.db.one("SELECT * FROM users WHERE username='dev1'"))


# ------------------------------------------------------------------ arquivos
def test_every_rule_explains_itself():
    for g in yaml.safe_load((MON / "alerts.yml").read_text())["groups"]:
        for r in g["rules"]:
            assert {"nome", "titulo", "summary", "acao"} <= set(r["annotations"]), r["alert"]
            assert "{{" not in r["annotations"]["nome"] + r["annotations"]["acao"], r["alert"]


def test_no_fixed_application_address():
    jobs = {j["job_name"]: j for j in yaml.safe_load((MON / "prometheus.yml").read_text())["scrape_configs"]}
    assert "static_configs" not in jobs["apps"] and jobs["apps"]["http_sd_configs"][0]["url"].endswith("/sd/apps")


def test_dashboards_explain_every_panel_and_empty_state():
    boards = (MON.parent / "ui/src/views/monitoring.ts").read_text()
    for f in (MON / "grafana/dashboards").glob("*.json"):
        d = json.loads(f.read_text())
        assert f"'{d['uid']}'" in boards
        for p in d["panels"]:
            if p["type"] == "row":
                continue
            has_fallback = any(re.search(r"vector\(", t["expr"]) for t in p["targets"])
            assert p["description"] and (p["fieldConfig"]["defaults"].get("noValue") or has_fallback), p["title"]


# ------------------------------------------------------------------ ligar e desligar pela tela
@pytest.fixture
def folder(panel, engine, tmp_path):
    mon = tmp_path / "monitoring"
    mon.mkdir()
    (mon / "docker-compose.yml").write_text((MON / "docker-compose.yml").read_text())
    panel.mon_dir, up, calls = mon, {}, []

    def refresh(folder, file, services, env):
        calls.append(env["GRAFANA_ADMIN_PASSWORD"])
        up.update({s: {"name": s, "image": "x:1"} for s in services})
        return True, ""
    engine.compose_refresh = refresh
    engine.compose_remove = lambda *a: (up.clear(), (True, ""))[1]
    engine.compose_here = lambda f: dict(up)
    engine.container_env = lambda name, key: calls[-1]
    engine.bridge_address = lambda: "127.0.0.1"
    panel.mon_fetch = lambda url, *a: (200, "application/json", "{}")
    panel.passwords = calls
    return mon


def settled(panel):
    end = time.time() + 10
    while panel._mon_update["running"] and time.time() < end:
        time.sleep(0.02)
    return panel._mon_update["error"]


def test_turning_on_prepares_everything_and_off_keeps_the_data(panel, admin, folder, monkeypatch):
    monkeypatch.setattr("panel.monstack.METRICS_PORT", 0)          # qualquer porta livre
    panel.monitoring_on(admin)
    assert settled(panel) == "" and len(panel.monitoring_state(admin)["on"]) == 5
    assert (folder / "panel.token").read_text() == panel.metrics_token() and panel.db.setting("grafana_url") == "http://127.0.0.1:3001"
    port = panel.metrics_listener.server_port
    ask = urllib.request.Request(f"http://127.0.0.1:{port}/metrics", headers={"Authorization": "Bearer " + panel.metrics_token()})
    with urllib.request.urlopen(ask, timeout=10) as r:
        assert b"opsteira_" in r.read()                              # o Prometheus já alcança o painel, sem reiniciar
    first = panel.grafana_password(admin)["password"]
    assert len(first) >= 20 and first not in panel.db.conn.execute("SELECT value FROM settings WHERE key='grafana_password'").fetchone()[0]
    panel.monitoring_off(admin)
    assert settled(panel) == "" and panel.db.setting("grafana_url") == "" and panel.metrics_listener is None
    panel.monitoring_on(admin)
    assert settled(panel) == "" and panel.passwords == [first, first]            # o Grafana guarda a senha da primeira partida
    panel.monitoring_off(admin)
    settled(panel)


def test_turning_on_explains_what_went_wrong_and_respects_outside_addresses(panel, admin, folder, engine, monkeypatch):
    monkeypatch.setattr("panel.monstack.METRICS_PORT", 0)
    panel.db.set_setting("grafana_url", "https://grafana.empresa.com.br")
    engine.compose_refresh = lambda *a: (False, "Error response from daemon: Bind for 127.0.0.1:3001 failed: port is already allocated")
    panel.monitoring_on(admin)
    assert settled(panel) == "a porta 3001 já está em uso por outro programa desta máquina"
    panel.monitoring_off(admin)
    assert settled(panel) == "" and panel.db.setting("grafana_url") == "https://grafana.empresa.com.br"
    panel.create_user(admin, "dev1", "Dev-Senha-12345", "dev", "")
    dev = panel.db.one("SELECT * FROM users WHERE username='dev1'")
    for blocked in (panel.monitoring_on, panel.monitoring_off, panel.grafana_password):
        with pytest.raises(PanelError):
            blocked(dev)
