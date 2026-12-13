"""Monitoramento central: coleta, alertas, painel único, DORA e exposição Prometheus."""
import json
import re
import threading
import time
import urllib.request

import pytest

from helpers import new_app
from panel.service import PanelError


def run(panel, aid):
    did = panel.start_deploy("teste", aid)
    assert panel.wait_idle(40)
    return panel.deployment_view(did)


def host(cpu=10, mem=40, disk=30):
    return lambda path="/": {"cpu": cpu, "load1": 0.5, "mem_used_mb": mem * 10, "mem_total_mb": 1000, "disk_used_gb": disk, "disk_total_gb": 100}


class Hook:
    def __init__(self):
        from http.server import BaseHTTPRequestHandler, HTTPServer
        self.got, outer = [], self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a): pass

            def do_POST(self):
                outer.got.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
                self.send_response(200); self.send_header("Content-Length", "0"); self.end_headers()
        self.srv = HTTPServer(("127.0.0.1", 0), H)
        self.url = f"http://127.0.0.1:{self.srv.server_port}/h"
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()

    @property
    def events(self):
        return [g["event"] for g in self.got]


@pytest.fixture
def hook(panel, admin):
    h = Hook()
    panel.notifier.sync = True
    panel.notify_configure(admin, {"webhook": h.url})
    yield h
    h.srv.shutdown()


def test_read_host_real_proc():
    from panel import monitor
    monitor.read_host()
    h = monitor.read_host()
    assert h is None or (0 <= h["cpu"] <= 100 and h["mem_total_mb"] > 0 and h["disk_total_gb"] > 0)


def test_sampling_stores_host_apps_replicas_and_dbs(panel, admin, repo, engine):
    panel.host_reader = host()
    aid = new_app(panel, admin, repo, replicas=2)
    run(panel, aid)
    dbid = panel.create_database(admin, "loja", "postgres")
    panel.sample_once()
    assert panel.db.one("SELECT COUNT(*) n FROM host_samples")["n"] == 1
    reps = panel.db.q("SELECT name,up FROM ctr_samples WHERE kind='app' ORDER BY name")
    assert [(r["name"], r["up"]) for r in reps] == [("tb-demo-app", 1), ("tb-demo-app-r1", 1)]
    assert panel.db.one("SELECT up FROM ctr_samples WHERE kind='db' AND ref_id=?", (dbid,))["up"] == 1
    s = panel.db.one("SELECT up,total FROM samples WHERE app_id=?", (aid,))
    assert (s["up"], s["total"]) == (2, 2)


def test_overview_has_everything(panel, admin, repo, engine):
    panel.host_reader = host(cpu=33)
    aid = new_app(panel, admin, repo)
    run(panel, aid)
    panel.create_database(admin, "loja", "postgres")
    panel.add_server(admin, "srv-a", "127.0.0.1", "deploy")
    for _ in range(2):
        panel.sample_once()
    o = panel.monitoring_overview(6)
    assert o["host"]["latest"]["cpu"] == 33 and len(o["host"]["series"]) == 2
    assert o["servers"][0]["name"] == "este computador" and {s["name"] for s in o["servers"]} == {"este computador", "srv-a"}
    a = o["apps"][0]
    assert a["name"] == "demo-app" and a["up"] == 1 and a["uptime_24h"] == 100.0 and len(a["series"]) == 2
    assert o["databases"][0]["up"] == 1 and o["deploys"]["total"] == 1 and o["alerts"]["active"] == []
    assert len(o["deploys"]["per_day"]) == 14 and o["deploys"]["per_day"][-1]["ok"] == 1


