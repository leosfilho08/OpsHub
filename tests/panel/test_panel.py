import hashlib
import hmac
import json
import threading
import time
import urllib.request

import pytest

from helpers import ADMIN_PW, deploy, new_app
from panel import pipeline
from panel.api import serve
from panel.service import PanelError


def stages(d):
    return {s["name"]: s["status"] for s in d["stages"]}


def served_version(panel, app_id):
    port = panel.get_app(app_id)["host_port"]
    st, body, _ = pipeline.http_get(port, "/version")
    return json.loads(body)["version"] if st == 200 else None


# ------------------------------------------------------------------ acesso
def test_login_rbac_and_lockout(panel, admin):
    panel.create_user(admin, "vera", "Viewer-Senha-123", "viewer")
    tok, u = panel.login("vera", "Viewer-Senha-123")
    viewer = panel.auth(tok)
    assert u["role"] == "viewer"
    with pytest.raises(PanelError) as e:
        panel.create_app(viewer, {"name": "x-app", "repo_url": "https://github.com/a/b"})
    assert e.value.status == 403
    for _ in range(5):
        with pytest.raises(PanelError):
            panel.login("vera", "errada", "1.2.3.4")
    with pytest.raises(PanelError) as e:
        panel.login("vera", "Viewer-Senha-123", "1.2.3.4")
    assert e.value.status == 429


def test_password_policy_and_audit(panel, admin):
    with pytest.raises(PanelError):
        panel.create_user(admin, "fraco", "123", "dev")
    panel.create_user(admin, "dev1", "Dev-Senha-12345", "dev")
    actions = [a["action"] for a in panel.audit_log()]
    assert "usuario.criado" in actions and "login.ok" in actions


def test_disabled_user_loses_sessions(panel, admin):
    panel.create_user(admin, "temp", "Temp-Senha-12345", "dev")
    tok, _ = panel.login("temp", "Temp-Senha-12345")
    panel.set_user(admin, "temp", disabled=True)
    assert panel.auth(tok) is None
    with pytest.raises(PanelError):
        panel.set_user(admin, "admin", disabled=True)


def test_app_validation(panel, admin, repo):
    for bad in ({"name": "A B", "repo_url": str(repo.path)}, {"name": "ok-app", "repo_url": "-oProxyCommand=x"},
                {"name": "ok-app", "repo_url": str(repo.path), "context_dir": "../fora"},
                {"name": "ok-app", "repo_url": str(repo.path), "health_path": "health"},
                {"name": "ok-app", "repo_url": "ftp://x"}):
        with pytest.raises(PanelError):
            panel.create_app(admin, bad)


# ------------------------------------------------------------------ pipeline
def test_full_pipeline_success(panel, admin, repo, engine):
    aid = new_app(panel, admin, repo, test_image="node:22-alpine", test_command="npm test")
    d = deploy(panel, aid)
    assert d["status"] == "success", d
    assert list(stages(d).values()) == ["success"] * 9 or "warning" in stages(d).values()
    assert stages(d)["test"] == "success"
    assert served_version(panel, aid) == d["commit_sha"][:7]
    assert panel.get_app(aid)["current_deployment_id"] == d["id"]
    assert "tb-demo-app-cand" not in engine.containers      # candidato removido


def test_broken_commit_never_touches_production(panel, admin, repo):
    aid = new_app(panel, admin, repo)
    good = deploy(panel, aid)
    repo.commit("deploy quebrado", BREAK="1")
    bad = deploy(panel, aid)
    assert bad["status"] == "failed" and "produção NÃO foi alterada" in json.dumps(bad["stages"], ensure_ascii=False)
    assert stages(bad)["candidate"] == "failed" and stages(bad)["deploy"] == "skipped"
    assert served_version(panel, aid) == good["commit_sha"][:7]
    assert panel.get_app(aid)["current_deployment_id"] == good["id"]


def test_smoke_failure_triggers_automatic_rollback(panel, admin, repo):
    aid = new_app(panel, admin, repo)
    good = deploy(panel, aid)
    repo.commit("versão que mente", WRONGVERSION="1")
    bad = deploy(panel, aid)
    assert bad["status"] == "failed" and stages(bad)["smoke"] == "failed"
    assert "rollback automático" in bad["note"]
    assert served_version(panel, aid) == good["commit_sha"][:7]


