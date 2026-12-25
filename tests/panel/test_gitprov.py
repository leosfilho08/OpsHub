"""GitLab ao lado do GitHub + histórico de commits (quem fez o quê) capturado a cada deploy."""
import hashlib
import hmac
import json
import subprocess
import threading
import time
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

import pytest

from helpers import ADMIN_PW, deploy, git, new_app
from panel import gitlab, history
from panel.api import make_handler
from panel.service import PanelError

TOKEN = "glpat-" + "a" * 24


# ------------------------------------------------------------------ transporte falso da API v4 do GitLab
class FakeGL:
    def __init__(self):
        self.statuses, self.pipelines, self.mrs, self.hooks, self.posts, self.calls = [], [], [], [], [], []
        self.user = {"username": "leo"}
        self.user_status = 200

    def __call__(self, method, url, headers, body, timeout=15):
        self.calls.append((method, url))
        assert headers["PRIVATE-TOKEN"], "token precisa ir no cabeçalho PRIVATE-TOKEN (nunca na URL)"
        assert "glpat" not in url
        path = url.split("/api/v4", 1)[1]
        if method == "POST" and "/statuses/" in path:
            self.posts.append((path, json.loads(body)))
            return 201, "{}", {}
        if path == "/user":
            return self.user_status, json.dumps(self.user if self.user_status == 200 else {"message": "401 Unauthorized"}), {"RateLimit-Remaining": "1999"}
        if "/repository/commits/" in path and path.endswith("/statuses?per_page=100"):
            return 200, json.dumps(self.statuses), {}
        if "/pipelines?" in path:
            return 200, json.dumps(self.pipelines), {}
        if "/merge_requests?" in path:
            return 200, json.dumps(self.mrs), {}
        if method == "POST" and path.endswith("/notes"):
            self.posts.append((path, json.loads(body)))
            return 201, json.dumps({"id": 77}), {}
        if method == "PUT" and "/notes/" in path:
            self.posts.append((path, json.loads(body)))
            return 200, "{}", {}
        if path.endswith("/hooks"):
            return 200, json.dumps(self.hooks), {}
        return 404, "{}", {}


@pytest.fixture
def gl(panel, admin):
    f = FakeGL()
    panel.github_transport = f
    panel.github_configure(admin, {"gitlab_token": TOKEN, "public_url": "https://painel.exemplo.com"})
    panel.ci_poll = 0.02
    return f


def st(name, status, allow=False):
    return {"name": name, "status": status, "allow_failure": allow}


def _call(base, method, path, body=None, token=None, headers=None, raw=None):
    req = urllib.request.Request(base + path, method=method, data=raw if raw is not None else (json.dumps(body).encode() if body is not None else None),
                                 headers={"Content-Type": "application/json", **({"Authorization": f"Bearer {token}"} if token else {}), **(headers or {})})
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return r.status, json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"{}")


@pytest.fixture
def http(panel):
    srv = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(panel))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_port}"
    srv.shutdown()
    srv.server_close()


def _login(http, user="admin", pw=ADMIN_PW):
    return _call(http, "POST", "/api/login", {"username": user, "password": pw})[1]["token"]


def commit_as(repo, who, msg, **files):
    """Commit com outro autor (o helper do repo só conhece a Ana)."""
    for n, c in files.items():
        (repo.path / n).write_text(c)
    subprocess.run(["git", "add", "-A"], cwd=repo.path, check=True, capture_output=True, env={"PATH": __import__("os").environ["PATH"], "HOME": str(repo.path)})
    subprocess.run(["git", "commit", "-q", "-m", msg, f"--author={who} <{who.lower()}@exemplo.com>"], cwd=repo.path, check=True, capture_output=True,
                   env={"GIT_COMMITTER_NAME": "CI", "GIT_COMMITTER_EMAIL": "ci@x", "PATH": __import__("os").environ["PATH"], "HOME": str(repo.path)})
    return subprocess.run(["git", "rev-parse", "HEAD"], cwd=repo.path, capture_output=True, text=True).stdout.strip()


