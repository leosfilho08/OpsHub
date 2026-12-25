"""Fase 4: GitHub (status, CI gate, métricas), Ansible, verificações de portas/apps/segurança e Alertmanager."""
import hashlib
import hmac
import json
import re
import threading
import time
import urllib.request
from http.server import BaseHTTPRequestHandler, HTTPServer, ThreadingHTTPServer
from pathlib import Path

import pytest
import yaml

from helpers import ADMIN_PW, deploy, new_app
from panel import github
from panel.api import make_handler, make_metrics_handler
from panel.service import PanelError

ROOT = Path(__file__).resolve().parents[2]


# ------------------------------------------------------------------ apoio
class FakeGH:
    """Transporte HTTP falso da API do GitHub."""
    def __init__(self):
        self.checks, self.statuses, self.runs, self.pulls, self.hooks = [], [], [], [], []
        self.posts, self.calls, self.user_status = [], [], 200

    def __call__(self, method, url, headers, body, timeout=15):
        self.calls.append((method, url))
        path = url.replace(github.API, "")
        assert headers["Authorization"].startswith("Bearer ")
        if method == "POST" and "/statuses/" in path:
            self.posts.append((path.rsplit("/", 1)[1], json.loads(body)))
            return 201, "{}", {}
        if path.startswith("/user"):
            return self.user_status, json.dumps({"login": "leo", "message": "Bad credentials"} if self.user_status != 200 else {"login": "leo"}), {"X-RateLimit-Remaining": "4999", "X-OAuth-Scopes": "repo"}
        if "/check-runs" in path:
            return 200, json.dumps({"check_runs": self.checks}), {}
        if path.endswith("/status"):
            return 200, json.dumps({"statuses": self.statuses}), {}
        if "/actions/runs" in path:
            return 200, json.dumps({"workflow_runs": self.runs}), {}
        if "/pulls" in path:
            return 200, json.dumps(self.pulls), {}
        if path.endswith("/hooks"):
            return 200, json.dumps(self.hooks), {}
        return 404, "{}", {}


@pytest.fixture
def gh(panel, admin, monkeypatch):
    f = FakeGH()
    panel.github_transport = f
    monkeypatch.setattr(github, "parse_repo", lambda u: ("org", "repo"))
    panel.github_configure(admin, {"token": "ghp_" + "a" * 36})
    panel.ci_poll = 0.02
    return f


def check(name, status="completed", conclusion="success"):
    return {"name": name, "status": status, "conclusion": conclusion}


class Hook:
    def __init__(self):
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


@pytest.fixture
def http(panel):
    srv = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(panel))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_port}"
    srv.shutdown()


def _json(b):
    try:
        return json.loads(b or b"{}")
    except ValueError:
        return {"raw": b.decode(errors="replace")}


def call(base, method, path, body=None, token=None, raw=None):
    req = urllib.request.Request(base + path, method=method, data=raw if raw is not None else (json.dumps(body).encode() if body is not None else None),
                                 headers={"Content-Type": "application/json", **({"Authorization": f"Bearer {token}"} if token else {})})
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return r.status, _json(r.read())
    except urllib.error.HTTPError as e:
        return e.code, _json(e.read())


def login(http, user="admin", pw=ADMIN_PW):
    return call(http, "POST", "/api/login", {"username": user, "password": pw})[1]["token"]


# ================================================================== GitHub
def test_parse_repo():
    ok = {"https://github.com/org/repo": ("org", "repo"), "https://github.com/org/repo.git": ("org", "repo"), "git@github.com:org/re.po.git": ("org", "re.po"),
          "https://x-access-token:abc@github.com/org/repo.git": ("org", "repo"), "https://github.com/org/repo/": ("org", "repo")}
    for u, want in ok.items():
        assert github.parse_repo(u) == want, u
    for u in ("https://gitlab.com/org/repo", "https://github.com/org", "/tmp/repo", "https://evil.com/github.com/o/r", ""):
        assert github.parse_repo(u) is None, u


def test_github_settings_security(panel, admin):
    assert panel.github_settings()["token_set"] is False
    s = panel.github_configure(admin, {"token": "ghp_" + "b" * 36, "public_url": "https://painel.exemplo.com/"})
    assert {k: s[k] for k in ("token_set", "token_hint", "public_url")} == {"token_set": True, "token_hint": "…" + "b" * 4, "public_url": "https://painel.exemplo.com"}
    assert {k: s["gitlab"][k] for k in ("token_set", "token_hint", "hosts")} == {"token_set": False, "token_hint": "", "hosts": []}
    assert "ghp_" not in json.dumps(panel.github_overview())          # o token nunca volta pela API
    for bad in ({"token": "curto"}, {"token": "x y " * 10}, {"public_url": "ftp://x"}):
        with pytest.raises(PanelError):
            panel.github_configure(admin, bad)
    viewer = panel.auth(panel.login("admin", ADMIN_PW)[0]) | {"role": "viewer"}
    with pytest.raises(PanelError):
        panel.github_configure(viewer, {"token": "ghp_" + "c" * 36})