def test_test_failure_stops_before_build(panel, admin, repo, engine):
    aid = new_app(panel, admin, repo, test_image="node:22-alpine", test_command="npm test")
    deploy(panel, aid)
    n_builds = len([h for h in engine.history if h[0] == "build"])
    repo.commit("quebra testes", TESTFAIL="1")
    d = deploy(panel, aid)
    assert stages(d)["test"] == "failed" and stages(d)["build"] == "skipped"
    assert len([h for h in engine.history if h[0] == "build"]) == n_builds


def test_secret_in_code_blocks_deploy(panel, admin, repo):
    aid = new_app(panel, admin, repo)
    repo.commit("oops", **{"config.js": "const k = 'AKIAABCDEFGHIJKLMNOP';"})
    d = deploy(panel, aid)
    assert d["status"] == "failed" and stages(d)["scan"] == "failed"      # shift-left: falha ANTES do build
    assert stages(d)["build"] == "skipped" and stages(d)["candidate"] == "skipped"
    assert "AKIA" not in json.dumps(d)                      # o segredo nunca é repetido no log


def test_build_failure(panel, admin, repo):
    aid = new_app(panel, admin, repo)
    repo.commit("sem build", FAIL_BUILD="1")
    d = deploy(panel, aid)
    assert stages(d)["build"] == "failed"


def test_dockerfile_warnings_are_not_blocking(panel, admin, repo):
    repo.commit("dockerfile ruim", Dockerfile="FROM node\nCMD [\"node\"]\n")
    aid = new_app(panel, admin, repo)
    d = deploy(panel, aid)
    assert d["status"] == "success" and stages(d)["security"] == "warning"


def test_concurrent_deploy_rejected(panel, admin, repo):
    aid = new_app(panel, admin, repo)
    panel._claim(aid)
    with pytest.raises(PanelError) as e:
        panel.start_deploy("x", aid)
    assert e.value.status == 409
    panel.release(aid)


# ------------------------------------------------------------------ rollback
def test_manual_rollback_is_fast_and_reuses_image(panel, admin, repo, engine):
    aid = new_app(panel, admin, repo)
    v1 = deploy(panel, aid)
    repo.commit("v2")
    v2 = deploy(panel, aid)
    assert served_version(panel, aid) == v2["commit_sha"][:7]
    builds_before = len([h for h in engine.history if h[0] == "build"])
    did = panel.start_rollback(admin, aid)
    assert panel.wait_idle(30)
    rb = panel.deployment_view(did)
    assert rb["status"] == "success" and rb["trigger"] == "rollback" and rb["rollback_of"] == v1["id"]
    assert stages(rb)["build"] == "skipped" and stages(rb)["smoke"] == "success"
    assert len([h for h in engine.history if h[0] == "build"]) == builds_before     # sem rebuild
    assert served_version(panel, aid) == v1["commit_sha"][:7]
    assert panel.get_app(aid)["current_deployment_id"] == rb["id"]
    with pytest.raises(PanelError):
        panel.start_rollback(admin, aid, rb["id"])           # já é a versão atual


def test_rollback_refuses_when_image_was_removed(panel, admin, repo, engine):
    aid = new_app(panel, admin, repo)
    v1 = deploy(panel, aid)
    repo.commit("v2")
    deploy(panel, aid)
    engine.remove_image(v1["image"])
    with pytest.raises(PanelError) as e:
        panel.start_rollback(admin, aid)
    assert e.value.status == 410


def test_rollback_without_history(panel, admin, repo):
    aid = new_app(panel, admin, repo)
    deploy(panel, aid)
    with pytest.raises(PanelError) as e:
        panel.start_rollback(admin, aid)
    assert e.value.status == 404


# ------------------------------------------------------------------ variáveis e bancos
def test_env_masking_and_reveal(panel, admin, repo):
    aid = new_app(panel, admin, repo)
    panel.set_env(admin, aid, [{"key": "API_KEY", "value": "s3cr3t", "secret": True}, {"key": "MODE", "value": "prod", "secret": False}])
    shown = {e["key"]: e["value"] for e in panel.get_env(admin, aid)}
    assert shown == {"API_KEY": "••••••••", "MODE": "prod"}
    assert {e["key"]: e["value"] for e in panel.get_env(admin, aid, reveal=True)}["API_KEY"] == "s3cr3t"
    panel.set_env(admin, aid, [{"key": "API_KEY", "value": "••••••••"}])        # reenviar máscara não apaga o valor
    assert panel.effective_env(aid)["API_KEY"] == "s3cr3t"
    with pytest.raises(PanelError):
        panel.set_env(admin, aid, [{"key": "1ruim", "value": "x"}])