# ================================================================== reconhecimento de repositórios
def test_parse_gitlab_repo():
    ok = {"https://gitlab.com/grupo/proj.git": ("gitlab.com", "grupo", "proj"),
          "https://gitlab.com/grupo/sub/outro/proj": ("gitlab.com", "grupo/sub/outro", "proj"),
          "git@gitlab.com:grupo/proj.git": ("gitlab.com", "grupo", "proj"),
          "ssh://git@gitlab.com/grupo/proj.git": ("gitlab.com", "grupo", "proj"),
          "https://oauth2:abc@gitlab.empresa.com/g/p.git": ("gitlab.empresa.com", "g", "p"),
          "https://git.interno.org:8443/g/p": None}
    for u, want in ok.items():
        assert gitlab.parse_repo(u) == want, u
    assert gitlab.parse_repo("https://git.interno.org:8443/g/p", ["git.interno.org:8443"]) == ("git.interno.org:8443", "g", "p")
    for bad in ("https://github.com/a/b", "/tmp/repo", "https://gitlab.com/so-um", "https://gitlab.com/a/../b", "https://gitlab.com/a/-/tree/main", "", "ftp://gitlab.com/a/b"):
        assert gitlab.parse_repo(bad) is None, bad
    assert gitlab.parse_hosts("GitLab.Acme.com, https://git.x.org/ ;  ;lixo!") == ["gitlab.acme.com", "git.x.org"]


def test_git_info_detects_provider(panel):
    assert panel.git_info("https://github.com/a/b.git")["kind"] == "github"
    gl_ = panel.git_info("https://gitlab.com/g/s/p.git")
    assert (gl_["kind"], gl_["owner"], gl_["repo"]) == ("gitlab", "g/s", "p")
    assert panel.git_info("/tmp/local") is None
    assert panel.git_commit_url({"repo_url": "https://gitlab.com/g/p.git"}, "abc") == "https://gitlab.com/g/p/-/commit/abc"
    assert panel.git_commit_url({"repo_url": "https://github.com/o/r.git"}, "abc") == "https://github.com/o/r/commit/abc"


# ================================================================== configuração e token
def test_gitlab_settings_token_sealed_and_masked(panel, admin):
    s = panel.github_configure(admin, {"gitlab_token": TOKEN, "gitlab_hosts": "gitlab.acme.com, git.exemplo.org"})
    assert {k: s["gitlab"][k] for k in ("token_set", "token_hint", "hosts")} == {"token_set": True, "token_hint": "…" + "a" * 4, "hosts": ["gitlab.acme.com", "git.exemplo.org"]}
    assert TOKEN not in json.dumps(panel.github_overview(False))
    raw = panel.db.conn.execute("SELECT value FROM settings WHERE key='gitlab_token'").fetchone()[0]
    assert raw.startswith("enc:") and TOKEN not in raw                         # guardado cifrado no banco
    for bad in ({"gitlab_token": "curto"}, {"gitlab_token": "glpat-" + "a" * 20 + " x"}, {"gitlab_hosts": "ok.com, a_b!"}, {"gitlab_hosts": "$(rm).com"}):
        with pytest.raises(PanelError):
            panel.github_configure(admin, bad)
    panel.create_user(admin, "ana", "Ana-Senha-12345", "viewer")
    with pytest.raises(PanelError):
        panel.github_configure(panel.auth(panel.login("ana", "Ana-Senha-12345")[0]), {"gitlab_token": TOKEN})


def test_gitlab_routable_token_accepted_and_scrubbed(panel, admin):
    """Formato novo do GitLab: dois pontos no fim e até 333 caracteres."""
    routable = "glpat-" + "a" * 43 + ".01." + "b" * 9
    for tok in (routable, "glpat-" + "a" * 314 + ".01." + "b" * 9):
        s = panel.github_configure(admin, {"gitlab_token": tok})
        assert s["gitlab"]["token_set"] and panel.db.setting("gitlab_token") == tok
    with pytest.raises(PanelError, match="formato inválido"):
        panel.github_configure(admin, {"gitlab_token": "a" * 334})
    assert history.scrub(f"t={routable} fim") == "t=[TOKEN-GITLAB] fim"


def test_gitlab_test_connection(panel, admin, gl):
    r = panel.github_test(admin, {"provider": "gitlab"})
    assert r["login"] == "leo" and r["host"] == "gitlab.com"
    gl.user_status = 401
    with pytest.raises(PanelError, match="recusou o token"):
        panel.github_test(admin, {"provider": "gitlab"})
    with pytest.raises(PanelError, match="não cadastrado"):
        panel.github_test(admin, {"provider": "gitlab", "host": "evil.example.com"})