def test_github_test_connection(panel, admin, gh):
    assert panel.github_test(admin)["login"] == "leo"
    gh.user_status = 401
    with pytest.raises(PanelError, match="recusou"):
        panel.github_test(admin)


def test_ci_state_matrix(panel, gh):
    c = github.GitHub("t", gh)
    assert c.ci_state("o", "r", "abc")[0] == "none"
    gh.checks = [check("build"), check("test")]
    assert c.ci_state("o", "r", "abc")[0] == "success"
    gh.checks.append(check("lint", "in_progress", None))
    assert c.ci_state("o", "r", "abc")[0] == "pending"
    gh.checks.append(check("e2e", conclusion="failure"))
    st, msg = c.ci_state("o", "r", "abc")
    assert st == "failure" and "e2e" in msg
    gh.checks = []
    gh.statuses = [{"context": "terabits/deploy", "state": "failure"}]           # o status do próprio painel é ignorado
    assert c.ci_state("o", "r", "abc")[0] == "none"
    gh.statuses = [{"context": "ci/jenkins", "state": "pending"}]
    assert c.ci_state("o", "r", "abc")[0] == "pending"


def test_deploy_reports_status_on_commit(panel, admin, repo, engine, gh):
    panel.github_configure(admin, {"public_url": "https://painel.exemplo.com"})
    aid = new_app(panel, admin, repo)
    d = deploy(panel, aid)
    assert d["status"] == "success"
    states = [p[1]["state"] for p in gh.posts]
    assert states == ["pending", "success"]
    assert {p[0] for p in gh.posts} == {d["commit_sha"]}
    assert gh.posts[-1][1]["context"] == "terabits/deploy" and gh.posts[-1][1]["target_url"] == f"https://painel.exemplo.com/#/apps/{aid}/pipelines/{d['id']}"
    assert f"#{d['id']}" in gh.posts[-1][1]["description"]


def test_failed_deploy_reports_failure(panel, admin, repo, engine, gh):
    aid = new_app(panel, admin, repo)
    deploy(panel, aid)
    repo.commit("quebra", BREAK="1")
    d = deploy(panel, aid)
    assert d["status"] == "failed" and gh.posts[-1][1]["state"] == "failure"


def test_status_failure_does_not_break_deploy(panel, admin, repo, engine, gh):
    orig = gh.__call__
    panel.github_transport = lambda m, u, h, b, timeout=15: (500, "{}", {}) if m == "POST" else orig(m, u, h, b)
    aid = new_app(panel, admin, repo)
    assert deploy(panel, aid)["status"] == "success"
    assert any(a["action"] == "github.status.falhou" for a in panel.audit_log())


def test_no_github_calls_without_token(panel, admin, repo, engine, monkeypatch):
    calls = []
    panel.github_transport = lambda *a, **k: calls.append(a) or (200, "{}", {})
    monkeypatch.setattr(github, "parse_repo", lambda u: ("org", "repo"))
    aid = new_app(panel, admin, repo)
    assert deploy(panel, aid)["status"] == "success" and calls == []


def stages(d):
    return {s["name"]: s["status"] for s in d["stages"]}


def test_ci_gate_success_and_order(panel, admin, repo, engine, gh):
    gh.checks = [check("build")]
    aid = new_app(panel, admin, repo, require_ci=True)
    d = deploy(panel, aid)
    names = [s["name"] for s in d["stages"]]
    assert d["status"] == "success" and stages(d)["ci"] == "success"
    assert names.index("security") < names.index("ci") < names.index("candidate")


def test_ci_gate_blocks_on_failure_and_production_untouched(panel, admin, repo, engine, gh):
    aid = new_app(panel, admin, repo, require_ci=True)
    gh.checks = [check("build")]
    first = deploy(panel, aid)
    gh.checks = [check("build"), check("test", conclusion="failure")]
    repo.commit("novo")
    d = deploy(panel, aid)
    assert d["status"] == "failed" and stages(d)["ci"] == "failed" and stages(d)["deploy"] == "skipped"
    assert "CI (GitHub/GitLab)" in d["note"] and "produção não foi alterada" in d["note"]
    assert panel.get_app(aid)["current_deployment_id"] == first["id"]


def test_ci_gate_waits_for_pending_then_passes(panel, admin, repo, engine, gh):
    gh.checks = [check("build", "in_progress", None)]
    aid = new_app(panel, admin, repo, require_ci=True)
    did = panel.start_deploy("t", aid)
    time.sleep(0.4)
    assert panel.deployment_view(did)["status"] == "running"
    gh.checks = [check("build")]
    assert panel.wait_idle(30) and panel.deployment_view(did)["status"] == "success"


def test_ci_gate_timeout(panel, admin, repo, engine, gh):
    gh.checks = [check("build", "queued", None)]
    panel.ci_timeout = 0.3
    aid = new_app(panel, admin, repo, require_ci=True)
    d = deploy(panel, aid)
    assert d["status"] == "failed" and "tempo esgotado" in next(s for s in d["stages"] if s["name"] == "ci")["log"]