def test_database_create_link_inject_and_backup(panel, admin, repo, engine):
    aid = new_app(panel, admin, repo)
    deploy(panel, aid)
    dbid = panel.create_database(admin, "loja", "postgres")
    dbs = panel.databases(admin)
    assert dbs[0]["status"] == "running" and "••••" in dbs[0]["url_masked"]
    panel.link_database(admin, aid, dbid)
    env = panel.effective_env(aid)
    assert env["DATABASE_URL"].startswith("postgres://app:") and "@tb-db-loja:5432/loja" in env["DATABASE_URL"]
    panel.restart_app(admin, aid)
    assert "DATABASE_URL" in engine.containers["tb-demo-app"]["env"]
    with pytest.raises(PanelError):
        panel.delete_database(admin, dbid)               # vinculado
    assert panel.backup_database(admin, dbid)["file"].endswith(".sql.gz")
    panel.unlink_database(admin, aid, dbid)
    panel.delete_database(admin, dbid)
    rid = panel.create_database(admin, "cache", "redis")
    panel.link_database(admin, aid, rid)
    assert panel.effective_env(aid)["REDIS_URL"].startswith("redis://:")


# ------------------------------------------------------------------ webhook e polling
def sign(secret, body):
    return "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()


def test_github_webhook(panel, admin, repo):
    aid = new_app(panel, admin, repo)
    secret = panel.get_app(aid)["webhook_secret"]
    body = json.dumps({"ref": "refs/heads/main"}).encode()
    with pytest.raises(PanelError) as e:
        panel.webhook(aid, {"X-Hub-Signature-256": "sha256=00", "X-GitHub-Event": "push"}, body)
    assert e.value.status == 401
    other = json.dumps({"ref": "refs/heads/outra"}).encode()
    assert "ignorado" in panel.webhook(aid, {"X-Hub-Signature-256": sign(secret, other), "X-GitHub-Event": "push"}, other)["msg"]
    res = panel.webhook(aid, {"X-Hub-Signature-256": sign(secret, body), "X-GitHub-Event": "push"}, body)
    assert panel.wait_idle(30)
    assert panel.deployment_view(res["deployment"])["status"] == "success"
    assert panel.deployment_view(res["deployment"])["trigger"] == "webhook"


def test_polling_deploys_new_commits_only(panel, admin, repo):
    aid = new_app(panel, admin, repo)
    panel.poll_once()                                        # primeira leitura só marca a linha de base
    assert panel.db.q("SELECT id FROM deployments") == []
    repo.commit("novo commit")
    panel.poll_once()
    assert panel.wait_idle(30)
    d = panel.db.q("SELECT status, trigger FROM deployments")
    assert d == [{"status": "success", "trigger": "poll"}]
    panel.poll_once()
    assert len(panel.db.q("SELECT id FROM deployments")) == 1       # nada novo, nada de publicação


# ------------------------------------------------------------------ métricas, commits, visão geral
def test_commits_metrics_overview_security(panel, admin, repo):
    aid = new_app(panel, admin, repo)
    d = deploy(panel, aid)
    repo.commit("mais um")
    deploy(panel, aid)
    c = panel.commits(aid)
    assert c["total"] == 2 and c["authors"] == {"Ana": 2} and c["commits"][0]["deploy"]["status"] == "success"
    assert c["commits"][1]["sha"] == d["commit_sha"] and c["commits"][1]["deploy"]["id"] == d["id"]
    panel.sample_once()
    m = panel.metrics(aid)
    assert m and m[-1]["healthy"] == 1
    ov = panel.overview(admin)
    assert ov["dora"]["deploys_30d"] == 2 and ov["dora"]["success_rate"] == 100
    sec = panel.security_overview()
    assert sec["apps"][0]["scan"]["status"] in ("success", "warning")
    assert all(c_["ok"] for c_ in sec["checks"])              # o Trivy vem ligado por padrão
    panel.db.x("UPDATE apps SET trivy=0 WHERE id=?", (aid,))
    assert any(not c_["ok"] for c_ in panel.security_overview()["checks"])          # trivy desativado aparece como pendência


def test_prune_keeps_recent_images(panel, admin, repo, engine):
    aid = new_app(panel, admin, repo)
    for i in range(12):
        repo.commit(f"c{i}")
        deploy(panel, aid)
    assert len([i for i in engine.images if i.startswith("tb/")]) <= 10     # a imagem base (reaproveitada) não conta


# ------------------------------------------------------------------ HTTP de ponta a ponta
@pytest.fixture
def http(panel):
    srv = serve(panel, "127.0.0.1", 0)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_address[1]}"
    yield base
    srv.shutdown()


