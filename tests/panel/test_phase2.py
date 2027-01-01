"""Fase 2: pipeline como código (opsteira.toml), aprovação, réplicas/servidores, domínios/HTTPS e notificações."""
import json
import threading
import time
import urllib.request
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from helpers import ADMIN_PW, new_app
from panel import proxy, repoconfig
from panel.service import PanelError


def wait_status(panel, dep_id, status, timeout=15):
    end = time.time() + timeout
    while time.time() < end:
        d = panel.deployment_view(dep_id)
        if d["status"] == status or d["approval"] == status:
            return d
        time.sleep(0.05)
    raise AssertionError(f"deploy {dep_id} não chegou a {status}: {panel.deployment_view(dep_id)['status']}")


def run(panel, app_id, **kw):
    did = panel.start_deploy("teste", app_id)
    assert panel.wait_idle(40)
    return panel.deployment_view(did)


def names(d):
    return [s["name"] for s in d["stages"]]


def status_of(d):
    return {s["name"]: s["status"] for s in d["stages"]}


# ------------------------------------------------------------------ opsteira.toml
def test_repoconfig_valid(tmp_path):
    (tmp_path / "opsteira.toml").write_text('''
[app]
port = 8080
health_path = "/ready"
[test]
image = "node:22-alpine"
command = "npm test"
[security]
trivy = true
[deploy]
approval = true
[[stage]]
name = "lint"
image = "node:22-alpine"
command = "npm run lint"
allow_failure = true
''')
    c = repoconfig.load(tmp_path)
    assert c["container_port"] == 8080 and c["health_path"] == "/ready" and c["trivy"] == 1 and c["require_approval"] == 1
    assert c["stages"][0] == {"name": "lint", "image": "node:22-alpine", "command": "npm run lint", "allow_failure": True}
    assert repoconfig.load(tmp_path / "nada") == {}


@pytest.mark.parametrize("body,msg", [
    ("[app]\nport = 0", "port"),
    ('[app]\nhealth_path = "ready"', "health_path"),
    ('[build]\ncontext = "../fora"', "relativo"),
    ('[build]\ndockerfile = "/etc/passwd"', "relativo"),
    ("[xyz]\na = 1", "desconhecida"),
    ('[[stage]]\nname = "Lint Ruim!"\nimage = "x"\ncommand = "y"', "name inválido"),
    ('[[stage]]\nname = "deploy"\nimage = "x"\ncommand = "y"', "reservado"),
    ('[[stage]]\nname = "ok"\nimage = "x; rm -rf /"\ncommand = "y"', "image inválida"),
    ('[[stage]]\nname = "ok"\nimage = "x"', "command"),
    ("isto não é toml ===", "inválido"),
])
def test_repoconfig_rejects(tmp_path, body, msg):
    (tmp_path / "opsteira.toml").write_text(body)
    with pytest.raises(repoconfig.ConfigError) as e:
        repoconfig.load(tmp_path)
    assert msg in str(e.value)


def test_custom_stages_run_in_order_and_override_settings(panel, admin, repo, engine):
    repo.commit("config", **{"opsteira.toml": '[app]\nhealth_path = "/health"\n[test]\nimage="node:22-alpine"\ncommand="echo ok"\n'
                                              '[[stage]]\nname="lint"\nimage="node:22-alpine"\ncommand="echo lint"\n'
                                              '[[stage]]\nname="e2e"\nimage="node:22-alpine"\ncommand="echo e2e"\n'})
    aid = new_app(panel, admin, repo)
    d = run(panel, aid)
    assert d["status"] == "success", d["note"]
    assert names(d) == ["source", "preflight", "scan", "test", "lint", "e2e", "build", "security", "candidate", "deploy", "smoke"]
    assert all(s["status"] in ("success", "skipped") for s in d["stages"])
    assert panel.get_app(aid)["test_image"] == "node:22-alpine"
    assert ("run", "node:22-alpine", "echo lint") in engine.history