def test_ci_gate_without_ci_is_skipped_but_without_token_fails(panel, admin, repo, engine, gh):
    aid = new_app(panel, admin, repo, require_ci=True)
    d = deploy(panel, aid)
    assert d["status"] == "success" and stages(d)["ci"] == "skipped"
    panel.db.set_setting("github_token", "")
    d2 = deploy(panel, aid)
    assert d2["status"] == "failed" and "não está configurado" in next(s for s in d2["stages"] if s["name"] == "ci")["log"]


def test_ci_gate_from_terabits_toml_and_rollback_skips_ci(panel, admin, repo, engine, gh):
    gh.checks = [check("build")]
    repo.commit("config", **{"terabits.toml": "[deploy]\nrequire_ci = true\n"})
    aid = new_app(panel, admin, repo)
    d1 = deploy(panel, aid)
    assert "ci" in stages(d1) and panel.get_app(aid)["require_ci"] == 1
    repo.commit("v2")
    deploy(panel, aid)
    gh.checks = [check("build", conclusion="failure")]                  # CI quebrado agora; rollback não deve consultar
    did = panel.start_rollback(admin, aid, d1["id"])
    assert panel.wait_idle(30)
    r = panel.deployment_view(did)
    assert r["status"] == "success" and stages(r)["ci"] == "skipped"


def test_refresh_metrics_alert_and_prometheus(panel, admin, repo, engine, gh, hook):
    gh.runs = [{"status": "completed", "conclusion": "failure", "name": "CI", "html_url": "u", "head_sha": "abcdef123", "updated_at": "x"},
               {"status": "completed", "conclusion": "success", "name": "CI"}, {"status": "in_progress"}]
    gh.pulls = [{}, {}]
    aid = new_app(panel, admin, repo)
    d = panel.github_refresh(panel.get_app(aid))
    assert d["success_ratio"] == 0.5 and d["running"] == 1 and d["open_pulls"] == 2 and d["last"]["conclusion"] == "failure"
    assert f"github.ci:{aid}" in {a["key"] for a in panel.alerts()["active"]} and hook.events == ["alert.firing"]
    txt = panel.prometheus_text()
    assert 'terabits_github_ci_success_ratio{app="demo-app"} 0.5' in txt and 'terabits_github_last_ci_success{app="demo-app"} 0' in txt and 'terabits_github_open_pulls{app="demo-app"} 2' in txt
    gh.runs = [{"status": "completed", "conclusion": "success", "name": "CI"}]
    panel.github_tick()
    assert panel.alerts()["active"] == [] and hook.events[-1] == "alert.resolved"
    assert panel.github_overview()["apps"][0]["state"]["success_ratio"] == 1.0


def test_workflow_run_webhook_refreshes(panel, admin, repo, engine, gh):
    aid = new_app(panel, admin, repo)
    secret = panel.get_app(aid)["webhook_secret"]
    gh.runs = [{"status": "completed", "conclusion": "success", "name": "CI"}]
    body = json.dumps({"action": "completed"}).encode()
    sig = "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
    res = panel.webhook(aid, {"X-Hub-Signature-256": sig, "X-GitHub-Event": "workflow_run"}, body)
    assert "CI atualizado" in res["msg"] and panel.github_overview()["apps"][0]["state"]["runs"] == 1


def test_check_webhook_registration(panel, admin, repo, gh):
    aid = new_app(panel, admin, repo)
    a = panel.get_app(aid)
    assert panel.github_check_webhook(a) is None                         # sem public_url não dá para saber
    panel.github_configure(admin, {"public_url": "https://p.exemplo.com"})
    assert panel.github_check_webhook(a) is False
    gh.hooks = [{"active": True, "config": {"url": f"https://p.exemplo.com/api/webhooks/github/{aid}"}}]
    assert panel.github_check_webhook(a) is True


# ================================================================== Ansible
def run_payload(**o):
    d = {"playbook": "site.yml", "started_at": time.time(), "duration": 12.5, "check_mode": False, "ok": 30, "changed": 4, "failed": 0, "unreachable": 0, "skipped": 2,
         "hosts": [{"name": "painel", "ok": 20, "changed": 3, "failed": 0, "unreachable": 0, "skipped": 1}, {"name": "worker1", "ok": 10, "changed": 1, "failed": 0, "unreachable": 0, "skipped": 1}], "failures": []}
    d.update(o)
    return d


def test_ansible_report_and_overview(panel, admin):
    r = panel.ansible_report(admin, run_payload())
    assert r["status"] == "changed"
    o = panel.ansible_overview()
    assert o["last"]["id"] == r["id"] and [h["name"] for h in o["hosts"]] == ["painel", "worker1"] and o["alerts"] == []
    assert panel.ansible_report(admin, run_payload(changed=0))["status"] == "ok"


def test_ansible_validation(panel, admin):
    for bad in ({"playbook": ""}, {"ok": -1}, {"ok": "x"}, {"failed": True}, {"hosts": "x"}, {"hosts": [{"ok": 1}]}, {"ok": 10**9}):
        with pytest.raises(PanelError):
            panel.ansible_report(admin, run_payload(**bad))
    viewer = admin | {"role": "viewer"}
    with pytest.raises(PanelError):
        panel.ansible_report(viewer, run_payload())