def call(base, method, path, body=None, token=None):
    req = urllib.request.Request(base + path, method=method, data=json.dumps(body).encode() if body is not None else None,
                                 headers={"Content-Type": "application/json", **({"Authorization": f"Bearer {token}"} if token else {})})
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            raw = r.read()
            return r.status, (json.loads(raw) if r.headers["Content-Type"].startswith("application/json") else raw), r.headers
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"{}"), e.headers


def test_http_flow(panel, repo, http):
    assert call(http, "GET", "/api/apps")[0] == 401
    assert call(http, "POST", "/api/login", {"username": "admin", "password": "errada"})[0] == 401
    st, res, _ = call(http, "POST", "/api/login", {"username": "admin", "password": ADMIN_PW})
    tok = res["token"]
    st, res, _ = call(http, "POST", "/api/apps", {"name": "web-demo", "repo_url": str(repo.path)}, tok)
    assert st == 200
    aid = res["id"]
    st, res, _ = call(http, "POST", f"/api/apps/{aid}/deploy", token=tok)
    did = res["deployment"]
    assert call(http, "POST", f"/api/apps/{aid}/deploy", token=tok)[0] in (200, 409)
    assert panel.wait_idle(30)
    st, dep, _ = call(http, "GET", f"/api/deployments/{did}", token=tok)
    assert dep["status"] == "success" and len(dep["stages"]) == 9
    st, ov, _ = call(http, "GET", "/api/overview", token=tok)
    assert ov["apps"][0]["current"]["status"] == "success"
    st, body, hdr = call(http, "GET", "/")
    assert st == 200 and hdr["X-Frame-Options"] == "DENY" and "Content-Security-Policy" in hdr
    assert call(http, "GET", "/healthz")[0] == 200
    assert call(http, "GET", "/metrics")[0] == 401                      # sem token: negado
    assert call(http, "GET", "/metrics", token="errado")[0] == 401
    st, body, _ = call(http, "GET", "/metrics", token=panel.metrics_token())
    assert st == 200 and b"opshub_apps 1" in body
    assert call(http, "GET", "/metrics", token=tok)[0] == 200            # sessão válida também lê
    assert call(http, "GET", "/api/apps/999", token=tok)[0] == 404
    assert call(http, "GET", "/../../etc/passwd")[0] == 200       # cai no index.html, nunca no arquivo
    assert call(http, "POST", "/api/apps", {"name": "x"}, token=None)[0] == 401
    st, _, _ = call(http, "POST", "/api/logout", token=tok)
    assert call(http, "GET", "/api/apps", token=tok)[0] == 401


def test_api_token_works_as_bearer_and_newline_env_rejected(panel, admin, repo):
    tok = panel.create_api_token(admin, "ci")
    assert panel.auth(tok)["username"] == "admin"
    aid = new_app(panel, admin, repo)
    with pytest.raises(PanelError):
        panel.set_env(admin, aid, [{"key": "X", "value": "a\nB=1"}])


def test_env_file_is_private_and_removed():
    import os
    import stat
    from panel.engine import env_file
    with env_file({"A": "1", "SENHA": "segredo"}) as path:
        assert stat.S_IMODE(os.stat(path).st_mode) == 0o600
        assert open(path).read() == "A=1\nSENHA=segredo\n"
    assert not os.path.exists(path)


def test_overview_says_why_a_deploy_failed_and_what_happened_lately(panel, admin, repo):
    aid = new_app(panel, admin, repo)
    good = deploy(panel, aid)
    bad = panel.db.x("INSERT INTO deployments(app_id,commit_sha,branch,trigger,status,started_at,finished_at,created_by) VALUES(?,?,?,?,?,?,?,?)",
                     (aid, "abc", "main", "manual", "failed", time.time(), time.time(), "admin"))
    panel.db.x("INSERT INTO stages(deployment_id,ord,name,status,log) VALUES(?,?,?,?,?)", (bad, 1, "source", "failed", "fatal: Remote branch master not found in upstream origin"))
    ov = panel.overview(admin)
    app = ov["apps"][0]
    assert app["problem"]["stage"] == "Código" and "branch" in app["problem"]["cause"] and app["current"]["id"] == good["id"]
    assert [(d["id"], d["status"]) for d in ov["activity"]] == [(bad, "failed"), (good["id"], "success")]
    assert ov["dora"]["deploys_30d"] == 2 and ov["dora"]["success_30d"] == 1 and ov["last_backup"] is None