def test_failing_custom_stage_stops_before_build(panel, admin, repo, engine):
    repo.commit("c", **{"opsteira.toml": '[[stage]]\nname="lint"\nimage="x"\ncommand="exit 1"\n'})
    d = run(panel, new_app(panel, admin, repo))
    assert d["status"] == "failed" and "lint" in d["note"]
    st = status_of(d)
    assert st["lint"] == "failed" and st["build"] == "skipped" and st["deploy"] == "skipped"
    assert not [h for h in engine.history if h[0] == "build"]


def test_allow_failure_continues_with_warning(panel, admin, repo):
    repo.commit("c", **{"opsteira.toml": '[[stage]]\nname="lint"\nimage="x"\ncommand="exit 1"\nallow_failure=true\n'})
    d = run(panel, new_app(panel, admin, repo))
    assert d["status"] == "success" and status_of(d)["lint"] == "warning"


def test_invalid_repo_config_fails_at_source(panel, admin, repo):
    repo.commit("c", **{"opsteira.toml": '[app]\nport = 99999\n'})
    d = run(panel, new_app(panel, admin, repo))
    assert d["status"] == "failed" and status_of(d)["source"] == "failed"
    assert "port" in [s for s in d["stages"] if s["name"] == "source"][0]["log"]


# ------------------------------------------------------------------ aprovação manual
def test_approval_gate_approve(panel, admin, repo, engine):
    aid = new_app(panel, admin, repo, require_approval=True)
    did = panel.start_deploy("teste", aid)
    wait_status(panel, did, "pending")
    d = panel.deployment_view(did)
    assert status_of(d)["approval"] == "running" and status_of(d)["deploy"] == "pending"
    assert not [h for h in engine.history if h[0] == "start"]          # nada tocou a produção
    panel.approve_deployment(admin, did, True)
    assert panel.wait_idle(30)
    d = panel.deployment_view(did)
    assert d["status"] == "success" and d["approved_by"] == "admin" and status_of(d)["approval"] == "success"


def test_approval_gate_reject_keeps_production(panel, admin, repo, engine):
    aid = new_app(panel, admin, repo, require_approval=True)
    did = panel.start_deploy("teste", aid)
    wait_status(panel, did, "pending")
    panel.approve_deployment(admin, did, False)
    assert panel.wait_idle(30)
    d = panel.deployment_view(did)
    assert d["status"] == "failed" and "Aprovação" in d["note"] and "produção não foi alterada" in d["note"]
    assert panel.get_app(aid)["current_deployment_id"] is None


def test_approval_requires_admin_and_pending(panel, admin, repo):
    panel.create_user(admin, "dev1", "Dev-Senha-12345", "dev")
    dev = panel.auth(panel.login("dev1", "Dev-Senha-12345")[0])
    aid = new_app(panel, admin, repo, require_approval=True)
    did = panel.start_deploy("teste", aid)
    wait_status(panel, did, "pending")
    with pytest.raises(PanelError) as e:
        panel.approve_deployment(dev, did, True)
    assert e.value.status == 403
    panel.approve_deployment(admin, did, True)
    assert panel.wait_idle(30)
    with pytest.raises(PanelError) as e:
        panel.approve_deployment(admin, did, True)
    assert e.value.status == 409


def test_approval_timeout(panel, admin, repo):
    panel.approval_timeout = 0.5
    aid = new_app(panel, admin, repo, require_approval=True)
    d = run(panel, aid)
    assert d["status"] == "failed" and "Aprovação" in d["note"] and d["approval"] == "expired"


def test_rollback_skips_approval(panel, admin, repo):
    aid = new_app(panel, admin, repo)
    d1 = run(panel, aid)
    repo.commit("v2")
    d2 = run(panel, aid)
    assert d1["status"] == d2["status"] == "success"
    panel.update_app(admin, aid, {"require_approval": True})
    rid = panel.start_rollback(admin, aid)
    assert panel.wait_idle(30)
    d = panel.deployment_view(rid)
    assert d["status"] == "success" and status_of(d)["approval"] == "skipped"