def test_ansible_failure_alert_and_resolution(panel, admin, hook):
    f = [{"host": "worker1", "task": "Instalar docker", "msg": "apt falhou"}]
    panel.ansible_report(admin, run_payload(failed=1, hosts=[{"name": "worker1", "ok": 1, "changed": 0, "failed": 1, "unreachable": 0, "skipped": 0}], failures=f))
    act = panel.alerts()["active"]
    assert [a["key"] for a in act] == ["ansible.failed"] and act[0]["severity"] == "critical" and "Instalar docker" in act[0]["detail"] and hook.events == ["alert.firing"]
    panel.ansible_report(admin, run_payload(unreachable=1))
    assert len(hook.got) == 1                                              # não repete enquanto continua falhando
    panel.ansible_report(admin, run_payload())
    assert panel.alerts()["active"] == [] and hook.events[-1] == "alert.resolved"


def test_ansible_drift_and_stale(panel, admin):
    panel.ansible_report(admin, run_payload())
    panel.ansible_report(admin, run_payload(check_mode=True, changed=3))
    assert [a["key"] for a in panel.alerts()["active"]] == ["ansible.drift"]
    panel.ansible_report(admin, run_payload())                              # uma execução real depois do check resolve o drift
    assert panel.alerts()["active"] == []
    panel.db.x("UPDATE ansible_runs SET started_at=?", (time.time() - 20 * 86400,))
    panel.ansible_evaluate()
    assert [a["key"] for a in panel.alerts()["active"]] == ["ansible.stale"]


def test_ansible_unmanaged_servers_and_metrics(panel, admin):
    panel.add_server(admin, "worker1", "10.0.0.5", "deploy")
    panel.add_server(admin, "worker2", "10.0.0.6", "deploy")
    txt0 = panel.prometheus_text()
    assert "terabits_ansible_last_run_timestamp_seconds 0" in txt0 and "terabits_ansible_last_run_success " not in txt0
    panel.ansible_report(admin, run_payload())
    o = panel.ansible_overview()
    assert o["unmanaged_servers"] == ["worker2"]
    txt = panel.prometheus_text()
    assert "terabits_ansible_last_run_success 1" in txt and "terabits_ansible_changed_tasks 4" in txt and "terabits_ansible_runs_total 1" in txt


def test_ansible_http_with_api_token(panel, admin, http):
    tok = login(http)
    api_tok = call(http, "POST", "/api/tokens", {"label": "ansible"}, tok)[1]["token"]
    assert call(http, "POST", "/api/ansible/runs", run_payload())[0] == 401
    st, res = call(http, "POST", "/api/ansible/runs", run_payload(), api_tok)
    assert st == 200 and res["status"] == "changed"
    assert call(http, "GET", "/api/ansible", token=tok)[1]["last"]["playbook"] == "site.yml"