def test_host_alerts_need_three_samples_and_resolve(panel, admin, hook):
    panel.host_reader = host(cpu=97)
    panel.sample_once(); panel.sample_once()
    assert panel.alerts()["active"] == []                       # ainda sem 3 amostras
    panel.sample_once()
    act = panel.alerts()["active"]
    assert [a["key"] for a in act] == ["host.cpu"] and hook.events == ["alert.firing"]
    panel.sample_once()
    assert len(panel.alerts()["active"]) == 1 and len(hook.got) == 1     # não duplica
    panel.host_reader = host(cpu=5)
    for _ in range(3):
        panel.sample_once()
    assert panel.alerts()["active"] == [] and hook.events == ["alert.firing", "alert.resolved"]
    assert panel.alerts()["recent"][0]["resolved_at"]


def test_memory_and_disk_alerts_and_thresholds(panel, admin):
    panel.host_reader = host(mem=95, disk=90)
    for _ in range(3):
        panel.sample_once()
    keys = {a["key"] for a in panel.alerts()["active"]}
    assert keys == {"host.mem", "host.disk"}
    panel.set_thresholds(admin, {"alert_mem": 99, "alert_disk": 95})
    panel.sample_once()
    assert panel.alerts()["active"] == []
    for bad in ({"alert_cpu": 5}, {"alert_cpu": "x"}, {"alert_mem": 101}):
        with pytest.raises(PanelError):
            panel.set_thresholds(admin, bad)


def test_app_down_and_degraded_alerts(panel, admin, repo, engine, hook):
    panel.host_reader = host()
    panel.notify_configure(admin, {"events": ["health.down", "health.up", "alert.firing", "alert.resolved"]})
    aid = new_app(panel, admin, repo, replicas=2)
    run(panel, aid)
    panel.sample_once()
    engine.stop("tb-demo-app-r1")
    panel.sample_once()
    assert {a["key"] for a in panel.alerts()["active"]} == {f"app.degraded:{aid}"} and hook.events == ["alert.firing"]
    engine.stop("tb-demo-app")
    panel.sample_once(); panel.sample_once()
    assert {a["key"] for a in panel.alerts()["active"]} == {f"app.down:{aid}"}
    assert hook.events[-1] == "health.down"
    panel.restart_app(admin, aid)
    panel.sample_once()
    assert panel.alerts()["active"] == [] and hook.events[-1] == "health.up"


def test_database_and_backup_and_server_and_proxy_alerts(panel, admin, engine):
    panel.host_reader = host()
    dbid = panel.create_database(admin, "loja", "postgres")
    panel.sample_once()
    engine.dbs.pop("tb-db-loja")
    panel.sample_once()
    assert f"db.down:{dbid}" in {a["key"] for a in panel.alerts()["active"]}
    panel.db.x("UPDATE databases SET created_at=?, last_backup_at=NULL WHERE id=?", (time.time() - 3 * 86400, dbid))
    panel.sample_once()
    assert f"backup.old:{dbid}" in {a["key"] for a in panel.alerts()["active"]}
    sid = panel.add_server(admin, "srv-a", "127.0.0.1", "deploy")
    engine.shared["down"].add("srv-a")
    panel.check_servers_tick(); panel.sample_once()
    assert f"server.offline:{sid}" in {a["key"] for a in panel.alerts()["active"]}
    panel.proxy_configure(admin, True, 8080, 8443)
    engine.shared["proxy"]["running"] = False
    panel.sample_once()
    assert "proxy.down" in {a["key"] for a in panel.alerts()["active"]}
    engine.shared["down"].clear(); engine.shared["proxy"]["running"] = True
    panel.check_servers_tick(); panel.sample_once()
    assert f"server.offline:{sid}" not in {a["key"] for a in panel.alerts()["active"]} and "proxy.down" not in {a["key"] for a in panel.alerts()["active"]}


def test_deploy_stats_dora(panel, admin, repo, engine):
    aid = new_app(panel, admin, repo)
    run(panel, aid)
    repo.commit("quebra", BREAK="1")
    assert run(panel, aid)["status"] == "failed"
    (repo.path / "BREAK").unlink()
    repo.commit("conserta")
    run(panel, aid)
    st = panel.deploy_stats(14)
    assert st["total"] == 3 and st["failure_rate"] == 33 and st["mttr_s"] is not None and st["frequency_per_day"] == round(3 / 14, 2)