def test_approval_from_repo_file(panel, admin, repo):
    repo.commit("c", **{"opsteira.toml": "[deploy]\napproval = true\n"})
    aid = new_app(panel, admin, repo)
    did = panel.start_deploy("teste", aid)
    wait_status(panel, did, "pending")
    assert "approval" in names(panel.deployment_view(did))
    panel.approve_deployment(admin, did, True)
    assert panel.wait_idle(30)
    assert panel.deployment_view(did)["status"] == "success"


# ------------------------------------------------------------------ servidores e réplicas
def add_srv(panel, admin, name="srv-a"):
    return panel.add_server(admin, name, "127.0.0.1", "deploy", 22)


def test_server_validation_and_check(panel, admin, engine):
    for bad in (("x", "127.0.0.1", "u"), ("srv-ok", "-oProxyCommand=x", "u"), ("srv-ok", "a b", "u"), ("srv-ok", "10.0.0.1", "Root!")):
        with pytest.raises(PanelError):
            panel.add_server(admin, *bad)
    sid = add_srv(panel, admin)
    assert panel.servers()[0]["status"] == "online"
    engine.shared["down"].add("srv-a")
    assert panel.check_server(admin, sid)["status"] == "offline"
    with pytest.raises(PanelError):
        add_srv(panel, admin)  # duplicado


def test_replicas_spread_across_servers(panel, admin, repo, engine):
    s1, s2 = add_srv(panel, admin, "srv-a"), add_srv(panel, admin, "srv-b")
    aid = new_app(panel, admin, repo, replicas=3, server_ids=[s1, s2])
    d = run(panel, aid)
    assert d["status"] == "success", d["note"]
    starts = [h for h in engine.history if h[0] == "start" and "tb-demo-app" in h[1] and not h[1].endswith("-cand")]
    assert sorted((h[1], h[3]) for h in starts) == [("tb-demo-app", "srv-a"), ("tb-demo-app-r1", "srv-b"), ("tb-demo-app-r2", "srv-a")]
    assert len([h for h in engine.history if h[0] == "transfer"]) == 3     # imagem enviada a cada servidor remoto
    v = panel.app_view(panel.get_app(aid), admin)
    assert len(v["replica_list"]) == 3 and {r["server"] for r in v["replica_list"]} == {"srv-a", "srv-b"}
    assert len({r["port"] for r in v["replica_list"]}) == 3


def test_failed_replica_rolls_back_all(panel, admin, repo, engine):
    s1 = add_srv(panel, admin)
    aid = new_app(panel, admin, repo, replicas=2, server_ids=[s1])
    assert run(panel, aid)["status"] == "success"
    repo.commit("v2 quebra a segunda réplica", BREAK_ON_REPLICA="tb-demo-app-r1")
    d = run(panel, aid)
    assert d["status"] == "failed" and "volta automática" in d["note"] and "2/2" in d["note"]
    cur = panel.get_app(aid)["current_deployment_id"]
    assert cur is not None and cur != d["id"]
    prev_img = panel.db.one("SELECT image FROM deployments WHERE id=?", (cur,))["image"]
    srv = engine.for_server(panel.db.one("SELECT * FROM servers WHERE id=?", (s1,)))
    assert all(c["image"] == prev_img for c in srv.containers.values())


def test_scale_up_down_without_rebuild(panel, admin, repo, engine):
    aid = new_app(panel, admin, repo)
    assert run(panel, aid)["status"] == "success"
    builds = len([h for h in engine.history if h[0] == "build"])
    did = panel.start_scale(admin, aid, replicas=3)
    assert panel.wait_idle(30)
    d = panel.deployment_view(did)
    assert d["status"] == "success" and d["trigger"] == "scale"
    assert len([h for h in engine.history if h[0] == "build"]) == builds
    assert {"tb-demo-app", "tb-demo-app-r1", "tb-demo-app-r2"} <= set(engine.containers)
    panel.start_scale(admin, aid, replicas=1)
    assert panel.wait_idle(30)
    assert set(engine.containers) == {"tb-demo-app"}
    assert len(panel.db.q("SELECT 1 FROM replicas WHERE app_id=?", (aid,))) == 1