def test_global_gitlab_token_never_goes_to_unregistered_host(panel, admin, gl):
    """O token global só vai para gitlab.com ou hosts cadastrados; um host 'gitlab.*' qualquer só recebe o token da própria app."""
    a = {"repo_url": "https://gitlab.evil.com/g/p.git", "git_token": ""}
    assert panel.github_for(a) is None
    a["git_token"] = "glpat-" + "b" * 24
    client, owner, repo = panel.github_for(a)
    assert client.token == a["git_token"] and client.host == "gitlab.evil.com"
    panel.github_configure(admin, {"gitlab_hosts": "gitlab.acme.com"})
    client, _, _ = panel.github_for({"repo_url": "https://gitlab.acme.com/g/p.git", "git_token": ""})
    assert client.token == TOKEN and client.host == "gitlab.acme.com"


# ================================================================== cliente: status, CI, MRs
def test_set_status_maps_states(panel, gl):
    c = gitlab.GitLab(TOKEN, "gitlab.com", gl)
    for state, want in (("pending", "running"), ("success", "success"), ("failure", "failed"), ("error", "failed")):
        c.set_status("grupo/sub", "proj", "abc123", state, "https://p/#/x", "ok")
        path, body = gl.posts[-1]
        assert path == "/projects/grupo%2Fsub%2Fproj/statuses/abc123"
        assert body["state"] == want and body["name"] == "terabits/deploy" and body["target_url"] == "https://p/#/x"


def test_ci_state_rules(gl):
    c = gitlab.GitLab(TOKEN, "gitlab.com", gl)
    assert c.ci_state("g", "p", "a")[0] == "none"
    gl.statuses = [st("terabits/deploy", "failed")]                          # o status do próprio painel não conta
    assert c.ci_state("g", "p", "a")[0] == "none"
    gl.statuses = [st("test", "success"), st("lint", "running")]
    assert c.ci_state("g", "p", "a")[0] == "pending"
    gl.statuses = [st("test", "success"), st("lint", "failed")]
    s, d = c.ci_state("g", "p", "a")
    assert s == "failure" and "lint" in d
    gl.statuses = [st("test", "success"), st("flaky", "failed", allow=True)]  # allow_failure não reprova
    assert c.ci_state("g", "p", "a")[0] == "success"
    gl.statuses = [st("t", "canceled")]
    assert c.ci_state("g", "p", "a")[0] == "failure"


def test_runs_and_mrs_normalized(gl):
    c = gitlab.GitLab(TOKEN, "gitlab.com", gl)
    gl.pipelines = [{"id": 9, "iid": 4, "status": "success", "sha": "a" * 40, "web_url": "https://x/p/9", "updated_at": "t", "source": "push"},
                    {"id": 8, "iid": 3, "status": "failed", "sha": "b" * 40, "source": "push"},
                    {"id": 7, "iid": 2, "status": "running", "source": "push"},
                    {"id": 6, "iid": 1, "status": "success", "source": "external"},   # status do painel: ignorado
                    {"id": 5, "iid": 0, "status": "manual", "source": "push"}]
    runs = c.runs("g", "p", "main")
    assert [(r["status"], r["conclusion"]) for r in runs] == [("completed", "success"), ("completed", "failure"), ("in_progress", None)]
    gl.mrs = [{"iid": 3, "title": "feat", "source_branch": "feat/x", "target_branch": "main", "sha": "c" * 40, "source_project_id": 1, "target_project_id": 1},
              {"iid": 4, "title": "fork", "source_branch": "x", "target_branch": "main", "sha": "d" * 40, "source_project_id": 2, "target_project_id": 1}]
    prs = c.list_pulls("g", "p")
    assert prs[0]["head"]["repo"]["full_name"] == prs[0]["base"]["repo"]["full_name"]
    assert prs[1]["head"]["repo"]["full_name"] != prs[1]["base"]["repo"]["full_name"]   # MR de fork é reconhecido
    assert c.open_pulls("g", "p") == 2
    assert c.comment("g", "p", 3, "oi") == 77 and c.edit_comment("g", "p", 77, "novo", number=3)
    assert gl.posts[-1][0] == "/projects/g%2Fp/merge_requests/3/notes/77"
    assert c.edit_comment("g", "p", 77, "x") is False                         # GitLab precisa do número do MR