PROM_LINE = re.compile(r'^([a-zA-Z_:][a-zA-Z0-9_:]*)(\{[^}]*\})? (-?[0-9.eE+-]+|NaN)$')


def test_prometheus_text_is_valid_and_complete(panel, admin, repo, engine):
    panel.host_reader = host()
    aid = new_app(panel, admin, repo, name="loja-web", replicas=2)
    run(panel, aid)
    panel.create_database(admin, "loja", "postgres")
    panel.sample_once()
    txt = panel.prometheus_text()
    for line in txt.splitlines():
        assert line.startswith("#") or PROM_LINE.match(line), line
    for name in ("terabits_host_cpu_percent", "terabits_app_replicas_up", "terabits_app_replicas_total", "terabits_database_up", "terabits_database_last_backup_timestamp_seconds",
                 "terabits_server_up", "terabits_alerts_firing", "terabits_deploys_per_day", "terabits_deployments_total", "terabits_app_last_deploy_success"):
        assert f"# TYPE {name} " in txt, name
    assert 'terabits_app_replicas_up{app="loja-web"} 2' in txt and 'terabits_database_up{database="loja",engine="postgres"} 1' in txt


def test_prometheus_label_escaping(panel):
    from panel.monitor import _prom_escape
    assert _prom_escape('a"b\\c\nd') == 'a\\"b\\\\c d'


def test_metrics_token_stable_and_listener(panel):
    from http.server import ThreadingHTTPServer
    from panel.api import make_metrics_handler
    t = panel.metrics_token()
    assert t == panel.metrics_token() and len(t) >= 40
    srv = ThreadingHTTPServer(("127.0.0.1", 0), make_metrics_handler(panel))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_port}"

    def get(path, tok=None):
        req = urllib.request.Request(base + path, headers={"Authorization": f"Bearer {tok}"} if tok else {})
        try:
            with urllib.request.urlopen(req, timeout=3) as r:
                return r.status, r.read()
        except urllib.error.HTTPError as e:
            return e.code, b""
    assert get("/healthz")[0] == 200 and get("/metrics")[0] == 401 and get("/metrics", "errado")[0] == 401
    assert get("/metrics", t)[0] == 200 and get("/api/apps", t)[0] == 404 and get("/", t)[0] == 404      # só serve /metrics
    srv.shutdown()


def test_grafana_dashboard_and_prometheus_files_valid():
    import pathlib
    root = pathlib.Path(__file__).resolve().parents[2] / "monitoring"
    d = json.loads((root / "grafana/dashboards/terabits-panel.json").read_text())
    assert d["uid"] == "terabits-panel" and len(d["panels"]) >= 10
    exprs = " ".join(t["expr"] for p in d["panels"] for t in p["targets"])
    for m in re.findall(r"terabits_[a-z0-9_]+", exprs):
        assert m  # nomes usados existem na lista da exposição
    assert "terabits-panel" in (root / "prometheus.yml").read_text() and "PainelBancoParado" in (root / "alerts.yml").read_text()


def test_dashboard_metrics_exist_in_exposition(panel, admin, repo, engine):
    import pathlib
    panel.host_reader = host()
    aid = new_app(panel, admin, repo)
    run(panel, aid)
    panel.create_database(admin, "loja", "postgres")
    panel.add_server(admin, "srv-a", "127.0.0.1", "deploy")
    panel.sample_once()
    txt = panel.prometheus_text()
    d = json.loads((pathlib.Path(__file__).resolve().parents[2] / "monitoring/grafana/dashboards/terabits-panel.json").read_text())
    for p in d["panels"]:
        for t in p["targets"]:
            for m in re.findall(r"terabits_[a-z0-9_]+", t["expr"]):
                assert f"# TYPE {m} " in txt, f"{m} usada em '{p['title']}' não existe"