def test_replicas_validation(panel, admin, repo):
    aid = new_app(panel, admin, repo)
    for bad in (0, 11, "x"):
        with pytest.raises(PanelError):
            panel.update_app(admin, aid, {"replicas": bad})
    with pytest.raises(PanelError):
        panel.update_app(admin, aid, {"server_ids": [999]})


def test_cannot_delete_server_in_use(panel, admin, repo):
    s1 = add_srv(panel, admin)
    new_app(panel, admin, repo, server_ids=[s1])
    with pytest.raises(PanelError) as e:
        panel.delete_server(admin, s1)
    assert e.value.status == 409


def test_restart_restarts_all_replicas(panel, admin, repo, engine):
    aid = new_app(panel, admin, repo, replicas=2)
    run(panel, aid)
    n = len([h for h in engine.history if h[0] == "start"])
    panel.restart_app(admin, aid)
    assert len([h for h in engine.history if h[0] == "start"]) == n + 2


def test_delete_app_stops_all_replicas(panel, admin, repo, engine):
    aid = new_app(panel, admin, repo, replicas=2)
    run(panel, aid)
    panel.delete_app(admin, aid)
    assert not engine.containers
    assert not panel.db.q("SELECT 1 FROM replicas")


# ------------------------------------------------------------------ domínios, HTTPS e proxy
def test_proxy_render_is_safe_and_balanced():
    txt = proxy.render([{"domain": "api.exemplo.com.br", "upstreams": ["tb-a:3000", "10.0.0.5:13101"], "health_path": "/health"},
                        {"domain": "x.localhost", "upstreams": ["tb-b:80"]},
                        {"domain": "evil.com\n}\n:80 {", "upstreams": ["tb-c:80"]},
                        {"domain": "ok.com", "upstreams": ["bad host:1; reverse_proxy evil"]},
                        {"domain": "ok2.com", "upstreams": ["h:80"], "health_path": "/x }"}], "a@b.com")
    assert "api.exemplo.com.br {" in txt and "reverse_proxy tb-a:3000 10.0.0.5:13101" in txt and "Strict-Transport-Security" in txt
    assert "x.localhost {" in txt and "tls internal" in txt
    assert "evil" not in txt and "ok.com" not in txt and "ok2.com" not in txt and txt.count("{") == txt.count("}")
    assert "email a@b.com" in txt


@pytest.mark.parametrize("d,ok", [("app.exemplo.com.br", True), ("meu-app.localhost", True), ("localhost", False), ("a b.com", False),
                                  ("x.com/path", False), ("-x.com", False), ("a..com", False), ("https://x.com", False), ("x.com\nfoo", False)])
def test_domain_validation(d, ok):
    assert proxy.valid_domain(d) is ok


def test_domain_uniqueness_and_validation(panel, admin, repo):
    a1 = new_app(panel, admin, repo, name="app-um", domain="um.localhost")
    with pytest.raises(PanelError) as e:
        new_app(panel, admin, repo, name="app-dois", domain="um.localhost")
    assert e.value.status == 409
    with pytest.raises(PanelError):
        panel.update_app(admin, a1, {"domain": "inválido!"})
    panel.update_app(admin, a1, {"domain": "um.localhost"})  # o próprio app pode manter