# ================================================================== pipeline com repositório GitLab (status + CI gate)
def test_pipeline_reports_status_and_gates_on_gitlab_ci(panel, admin, repo, engine, gl, monkeypatch):
    monkeypatch.setattr(panel, "git_info", lambda a: {"kind": "gitlab", "host": "gitlab.com", "owner": "grupo", "repo": "proj"})
    aid = new_app(panel, admin, repo)
    panel.db.x("UPDATE apps SET require_ci=1 WHERE id=?", (aid,))
    gl.statuses = [st("build", "success")]
    d = deploy(panel, aid)
    assert d["status"] == "success"
    states = [b["state"] for p, b in gl.posts if "/statuses/" in p]
    assert states[0] == "running" and states[-1] == "success"
    gl.statuses = [st("build", "failed")]
    repo.commit("quebra o CI")
    d = deploy(panel, aid)
    assert d["status"] == "failed" and any(s["name"] == "ci" and s["status"] == "failed" for s in d["stages"])


# ================================================================== webhook do GitLab (token X-Gitlab-Token)
def test_gitlab_webhook_token_and_events(panel, admin, repo, engine, gl):
    aid = new_app(panel, admin, repo)
    secret = panel.db.one("SELECT webhook_secret FROM apps WHERE id=?", (aid,))["webhook_secret"]
    push = json.dumps({"ref": "refs/heads/main"}).encode()
    for hdr in ({}, {"X-Gitlab-Token": "errado"}, {"X-Gitlab-Token": secret[:-1]}):
        with pytest.raises(PanelError) as e:
            panel.webhook(aid, {"X-Gitlab-Event": "Push Hook", **hdr}, push, provider="gitlab")
        assert e.value.status == 401
    with pytest.raises(PanelError):                                           # assinatura HMAC do GitHub não vale no endpoint do GitLab
        panel.webhook(aid, {"X-Gitlab-Event": "Push Hook", "X-Hub-Signature-256": "sha256=" + hmac.new(secret.encode(), push, hashlib.sha256).hexdigest()}, push, provider="gitlab")
    ok = {"X-Gitlab-Token": secret}
    assert panel.webhook(aid, {**ok, "X-Gitlab-Event": "Push Hook"}, b"{}", provider="gitlab")["msg"] == "branch diferente; ignorado"
    r = panel.webhook(aid, {**ok, "X-Gitlab-Event": "Push Hook"}, push, provider="gitlab")
    assert "deployment" in r and panel.wait_idle(30)
    assert panel.db.one("SELECT created_by FROM deployments WHERE id=?", (r["deployment"],))["created_by"] == "gitlab"
    assert "evento" in panel.webhook(aid, {**ok, "X-Gitlab-Event": "Note Hook"}, b"{}", provider="gitlab")["msg"]
    # Pipeline Hook concluído atualiza o estado do CI
    gl.pipelines = [{"id": 1, "iid": 1, "status": "success", "sha": "a" * 40, "source": "push", "updated_at": "t"}]
    r = panel.webhook(aid, {**ok, "X-Gitlab-Event": "Pipeline Hook"}, json.dumps({"object_attributes": {"status": "success"}}).encode(), provider="gitlab")
    assert r["msg"] == "estado do CI atualizado"
    r = panel.webhook(aid, {**ok, "X-Gitlab-Event": "Pipeline Hook"}, json.dumps({"object_attributes": {"status": "running"}}).encode(), provider="gitlab")
    assert "ignorado" in r["msg"]                                            # pipeline ainda rodando: nada a fazer


def test_gitlab_webhook_http_route_and_github_route_untouched(panel, admin, repo, engine, http):
    aid = new_app(panel, admin, repo)
    secret = panel.db.one("SELECT webhook_secret FROM apps WHERE id=?", (aid,))["webhook_secret"]
    body = json.dumps({"ref": "refs/heads/outra"}).encode()
    assert _call(http, "POST", f"/api/webhooks/gitlab/{aid}", raw=body, headers={"X-Gitlab-Event": "Push Hook"})[0] == 401
    s, r = _call(http, "POST", f"/api/webhooks/gitlab/{aid}", raw=body, headers={"X-Gitlab-Event": "Push Hook", "X-Gitlab-Token": secret})
    assert s == 200 and "ignorado" in r["msg"]
    sig = "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
    assert _call(http, "POST", f"/api/webhooks/github/{aid}", raw=body, headers={"X-GitHub-Event": "push", "X-Hub-Signature-256": sig})[0] == 200
    assert _call(http, "POST", f"/api/webhooks/github/{aid}", raw=body, headers={"X-GitHub-Event": "push", "X-Gitlab-Token": secret})[0] == 401