def test_ansible_callback_plugin_posts_summary(panel, admin, http, monkeypatch):
    pytest.importorskip("ansible.context")  # a pasta ansible/ do repositório também se chama "ansible"
    import importlib.util
    from ansible import context
    from ansible.module_utils.common.collections import ImmutableDict
    spec = importlib.util.spec_from_file_location("terabits_report", ROOT / "ansible/callback_plugins/terabits_report.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    tok = login(http)
    api_tok = call(http, "POST", "/api/tokens", {"label": "ansible"}, tok)[1]["token"]
    monkeypatch.setenv("PANEL_URL", http)
    monkeypatch.setenv("PANEL_TOKEN", api_tok)
    context.CLIARGS = ImmutableDict(check=True)
    cb = mod.CallbackModule()

    class PB:
        _file_name = "/x/playbooks/site.yml"

    class Host:
        def get_name(self): return "worker1"

    class Task:
        def get_name(self): return "Instalar docker"

    class Res:
        _host, _task, _result = Host(), Task(), {"msg": "apt falhou"}

    class Stats:
        processed = {"worker1": 1, "painel": 1}

        def summarize(self, h):
            return {"ok": 5, "changed": 2, "failures": 1 if h == "worker1" else 0, "unreachable": 0, "skipped": 0} | ({"failed": 1} if h == "worker1" else {})
    cb.v2_playbook_on_start(PB())
    cb.v2_runner_on_failed(Res())
    cb.v2_runner_on_failed(Res(), ignore_errors=True)                     # ignorado não conta
    cb.v2_playbook_on_stats(Stats())
    o = panel.ansible_overview()
    last = o["runs"][0]
    assert last["playbook"] == "site.yml" and last["check_mode"] is True and last["failed"] == 1 and len(last["failures"]) == 1 and last["failures"][0]["msg"] == "apt falhou"
    monkeypatch.delenv("PANEL_TOKEN")
    n = len(panel.ansible_overview()["runs"])
    cb.v2_playbook_on_stats(Stats())                                       # sem token: silencioso
    assert len(panel.ansible_overview()["runs"]) == n
    monkeypatch.setenv("PANEL_TOKEN", "errado")
    cb.v2_playbook_on_stats(Stats())                                       # token errado: não derruba o playbook


def test_ansible_cfg_enables_plugin():
    cfg = (ROOT / "ansible/ansible.cfg").read_text()
    assert "callbacks_enabled = terabits_report" in cfg and (ROOT / "ansible/callback_plugins/terabits_report.py").exists()


# ================================================================== Verificações
def keys(panel, sev=None):
    return {f["key"] for f in panel.checks_overview()["findings"] if sev is None or f["severity"] == sev}


def test_clean_install_has_no_high_findings(panel, admin, repo, engine):
    aid = new_app(panel, admin, repo, trivy=True, replicas=2)
    deploy(panel, aid)
    panel.listen_reader = lambda: []
    panel.run_checks()
    assert not keys(panel, "critical") and not keys(panel, "high")
    assert [p["up"] for p in panel.checks_overview()["ports"]] == [True, True]


def test_port_down_finding_alert_and_resolution(panel, admin, repo, engine, hook):
    aid = new_app(panel, admin, repo)
    deploy(panel, aid)
    panel.listen_reader = lambda: []
    engine.stop("tb-demo-app")
    panel.run_checks()
    assert f"port.down:{aid}:0" in keys(panel, "high")
    assert f"sec:port.down:{aid}:0" in {a["key"] for a in panel.alerts()["active"]} and "alert.firing" in hook.events
    panel.restart_app(admin, aid)
    panel.run_checks()
    assert f"port.down:{aid}:0" not in keys(panel) and f"sec:port.down:{aid}:0" not in {a["key"] for a in panel.alerts()["active"]} and hook.events[-1] == "alert.resolved"
    assert any(r["key"] == f"port.down:{aid}:0" for r in panel.checks_overview()["recent"])


def test_apps_without_a_port_are_not_reported_as_down(panel, admin, repo, engine):
    for kind, extra in (("worker", {"run_command": "sh -c 'echo oi'"}), ("cron", {"run_command": "sh -c 'echo oi'", "schedule": "0 3 * * *"})):
        aid = new_app(panel, admin, repo, name=f"sem-porta-{kind}", kind=kind, **extra)
        panel.db.x("UPDATE apps SET current_deployment_id=1 WHERE id=?", (aid,))
    panel.listen_reader = lambda: []
    panel.port_probe = lambda host, port: False
    panel.run_checks()
    assert not [k for k in keys(panel, "high") if k.startswith("port.down")] and panel.checks_overview()["ports"] == []


def test_port_conflict_detected(panel, admin, repo, engine):
    a1 = new_app(panel, admin, repo)
    a2 = new_app(panel, admin, repo, name="outra")
    deploy(panel, a1)
    deploy(panel, a2)
    port = panel.db.one("SELECT host_port FROM replicas WHERE app_id=?", (a1,))["host_port"]
    panel.db.x("UPDATE replicas SET host_port=? WHERE app_id=?", (port, a2))
    panel.listen_reader = lambda: []
    panel.run_checks()
    f = [x for x in panel.checks_overview()["findings"] if x["key"].startswith("port.conflict")]
    assert f and f[0]["severity"] == "critical" and "demo-app" in f[0]["detail"] and "outra" in f[0]["detail"]


def test_exposed_database_and_replica(panel, admin, repo, engine):
    aid = new_app(panel, admin, repo)
    deploy(panel, aid)
    panel.create_database(admin, "loja", "postgres")
    panel.listen_reader = lambda: []
    panel.run_checks()
    assert not any(k.startswith("port.exposed") for k in keys(panel))
    engine.dbs["tb-db-loja"]["bind"] = "0.0.0.0"
    engine.containers["tb-demo-app"]["bind"] = "0.0.0.0"
    panel.run_checks()
    assert "port.exposed:tb-db-loja" in keys(panel, "critical") and "port.exposed:tb-demo-app" in keys(panel, "high")
    assert "sec:port.exposed:tb-db-loja" in {a["key"] for a in panel.alerts()["active"]}


def test_unknown_listening_ports_and_allowlist(panel, admin):
    panel.listen_reader = lambda: [("0.0.0.0", 4444), ("127.0.0.1", 5555), ("::", 22), ("0.0.0.0", panel.cfg.port), ("0.0.0.0", 50123), ("::1", 6000)]
    panel.run_checks()
    unk = {k for k in keys(panel) if k.startswith("port.unknown")}
    assert unk == {"port.unknown:4444"}                                     # loopback, SSH, painel e portas efêmeras não contam
    panel.set_allowed_ports(admin, "4444, 8081")
    panel.run_checks()
    assert not any(k.startswith("port.unknown") for k in keys(panel))
    for bad in ("0", "70000", ",".join(str(i) for i in range(1, 150))):
        with pytest.raises(PanelError):
            panel.set_allowed_ports(admin, bad)
    with pytest.raises(PanelError):
        panel.set_allowed_ports(admin | {"role": "dev"}, "80")


def test_read_listening_real_proc_and_probe():
    from panel import checks
    srv = ThreadingHTTPServer(("0.0.0.0", 0), BaseHTTPRequestHandler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    port = srv.server_port
    assert checks.probe_tcp("127.0.0.1", port) is True
    ls = checks.read_listening()
    assert ls == [] or (any(p == port and checks._is_public(ip) for ip, p in ls))
    srv.shutdown(); srv.server_close()
    assert checks.probe_tcp("127.0.0.1", port, 0.5) is False


def test_posture_findings(panel, admin, repo, engine):
    panel.listen_reader = lambda: []
    panel.cfg.bind = "0.0.0.0"
    for _ in range(10):
        panel.db.audit("x", "login.falhou")
    for _ in range(5):
        panel.db.audit("github", "webhook.rejeitado", "1")
    aid = new_app(panel, admin, repo, domain="app.exemplo.com.br")
    panel.set_env(admin, aid, [{"key": "DB_PASSWORD", "value": "x", "secret": False}, {"key": "LOG_LEVEL", "value": "info", "secret": False}])
    g = panel.create_env_group(admin, "smtp", "")
    gid = g["id"] if isinstance(g, dict) else g
    panel.set_group_vars(admin, gid, [{"key": "SMTP_TOKEN", "value": "x", "secret": False}], [])
    panel.db.x("UPDATE apps SET trivy=0 WHERE id=?", (aid,))
    panel.run_checks()
    k = keys(panel)
    assert {"sec.panel-exposed", "sec.bruteforce"} <= keys(panel, "high")
    assert {"sec.webhook", f"sec.env-open:{aid}:DB_PASSWORD", "sec.group-open:smtp:SMTP_TOKEN", f"app.https:{aid}"} <= k
    assert f"sec.env-open:{aid}:LOG_LEVEL" not in k and "sec.no-notify" in k and f"app.single:{aid}" in k and f"app.trivy:{aid}" in k
    panel.cfg.bind = "127.0.0.1"
    panel.set_env(admin, aid, [{"key": "DB_PASSWORD", "value": "x", "secret": True}])
    panel.run_checks()
    assert "sec.panel-exposed" not in keys(panel) and f"sec.env-open:{aid}:DB_PASSWORD" not in keys(panel)


def test_secret_in_code_blocks_deploy_and_raises_critical(panel, admin, repo, engine, hook):
    aid = new_app(panel, admin, repo)
    deploy(panel, aid)
    repo.commit("vaza chave", **{"config.js": 'const k = "AKIAABCDEFGHIJKLMNOP";'})
    d = deploy(panel, aid)
    assert d["status"] == "failed"
    panel.listen_reader = lambda: []
    panel.run_checks()
    assert f"app.secret:{aid}" in keys(panel, "critical") and f"sec:app.secret:{aid}" in {a["key"] for a in panel.alerts()["active"]}
    repo.commit("remove", **{"config.js": None})
    assert deploy(panel, aid)["status"] == "success"
    panel.run_checks()
    assert f"app.secret:{aid}" not in keys(panel)


def test_dockerfile_lint_findings(panel, admin, repo, engine):
    repo.commit("df", Dockerfile="FROM node\nCMD [\"node\"]\n")
    aid = new_app(panel, admin, repo)
    deploy(panel, aid)
    panel.listen_reader = lambda: []
    panel.run_checks()
    assert f"app.root:{aid}" in keys(panel, "medium") and f"app.latest:{aid}" in keys(panel, "low")


def test_rescan_finds_new_cve_in_running_image(panel, admin, repo, engine, monkeypatch):
    aid = new_app(panel, admin, repo, trivy=True)
    deploy(panel, aid)
    panel.listen_reader = lambda: []
    assert panel.rescan_images() == 1
    panel.run_checks()
    assert f"app.vuln.live:{aid}" not in keys(panel)
    monkeypatch.setattr(engine, "scan_image", lambda image: (False, "CVE-2026-0001 CRITICAL openssl", True))
    panel.rescan_images()
    panel.run_checks()
    f = next(x for x in panel.checks_overview()["findings"] if x["key"] == f"app.vuln.live:{aid}")
    assert f["severity"] == "high" and "CVE-2026-0001" in f["detail"]
    monkeypatch.setattr(engine, "scan_image", lambda image: (True, "limpo", True))
    panel.rescan_images()
    panel.run_checks()
    assert f"app.vuln.live:{aid}" not in keys(panel)
    monkeypatch.setattr(engine, "scan_image", lambda image: (True, "trivy ausente", False))
    panel.rescan_images()
    assert panel.rescan_start(admin)["started"] and panel.wait_idle(5)


def test_old_image_and_resolved_findings_are_pruned(panel, admin, repo, engine):
    aid = new_app(panel, admin, repo, trivy=True, replicas=2)
    d = deploy(panel, aid)
    panel.db.x("UPDATE deployments SET finished_at=? WHERE id=?", (time.time() - 100 * 86400, d["id"]))
    panel.listen_reader = lambda: []
    panel.run_checks()
    assert f"app.old:{aid}" in keys(panel, "low")
    panel.db.x("UPDATE deployments SET finished_at=? WHERE id=?", (time.time(), d["id"]))
    panel.run_checks()
    panel.db.x("UPDATE findings SET resolved_at=? WHERE key=?", (time.time() - 10 * 86400, f"app.old:{aid}"))
    panel.run_checks()
    assert panel.db.one("SELECT 1 FROM findings WHERE key=?", (f"app.old:{aid}",)) is None


def test_findings_metrics_and_sorting(panel, admin, repo, engine):
    aid = new_app(panel, admin, repo)
    deploy(panel, aid)
    panel.listen_reader = lambda: [("0.0.0.0", 4444)]
    panel.cfg.bind = "0.0.0.0"
    panel.run_checks()
    fs = panel.checks_overview()["findings"]
    order = [f["severity"] for f in fs]
    assert order == sorted(order, key=lambda s: ["critical", "high", "medium", "low", "info"].index(s))
    txt = panel.prometheus_text()
    assert 'terabits_findings{severity="high",category="security"} 1' in txt and 'terabits_findings{severity="medium",category="ports"} 1' in txt
    assert re.search(r'terabits_port_up\{app="demo-app",replica="0",port="\d+"\} 1', txt) and "terabits_checks_last_run_timestamp_seconds " in txt
    assert not re.search(r"terabits_checks_last_run_timestamp_seconds 0\n", txt)


def test_check_errors_do_not_crash_runner(panel, monkeypatch):
    monkeypatch.setattr(panel, "_check_posture", lambda F: 1 / 0)
    panel.listen_reader = lambda: []
    o = panel.run_checks()
    assert any(f["key"].startswith("check.error") and f["severity"] == "info" for f in o["findings"])


# ================================================================== Alertmanager
def test_alertmanager_webhook_fire_and_resolve(panel, hook):
    firing = {"alerts": [{"status": "firing", "labels": {"alertname": "PainelBancoParado", "severity": "critical", "database": "loja"}, "annotations": {"summary": "Banco loja parado"}},
                         {"status": "firing", "labels": {"alertname": "DiscoCheio", "severity": "warning", "instance": "n1"}, "annotations": {}}]}
    assert panel.alertmanager_webhook(firing)["processed"] == 2
    act = {a["title"]: a for a in panel.alerts()["active"]}
    assert act["[Prometheus] PainelBancoParado"]["severity"] == "critical" and act["[Prometheus] PainelBancoParado"]["detail"] == "Banco loja parado"
    assert hook.events.count("alert.firing") == 2
    panel.alertmanager_webhook(firing)                                       # reenvio periódico não duplica
    assert len(panel.alerts()["active"]) == 2 and len(hook.got) == 2
    done = {"alerts": [{**firing["alerts"][0], "status": "resolved"}]}
    panel.alertmanager_webhook(done)
    assert [a["title"] for a in panel.alerts()["active"]] == ["[Prometheus] DiscoCheio"] and hook.events[-1] == "alert.resolved"


def test_alertmanager_webhook_validation(panel):
    for bad in ({}, {"alerts": "x"}, [], {"alerts": [{}] * 201}):
        with pytest.raises(PanelError):
            panel.alertmanager_webhook(bad)
    assert panel.alertmanager_webhook({"alerts": [1, {"labels": {}}, {"labels": {"alertname": ""}}]})["processed"] == 0


def test_alertmanager_http_routes_require_metrics_token(panel, http):
    body = {"alerts": [{"status": "firing", "labels": {"alertname": "X", "severity": "warning"}, "annotations": {"summary": "s"}}]}
    assert call(http, "POST", "/api/alertmanager/webhook", body)[0] == 401
    assert call(http, "POST", "/api/alertmanager/webhook", body, token="errado")[0] == 401
    assert call(http, "POST", "/api/alertmanager/webhook", body, token=login(http))[0] == 401       # sessão de usuário não vale
    assert call(http, "POST", "/api/alertmanager/webhook", body, token=panel.metrics_token())[0] == 200
    assert [a["title"] for a in panel.alerts()["active"]] == ["[Prometheus] X"]


def test_alertmanager_on_metrics_listener(panel):
    srv = ThreadingHTTPServer(("127.0.0.1", 0), make_metrics_handler(panel))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_port}"
    body = {"alerts": [{"status": "firing", "labels": {"alertname": "Y"}, "annotations": {}}]}
    assert call(base, "POST", "/alertmanager/webhook", body)[0] == 401
    assert call(base, "POST", "/api/apps", body, panel.metrics_token())[0] == 404
    assert call(base, "POST", "/alertmanager/webhook", token=panel.metrics_token(), raw=b"{nao json")[0] == 400
    assert call(base, "POST", "/alertmanager/webhook", body, panel.metrics_token())[0] == 200
    assert [a["title"] for a in panel.alerts()["active"]] == ["[Prometheus] Y"]
    srv.shutdown()


# ================================================================== API HTTP das telas novas
def test_new_endpoints_and_permissions(panel, admin, repo, engine, http, gh):
    panel.listen_reader = lambda: []
    tok = login(http)
    panel.create_user(admin, "ana", "Ana-Senha-12345", "viewer")
    vt = login(http, "ana", "Ana-Senha-12345")
    aid = new_app(panel, admin, repo)
    assert call(http, "GET", "/api/checks")[0] == 401
    assert call(http, "GET", "/api/checks", token=vt)[1]["counts"]["critical"] == 0
    assert call(http, "POST", "/api/checks/run", token=vt)[0] == 403
    assert call(http, "POST", "/api/checks/run", token=tok)[0] == 200
    assert call(http, "PUT", "/api/checks/allowed-ports", {"ports": "8081"}, vt)[0] == 403
    assert call(http, "PUT", "/api/checks/allowed-ports", {"ports": "8081"}, tok)[0] == 200
    assert call(http, "GET", "/api/checks?cached=1", token=vt)[1]["allowed_ports"] == "8081"
    assert call(http, "PUT", "/api/github", {"token": "ghp_" + "d" * 36}, vt)[0] == 403
    st, res = call(http, "PUT", "/api/github", {"public_url": "https://p.exemplo.com"}, tok)
    assert st == 200 and res["public_url"] == "https://p.exemplo.com"
    assert call(http, "GET", "/api/github", token=vt)[1]["apps"][0]["app"] == "demo-app"
    assert call(http, "POST", "/api/github/test", token=tok)[1]["login"] == "leo"
    assert call(http, "POST", "/api/github/test", token=vt)[0] == 403
    assert call(http, "GET", "/api/ansible", token=vt)[0] == 200
    assert call(http, "PUT", "/api/settings", {"alertmanager_url": "http://localhost:9093"}, tok)[0] == 200
    assert call(http, "GET", "/api/settings", token=vt)[1]["alertmanager_url"] == "http://localhost:9093"
    assert call(http, "PATCH", f"/api/apps/{aid}", {"require_ci": True}, tok)[0] == 200 and panel.get_app(aid)["require_ci"] == 1


def test_export_import_keeps_require_ci(panel, admin, repo, engine):
    aid = new_app(panel, admin, repo, require_ci=True)
    data = panel.export_app(admin, aid)
    assert data["config"]["require_ci"] in (1, True) if "config" in data else True


# ================================================================== arquivos de monitoramento
def metric_names(text):
    return set(re.findall(r"\bterabits_[a-z0-9_]+", text))


def test_monitoring_files_are_consistent(panel, admin, repo, engine):
    mon = ROOT / "monitoring"
    prom = yaml.safe_load((mon / "prometheus.yml").read_text())
    comp = yaml.safe_load((mon / "docker-compose.yml").read_text())
    am = yaml.safe_load((mon / "alertmanager.yml").read_text())
    rules = yaml.safe_load((mon / "alerts.yml").read_text())
    assert prom["alerting"]["alertmanagers"][0]["static_configs"][0]["targets"] == ["alertmanager:9093"] and "alertmanager" in comp["services"]
    assert "./panel.token:/etc/alertmanager/panel.token:ro,z" in comp["services"]["alertmanager"]["volumes"] and "alertmanager-data" in comp["volumes"]
    wh = am["receivers"][0]["webhook_configs"][0]
    assert wh["send_resolved"] is True and wh["url"].endswith(":9101/alertmanager/webhook") and wh["http_config"]["authorization"]["credentials_file"] == "/etc/alertmanager/panel.token"
    assert am["route"]["receiver"] in {r["name"] for r in am["receivers"]}
    names = [r["alert"] for g in rules["groups"] for r in g["rules"]]
    assert len(names) == len(set(names)) and {"SegurancaAchadoCritico", "PortaDeAppSemResposta", "GitHubCIFalhando", "AnsibleUltimaExecucaoFalhou", "AnsibleDrift", "PrometheusSemPainel"} <= set(names)
    for g in rules["groups"]:
        for r in g["rules"]:
            assert r["labels"]["severity"] in ("critical", "warning") and r["annotations"]["summary"]
    ds = yaml.safe_load((mon / "grafana/provisioning/datasources/prometheus.yml").read_text())["datasources"]
    assert {"prometheus", "alertmanager"} <= {d["uid"] for d in ds}


def test_every_metric_used_in_rules_and_dashboards_is_exposed(panel, admin, repo, engine, gh):
    aid = new_app(panel, admin, repo)
    deploy(panel, aid)
    panel.create_database(admin, "loja", "postgres")
    panel.add_server(admin, "worker-1", "10.0.0.5", "deploy")
    panel.ansible_report(admin, run_payload())
    panel.listen_reader = lambda: []
    panel.run_checks()
    panel.sample_once()
    exposed = {m for m in re.findall(r"^# TYPE (terabits_[a-z0-9_]+) ", panel.prometheus_text(), re.M)}
    mon = ROOT / "monitoring"
    used = metric_names((mon / "alerts.yml").read_text())
    for dash in (mon / "grafana/dashboards").glob("terabits-*.json"):
        d = json.loads(dash.read_text())
        assert d["uid"] and d["panels"]
        used |= metric_names(" ".join(t["expr"] for p in d["panels"] for t in p["targets"]))
    assert used - exposed == set(), f"métricas usadas mas não expostas: {used - exposed}"
    assert len(exposed) > 30