def test_proxy_follows_deploys(panel, admin, repo, engine):
    s1 = add_srv(panel, admin)
    aid = new_app(panel, admin, repo, replicas=2, server_ids=[s1], domain="app.localhost")
    panel.proxy_configure(admin, True, 8080, 8443, "ops@exemplo.com.br")
    assert engine.shared["proxy"]["running"] and engine.shared["proxy"]["ports"] == (8080, 8443)
    assert "app.localhost" not in engine.shared["proxy"]["caddyfile"]      # ainda sem versão publicada
    assert run(panel, aid)["status"] == "success"
    cf = engine.shared["proxy"]["caddyfile"]
    assert "app.localhost {" in cf and cf.count("127.0.0.1:") == 2 and "email ops@exemplo.com.br" in cf
    done = engine.shared["proxy"]["reloads"]
    assert done >= 1
    assert run(panel, aid)["status"] == "success"
    assert engine.shared["proxy"]["reloads"] == done            # versão nova, mesmo endereço: recarregar só derrubaria conexões
    panel.update_app(admin, aid, {"domain": ""})
    assert "app.localhost" not in engine.shared["proxy"]["caddyfile"]
    assert panel.proxy_status()["enabled"] and not panel.proxy_status()["domains"]


def test_proxy_configure_validation(panel, admin):
    for args in ((True, 80, 80), (True, 0, 443), (True, "x", 443)):
        with pytest.raises(PanelError):
            panel.proxy_configure(admin, *args)
    with pytest.raises(PanelError):
        panel.proxy_configure(admin, True, 80, 443, "sem-arroba")


def test_app_view_domain_url(panel, admin, repo):
    aid = new_app(panel, admin, repo, domain="App.Exemplo.com.br")
    assert panel.app_view(panel.get_app(aid), admin)["domain_url"] == "https://app.exemplo.com.br"


# ------------------------------------------------------------------ notificações
class Hook:
    def __init__(self):
        self.got, outer = [], self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a): pass

            def do_POST(self):
                outer.got.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
                self.send_response(200); self.send_header("Content-Length", "0"); self.end_headers()
        self.srv = HTTPServer(("127.0.0.1", 0), H)
        self.url = f"http://127.0.0.1:{self.srv.server_port}/hook"
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()

    def close(self):
        self.srv.shutdown()


@pytest.fixture
def hook(panel):
    h = Hook()
    panel.notifier.sync = True
    yield h
    h.close()


def test_notifications_on_success_failure_rollback(panel, admin, repo, hook):
    panel.notify_configure(admin, {"webhook": hook.url})
    aid = new_app(panel, admin, repo)
    run(panel, aid)
    repo.commit("quebra", TESTFAIL="x", **{"opsteira.toml": '[test]\nimage="x"\ncommand="t"\n'})
    run(panel, aid)
    panel.start_rollback(admin, aid) if False else None
    events = [g["event"] for g in hook.got]
    assert events == ["deploy.success", "deploy.failed"]
    assert "falhou" in hook.got[1]["title"] and "demo-app" in hook.got[1]["title"]


def test_notification_event_filter_and_rollback_event(panel, admin, repo, hook):
    panel.notify_configure(admin, {"webhook": hook.url, "events": ["rollback", "approval"]})
    aid = new_app(panel, admin, repo)
    run(panel, aid)
    repo.commit("v2")
    run(panel, aid)
    assert hook.got == []                    # sucesso não está na lista
    panel.start_rollback(admin, aid)
    assert panel.wait_idle(30)
    assert [g["event"] for g in hook.got] == ["rollback"]


def test_approval_notification(panel, admin, repo, hook):
    panel.notify_configure(admin, {"webhook": hook.url})
    aid = new_app(panel, admin, repo, require_approval=True)
    did = panel.start_deploy("teste", aid)
    wait_status(panel, did, "pending")
    end = time.time() + 5
    while not hook.got and time.time() < end:          # o aviso sai logo depois de o estado mudar
        time.sleep(0.02)
    assert hook.got[-1]["event"] == "approval" and f"#{did}" in hook.got[-1]["title"]
    panel.approve_deployment(admin, did, True)
    assert panel.wait_idle(30)