def test_check_webhook_uses_provider_path(panel, admin, repo, engine, gl, monkeypatch):
    monkeypatch.setattr(panel, "git_info", lambda a: {"kind": "gitlab", "host": "gitlab.com", "owner": "g", "repo": "p"})
    aid = new_app(panel, admin, repo)
    a = panel.get_app(aid)
    assert panel.github_check_webhook(a) is False
    gl.hooks = [{"url": f"https://painel.exemplo.com/api/webhooks/gitlab/{aid}", "push_events": True}]
    assert panel.github_check_webhook(a) is True


def test_previews_with_gitlab_mrs(panel, admin, repo, engine, gl, monkeypatch):
    monkeypatch.setattr(panel, "git_info", lambda a: {"kind": "gitlab", "host": "gitlab.com", "owner": "g", "repo": "p"})
    aid = new_app(panel, admin, repo)
    repo_branch = "feat-x"
    subprocess.run(["git", "branch", repo_branch], cwd=repo.path, check=True, capture_output=True)
    panel.db.x("UPDATE apps SET previews_enabled=1 WHERE id=?", (aid,))
    sha = subprocess.run(["git", "rev-parse", "HEAD"], cwd=repo.path, capture_output=True, text=True).stdout.strip()
    gl.mrs = [{"iid": 3, "title": "feat", "source_branch": repo_branch, "target_branch": "main", "sha": sha, "source_project_id": 1, "target_project_id": 1},
              {"iid": 4, "title": "fork", "source_branch": "zzz", "target_branch": "main", "sha": sha, "source_project_id": 9, "target_project_id": 1}]
    res = panel.previews_sync(aid)
    assert res["created"] == [3] and res["skipped"][0]["pr"] == 4 and "fork" in res["skipped"][0]["why"]
    assert panel.wait_idle(30)


# ================================================================== templates no GitLab
def test_starter_pushes_to_gitlab(panel, admin, gl):
    calls = []

    def tr(method, url, headers, body, timeout=15):
        calls.append((method, url, json.loads(body) if body else None))
        if url.endswith("/api/v4/user"):
            return 200, json.dumps({"username": "leo"}), {}
        if method == "POST" and url.endswith("/api/v4/projects"):
            return 201, json.dumps({"id": 1}), {}
        if url.endswith("/repository/commits"):
            return 201, json.dumps({"id": "c"}), {}
        return 404, "{}", {}
    panel.github_transport = tr
    tid = next(iter(__import__("panel.templates", fromlist=["TEMPLATES"]).TEMPLATES))
    r = panel.starter_create(admin, tid, {"name": "meu-app", "gitlab_repo": "leo/meu-app", "create_repo": True, "deploy": False})
    assert r["repo_url"] == "https://gitlab.com/leo/meu-app.git" and r["repo"] == "GitLab leo/meu-app"
    proj = next(b for m, u, b in calls if u.endswith("/projects"))
    assert proj["visibility"] == "private" and proj["path"] == "meu-app"
    commit = next(b for m, u, b in calls if u.endswith("/repository/commits"))
    assert commit["actions"] and all(a["action"] == "create" for a in commit["actions"])
    with pytest.raises(PanelError, match="provedor só"):
        panel.starter_create(admin, tid, {"name": "outro-app", "gitlab_repo": "a/b", "github_repo": "a/b"})
    with pytest.raises(PanelError, match="não cadastrado"):
        panel.starter_create(admin, tid, {"name": "mais-um", "gitlab_repo": "a/b", "gitlab_host": "evil.com"})


def test_secret_patterns_cover_gitlab_tokens():
    from panel import diagnose, security
    t = "glpat-" + "x" * 22
    assert any(rx.search(f"TOKEN={t}") for _, rx in security.SECRET_PATTERNS)
    assert t not in diagnose.redact(f"git clone https://oauth2:{t}@gitlab.com/a/b falhou {t}")


# ================================================================== histórico de commits
def test_history_captured_on_deploy_with_authors_and_stats(panel, admin, repo, engine):
    a1 = commit_as(repo, "Bruno", "adiciona rota de saude\n\ndetalhe do corpo", **{"app.js": "console.log(1)\nconsole.log(2)\n"})
    aid = new_app(panel, admin, repo)
    d1 = deploy(panel, aid)
    assert d1["status"] == "success"
    h = panel.history_list(aid, admin)
    assert h["total"] == 2 and h["items"][0]["subject"] == "adiciona rota de saude" and h["items"][0]["author"] == "Bruno"
    assert {a["name"] for a in h["authors"]} == {"Ana", "Bruno"}
    assert next(a for a in h["authors"] if a["name"] == "Bruno")["commits"] == 1
    # 2º deploy: só os commits novos, ligados ao deploy certo
    c2 = commit_as(repo, "Carla", "corrige bug", **{"app.js": "console.log(3)\n"})
    c3 = commit_as(repo, "Bruno", "ajusta docs", **{"README.md": "# oi\n"})
    d2 = deploy(panel, aid)
    dh = panel.deployment_history(d2["id"], admin)
    assert [i["sha"] for i in dh["items"]] == [c3, c2] and dh["head"] == c3
    assert {a["name"]: a["commits"] for a in dh["authors"]} == {"Bruno": 1, "Carla": 1}
    assert dh["items"][1]["additions"] >= 1 and dh["items"][1]["deletions"] >= 1
    assert panel.deployment_history(d1["id"], admin)["total"] == 2
    assert "commit(s) novo(s)" in next(s for s in panel.deployment_view(d2["id"])["stages"] if s["name"] == "source")["log"]
    rows = {r["id"]: r["commit_count"] for r in panel.deployments(aid)}
    assert rows[d2["id"]] == 2 and rows[d1["id"]] == 2
    # filtros
    assert [i["author"] for i in panel.history_list(aid, admin, author="Carla")["items"]] == ["Carla"]
    assert panel.history_list(aid, admin, q="bug")["total"] == 1
    assert panel.history_list(aid, admin, q="README.md")["total"] == 1             # busca também pelo nome do arquivo
    assert panel.history_list(aid, admin, q="%")["total"] == 0                    # curinga do LIKE não vaza
    assert panel.history_list(aid, admin, deployment=d2["id"])["total"] == 2
    assert panel.history_list(aid, admin, limit=1, offset=1)["items"][0]["sha"] == c2
    # um redeploy do mesmo commit não duplica nem apaga o histórico
    d3 = deploy(panel, aid)
    assert panel.deployment_history(d3["id"], admin)["total"] == 0 and panel.history_list(aid, admin)["total"] == 4


def test_commit_detail_diff_and_permissions(panel, admin, repo, engine):
    c = commit_as(repo, "Bruno", "muda config", **{"notes.md": "A=1\nDB_PASSWORD=hunter2hunter2\nTOKEN=ghp_" + "z" * 36 + "\n"})
    aid = new_app(panel, admin, repo)
    d = deploy(panel, aid)
    panel.create_user(admin, "ana", "Ana-Senha-12345", "viewer")
    viewer = panel.auth(panel.login("ana", "Ana-Senha-12345")[0])
    v = panel.history_commit(aid, c[:10], admin, diff=True)
    assert v["sha"] == c and v["author_email"] == "bruno@exemplo.com" and v["files"][0]["path"] == "notes.md" and v["files"][0]["status"] == "A"
    assert v["deployments"][0]["id"] == d["id"] and "notes.md" in v["patch"]["text"]
    assert "hunter2hunter2" not in v["patch"]["text"] and "ghp_" + "z" * 36 not in v["patch"]["text"]   # segredos não aparecem no diff
    # viewer: metadados com e-mail mascarado, sem diff
    vv = panel.history_commit(aid, c, viewer)
    assert vv["author_email"] == "b•••@exemplo.com" and vv["patch"] is None
    with pytest.raises(PanelError) as e:
        panel.history_commit(aid, c, viewer, diff=True)
    assert e.value.status == 403
    for bad in ("zzzz", "../../etc", "abc"):
        with pytest.raises(PanelError):
            panel.history_commit(aid, bad, admin)
    with pytest.raises(PanelError) as e:
        panel.history_commit(aid, "deadbeef", admin)
    assert e.value.status == 404
    assert d["status"] == "success"


def test_history_scrubs_secrets_in_messages(panel, admin, repo, engine):
    commit_as(repo, "Bruno", "usa token ghp_" + "y" * 36 + " no script", **{"x.txt": "1"})
    aid = new_app(panel, admin, repo)
    deploy(panel, aid)
    blob = json.dumps(panel.history_list(aid, admin))
    assert "ghp_" + "y" * 36 not in blob and "[TOKEN-GITHUB]" in blob