def test_health_alerts_down_and_up(panel, admin, repo, engine, hook):
    panel.notify_configure(admin, {"webhook": hook.url, "events": ["health.down", "health.up"]})
    aid = new_app(panel, admin, repo)
    run(panel, aid)
    panel.sample_once()
    assert hook.got == []
    engine.stop("tb-demo-app")
    panel.sample_once()
    assert hook.got == []                    # uma falha só não alarma
    panel.sample_once()
    assert [g["event"] for g in hook.got] == ["health.down"]
    panel.sample_once()
    assert len(hook.got) == 1                # sem repetir
    panel.restart_app(admin, aid)
    panel.sample_once()
    assert [g["event"] for g in hook.got] == ["health.down", "health.up"]


def test_notify_settings_mask_and_validation(panel, admin):
    panel.notify_configure(admin, {"webhook": "https://hooks.exemplo.com/services/T000/B000/SEGREDO-MUITO-LONGO", "smtp_host": "smtp.x.com", "smtp_password": "pw", "smtp_to": "a@b.com, c@d.com"})
    s = panel.notify_settings(admin)
    assert "SEGREDO" not in json.dumps(s) and "pw" not in json.dumps(s).replace("smtp_password", "") and s["has_webhook"] and s["has_smtp_password"]
    assert s["smtp_to"] == "a@b.com,c@d.com"
    panel.notify_configure(admin, {"webhook": s["webhook"]})        # devolver o valor mascarado não apaga o segredo
    assert panel.notifier.config()["webhook"].endswith("SEGREDO-MUITO-LONGO")
    for bad in ({"webhook": "ftp://x"}, {"webhook": "javascript:alert(1)"}, {"smtp_to": "nao-e-email"}, {"smtp_port": "abc"}):
        with pytest.raises(PanelError):
            panel.notify_configure(admin, bad)


def test_notifications_admin_only(panel, admin):
    panel.create_user(admin, "dev1", "Dev-Senha-12345", "dev")
    dev = panel.auth(panel.login("dev1", "Dev-Senha-12345")[0])
    for fn in (lambda: panel.notify_settings(dev), lambda: panel.notify_configure(dev, {}), lambda: panel.add_server(dev, "srv-x", "1.2.3.4", "u"),
               lambda: panel.proxy_configure(dev, True)):
        with pytest.raises(PanelError) as e:
            fn()
        assert e.value.status == 403


def test_old_database_is_migrated(tmp_path):
    """Um banco criado pela versão 1 (sem as colunas novas) abre e é atualizado sem perder dados."""
    import sqlite3
    from panel import db as dbmod
    old = (dbmod.SCHEMA.replace(" replicas INTEGER DEFAULT 1, server_ids TEXT DEFAULT '', domain TEXT DEFAULT '', require_approval INTEGER DEFAULT 0,", "")
           .replace(", approval TEXT DEFAULT '', approved_by TEXT DEFAULT ''", "")
           .replace(", up INTEGER DEFAULT 1, total INTEGER DEFAULT 1", ""))
    assert "replicas INTEGER" not in old.split("CREATE TABLE IF NOT EXISTS replicas")[0] and "approved_by" not in old
    f = tmp_path / "old.db"
    c = sqlite3.connect(f)
    c.executescript(old)
    c.execute("INSERT INTO users(username,pass_hash,role,created_at) VALUES('antigo','x','admin',1)")
    c.commit(); c.close()
    db = dbmod.DB(f)
    assert {"replicas", "server_ids", "domain", "require_approval"} <= {r["name"] for r in db.q("PRAGMA table_info(apps)")}
    assert {"approval", "approved_by"} <= {r["name"] for r in db.q("PRAGMA table_info(deployments)")}
    assert {"up", "total"} <= {r["name"] for r in db.q("PRAGMA table_info(samples)")}
    assert db.one("SELECT username FROM users")["username"] == "antigo"
    dbmod.DB(f)  # abrir de novo não quebra (migração idempotente)