def test_history_failure_never_breaks_deploy(panel, admin, repo, engine, monkeypatch):
    from panel import gitops
    monkeypatch.setattr(gitops, "history", lambda *a, **k: (_ for _ in ()).throw(gitops.GitError("boom")))
    aid = new_app(panel, admin, repo)
    d = deploy(panel, aid)
    assert d["status"] == "success"
    assert "não foi possível registrar o histórico" in next(s for s in d["stages"] if s["name"] == "source")["log"]


def test_history_after_force_push_falls_back_to_import(panel, admin, repo, engine):
    aid = new_app(panel, admin, repo)
    deploy(panel, aid)
    # reescreve a história: o commit anterior deixa de ser ancestral
    subprocess.run(["git", "checkout", "-q", "--orphan", "novo"], cwd=repo.path, check=True, capture_output=True)
    new = commit_as(repo, "Dora", "recomeço", **{"z.txt": "z"})
    subprocess.run(["git", "branch", "-q", "-D", "main"], cwd=repo.path, check=True, capture_output=True)
    subprocess.run(["git", "branch", "-q", "-m", "main"], cwd=repo.path, check=True, capture_output=True)
    d = deploy(panel, aid)
    assert d["status"] == "success"
    assert new in [i["sha"] for i in panel.deployment_history(d["id"], admin)["items"]]


def test_history_sync_without_deploy(panel, admin, repo, engine):
    aid = new_app(panel, admin, repo)
    with pytest.raises(PanelError, match="clone local"):
        panel.history_sync(admin, aid)
    deploy(panel, aid)
    n = commit_as(repo, "Eva", "commit sem deploy", **{"q.txt": "q"})
    r = panel.history_sync(admin, aid)
    assert r["added"] == 1 and panel.history_list(aid, admin)["items"][0]["sha"] == n
    assert panel.history_list(aid, admin)["items"][0]["deployments"] == []   # ainda não foi implantado
    assert panel.history_sync(admin, aid)["added"] == 0                      # idempotente
    panel.create_user(admin, "ana", "Ana-Senha-12345", "viewer")
    with pytest.raises(PanelError):
        panel.history_sync(panel.auth(panel.login("ana", "Ana-Senha-12345")[0]), aid)


def test_history_http_api_and_cleanup(panel, admin, repo, engine, http):
    c = commit_as(repo, "Bruno", "api", **{"a.txt": "1"})
    aid = new_app(panel, admin, repo)
    d = deploy(panel, aid)
    tok = _login(http)
    panel.create_user(admin, "ana", "Ana-Senha-12345", "viewer")
    vt = _login(http, "ana", "Ana-Senha-12345")
    assert _call(http, "GET", f"/api/apps/{aid}/history")[0] == 401
    s, r = _call(http, "GET", f"/api/apps/{aid}/history?q=api", token=vt)
    assert s == 200 and r["total"] == 1 and r["items"][0]["author_email"].startswith("b•••@")
    assert _call(http, "GET", f"/api/apps/{aid}/history?limit=abc", token=vt)[0] == 400
    assert _call(http, "GET", f"/api/apps/{aid}/history/{c}?diff=1", token=vt)[0] == 403
    s, r = _call(http, "GET", f"/api/apps/{aid}/history/{c}?diff=1", token=tok)
    assert s == 200 and "a.txt" in r["patch"]["text"]
    assert _call(http, "GET", f"/api/deployments/{d['id']}/history", token=vt)[1]["total"] == 2
    assert _call(http, "POST", f"/api/apps/{aid}/history-sync", {}, vt)[0] == 403
    assert _call(http, "POST", f"/api/apps/{aid}/history-sync", {}, tok)[0] == 200
    panel.delete_app(admin, aid)
    assert panel.db.one("SELECT COUNT(*) n FROM commits")["n"] == 0 and panel.db.one("SELECT COUNT(*) n FROM deployment_commits")["n"] == 0


def test_mask_email_and_scrub_helpers():
    assert history.mask_email("bruno@exemplo.com") == "b•••@exemplo.com" and history.mask_email("sem-arroba") == ""
    assert "[TOKEN-GITLAB]" in history.scrub("t=glpat-" + "q" * 22) and "a" * 40 in history.scrub("sha " + "a" * 40)   # hashes de commit continuam legíveis
