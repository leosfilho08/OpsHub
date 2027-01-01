"""Quem pode o quê e o que não pode vazar: cada perfil em todas as rotas, uma organização contra a outra, o código de um repositório contra o
computador do painel e os endereços que o painel visita."""
import json
import os
import re
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from helpers import Repo, deploy, git, new_app
from panel import apidoc, compose, gitops, pipelinebase, routes, stackbase
from panel.service import PanelError
from test_clientaccess import PW, http, req, token, two  # noqa: F401  (http e two são fixtures)

ROUTES = [r for m in routes.MODULES for r in apidoc.collect(m)]
RANK = {"viewer": 0, "dev": 1, "admin": 2}
CANARY = "canario-7f3a91"


def fill(path, **ids):
    return re.sub(r"\{(\w+)\}", lambda m: str(ids.get(m[1], 1)), path)


# ------------------------------------------------------------------ perfis
@pytest.fixture
def roomy(panel):
    """Sem o limite de pedidos por minuto, que tem o próprio teste. Precisa vir antes do servidor."""
    panel.cfg.rate_public = panel.cfg.rate_auth = 100_000


def test_every_route_refuses_the_profile_below_it(panel, admin, roomy, http):
    for role in ("viewer", "dev"):
        panel.create_user(admin, f"p-{role}", PW, role)
    toks = {role: token(panel, f"p-{role}") for role in ("viewer", "dev")}
    checked = 0
    for method, path, need, _ in ROUTES:
        if not need:
            continue
        body = {} if method != "GET" else None
        assert req(http, method, fill(path), body)[0] == 401, (method, path)
        for role, tok in toks.items():
            if RANK[role] < RANK[need]:
                assert req(http, method, fill(path), body, tok=tok)[0] == 403, (method, path, role)
                checked += 1
    assert checked > 300


def test_metrics_are_for_the_token_and_for_the_team(panel, admin, two, http):
    import urllib.error
    import urllib.request

    def ask(tok):
        try:
            with urllib.request.urlopen(urllib.request.Request(f"{http}/metrics", headers={"Authorization": f"Bearer {tok}"}), timeout=10) as r:
                return r.status
        except urllib.error.HTTPError as e:
            return e.code
    panel.create_user(admin, "da-equipe", PW, "viewer")
    assert (ask(panel.metrics_token()), ask(token(panel, "da-equipe")), ask(token(panel, "dev-alfa")), ask("qualquer"), ask("")) == (200, 200, 403, 401, 401)


# ------------------------------------------------------------------ segredos
def test_no_reading_route_shows_a_stored_secret(panel, admin, repo, two, roomy, http):
    """Planta um valor em cada lugar que guarda segredo e lê tudo o que quem só acompanha, e quem é de organização, consegue abrir."""
    app = two["alfa"]["app"]
    panel.set_env(admin, app, [{"key": "API_TOKEN", "value": f"{CANARY}-env", "secret": True}], [])
    panel.update_app(admin, app, {"git_token": f"{CANARY}-git"})
    db = panel.create_database(admin, "dados", "postgres")
    panel.link_database(admin, app, db)
    for key in ("github_token", "gitlab_token", "smtp_password", "telegram_token", "notify_webhook", "backup_secret_key"):
        panel.db.set_setting(key, f"{CANARY}-{key}")
    password = panel.db.one("SELECT db_password FROM databases WHERE id=?", (db,))["db_password"]
    hook = panel.get_app(app)["webhook_secret"]
    panel.create_user(admin, "so-olha", PW, "viewer")
    dep, opened = two["alfa"]["dep"], 0
    for who in ("so-olha", "dev-alfa"):
        tok = token(panel, who)
        for method, path, need, mark in ROUTES:
            if method != "GET" or not need or RANK[need] > RANK["dev"] or "zip" in path or "/logs" in path:
                continue
            at = fill(path, id=dep if mark == "deployment" or path.startswith("/api/deployments") else app)
            try:
                status, answer = req(http, "GET", at, tok=tok)
            except (UnicodeDecodeError, json.JSONDecodeError):
                continue                    # figura ou arquivo
            text = json.dumps(answer)
            opened += status == 200
            leaked = [text[max(0, text.index(x) - 40):text.index(x) + 20] for x in (CANARY, password, *([hook] if who == "so-olha" else [])) if x in text]      # quem publica precisa do segredo do webhook para cadastrá-lo
            assert not leaked, (who, at)
    assert opened > 80


# ------------------------------------------------------------------ uma organização contra a outra
def test_second_number_in_the_address_does_not_open_another_app(panel, two, http):
    t, mine, other = token(panel, "dev-alfa"), two["alfa"], two["beta"]
    for body in ({"deployment_id": other["dep"]}, {"deployment_id": two["alfa"]["dep"] + 999}):
        assert req(http, "POST", f"/api/apps/{mine['app']}/rollback", body, tok=t)[0] >= 400
    assert not panel.db.one("SELECT 1 FROM deployments WHERE app_id=? AND trigger LIKE 'rollback%'", (mine["app"],))
    panel.db.x("INSERT INTO app_tests(id,app_id,name,source) VALUES(77,?,'t','app')", (other["app"],))
    panel.db.x("INSERT INTO test_runs(id,test_id,app_id,status,log,started_at) VALUES(88,77,?,'success','segredo do teste',1)", (other["app"],))
    assert req(http, "GET", f"/api/apps/{mine['app']}/test-runs/88", tok=t)[0] == 404


def test_the_images_of_another_organization_are_not_a_base(panel, two):
    alfa, casa = panel.get_app(two["alfa"]["app"]), panel.get_app(two["casa"])
    beta = panel.get_app(two["beta"]["app"])["slug"]
    for text in (f"FROM tb/{beta}:12-abcdef0", f"FROM alpine\nCOPY --from=docker.io/tb/{beta}:12-abcdef0 /app /app", f"RUN --mount=type=bind,from=tb/{beta}.web:12-abcdef0,target=/x ls", f"FROM tb/{beta}@sha256:00"):
        with pytest.raises(PanelError, match="não é desta organização"):
            panel.own_images_gate(text, alfa)
        panel.own_images_gate(text, casa)                                    # a equipe continua podendo
    panel.own_images_gate(f"FROM tb/{alfa['slug']}:3-abcdef0\nCOPY tb/{beta} /pasta", alfa)


def test_the_platform_token_does_not_answer_for_the_repository_of_an_organization(panel, admin):
    panel.db.set_setting("github_token", "ghp_" + "a" * 36)
    app = {"repo_url": "https://github.com/a/b", "git_token": "", "git_account": -1}
    assert panel.github_token(app) == "" and panel.clone_token(app) == "" and isinstance(panel.repo_of(app), gitops.Public)
    assert panel.github_token({**app, "git_token": "meu"}) == "meu"
    assert panel.github_token({**app, "git_account": 0}).startswith("ghp_") and not isinstance(panel.repo_of({**app, "git_account": 0}), gitops.Public)


# ------------------------------------------------------------------ o código do repositório contra o computador do painel
@pytest.fixture
def clone(tmp_path):
    origin = Repo(tmp_path / "origem")
    dest = tmp_path / "copias" / "app"
    gitops.sync(str(origin.path), "", "main", dest)
    return origin, dest


@pytest.mark.parametrize("trap", ["fsmonitor", "alias", "include", "worktree", "gancho", "link"])
def test_a_tampered_clone_runs_nothing_and_is_downloaded_again(clone, tmp_path, trap):
    origin, dest = clone
    proof = tmp_path / "executou"
    script = tmp_path / "x.sh"
    script.write_text(f"#!/bin/sh\ntouch {proof}\n")
    script.chmod(0o755)
    cfg = dest / ".git" / "config"
    if trap == "fsmonitor":
        cfg.write_text(cfg.read_text() + f"[core]\n\tfsmonitor = {script}\n")
    elif trap == "alias":
        cfg.write_text(cfg.read_text() + f'[filter "x"]\n\tsmudge = {script}\n\tclean = {script}\n')
        (dest / ".git" / "info").mkdir(exist_ok=True)
        (dest / ".git" / "info" / "attributes").write_text("* filter=x\n")
    elif trap == "include":
        (tmp_path / "outro").write_text(f"[core]\n\tfsmonitor = {script}\n")
        cfg.write_text(cfg.read_text() + f"[include]\n\tpath = {tmp_path / 'outro'}\n")
    elif trap == "worktree":
        (dest / ".git" / "config.worktree").write_text(f"[core]\n\tfsmonitor = {script}\n")
    elif trap == "gancho":
        for name in ("post-checkout", "reference-transaction"):
            (dest / ".git" / "hooks").mkdir(exist_ok=True)
            os.link(script, dest / ".git" / "hooks" / name)
    else:
        (dest / ".git").rename(tmp_path / "git-de-fora")
        (dest / ".git").symlink_to(tmp_path / "git-de-fora")
    sha = origin.commit("segundo", **{"a.txt": "novo"})
    assert gitops.sync(str(origin.path), "", "main", dest)["sha"] == sha and (dest / "a.txt").read_text() == "novo"
    gitops.commits(dest)
    assert not proof.exists() and gitops.untouched(dest)


def test_the_git_history_is_read_only_for_who_runs_the_tests(monkeypatch, tmp_path):
    from panel.engine import DockerEngine
    seen = []
    eng = DockerEngine()
    monkeypatch.setattr(eng, "_run", lambda args, **k: seen.append(args) or (0, ""))
    (tmp_path / "r" / ".git").mkdir(parents=True)
    eng.run_tests("alpine", "true", tmp_path / "r", ".")
    line = next(" ".join(map(str, a)) for a in seen if a[0] == "run")
    assert f"{tmp_path}/r/.git:/src/.git:ro" in line


def test_links_that_leave_the_repository_are_not_followed(panel, admin, repo, tmp_path):
    outside = tmp_path / "origem-admin"                 # o mesmo começo de nome da pasta do clone
    outside.mkdir()
    (outside / "Dockerfile").write_text("FROM alpine\n")
    (outside / ".env.example").write_text("SENHA_DE_FORA=\n")
    (outside / "opsteira.toml").write_text("[app]\nport = 1\n")
    aid = new_app(panel, admin, repo, name="loja")
    base = panel.cfg.data_dir / "repos"
    deploy(panel, aid)
    side = next(p for p in base.iterdir() if p.is_dir())
    twin = side.with_name(side.name + "-admin")
    twin.mkdir()
    (twin / "Dockerfile").write_text("FROM node:22-alpine\nCMD true\n")
    (repo.path / "pasta").symlink_to(twin)
    git(repo.path, "add", "-A")
    repo.commit("atalho")
    panel.update_app(admin, aid, {"context_dir": "pasta"})
    assert deploy(panel, aid)["status"] == "failed"
    from panel import repoconfig
    (repo.path / "opsteira.toml").symlink_to(outside / "opsteira.toml")
    with pytest.raises(repoconfig.ConfigError, match="fora do repositório"):
        repoconfig.load(repo.path)
    (repo.path / "manage.py").symlink_to(outside / "Dockerfile")
    assert not stackbase.Project(repo.path, 3000, "/", True).has("manage.py")


def test_compose_does_not_read_labels_from_outside(tmp_path):
    root = tmp_path / "r"
    root.mkdir()
    compose.missing_env_files({"services": {"web": {"label_file": [str(root / "rotulos")]}}}, root)
    with pytest.raises(compose.ComposeError, match="label_file fora do repositório"):
        compose.missing_env_files({"services": {"web": {"label_file": [str(tmp_path / "segredo")]}}}, root)


def test_only_an_admin_touches_containers_from_outside_the_panel(panel, admin, repo, engine):
    engine.ext["banco-da-empresa"] = {"image": "postgres", "state": "running"}
    aid = new_app(panel, admin, repo, name="loja")
    deploy(panel, aid)
    dev = admin | {"role": "dev"}
    for action in ("stop", "restart"):
        with pytest.raises(PanelError, match="não foi criado pela Opsteira"):
            panel.docker_action(dev, "banco-da-empresa", action)
    assert panel.docker_action(dev, "tb-loja", "restart")["ok"] and panel.docker_action(admin, "banco-da-empresa", "stop")["ok"]


# ------------------------------------------------------------------ endereços que o painel visita
class Answers(BaseHTTPRequestHandler):
    def do_GET(self):  # noqa: N802
        self.server.asked.append((self.path, self.headers.get("Authorization")))
        to = self.server.moves.get(self.path.split("?")[0])
        self.send_response(302 if to else 200)
        if to:
            self.send_header("Location", to)
        self.send_header("Content-Length", "2")
        self.end_headers()
        self.wfile.write(b"ok")

    def log_message(self, *a):
        pass


@pytest.fixture
def web():
    up = []

    def start(**moves):
        s = ThreadingHTTPServer(("127.0.0.1", 0), Answers)
        s.moves, s.asked = moves.pop("moves", {}), []
        threading.Thread(target=s.serve_forever, daemon=True).start()
        up.append(s)
        return s
    yield start
    for s in up:
        s.shutdown()
        s.server_close()


def test_health_check_does_not_leave_the_application(web):
    inside = web()
    app = web(moves={"/fora": f"http://127.0.0.1:{inside.server_port}/admin", "/aqui": "/ok"})
    assert pipelinebase.http_get(app.server_port, "/fora")[0] == 302 and inside.asked == []
    assert pipelinebase.http_get(app.server_port, "/aqui")[:2] == (200, "ok")


@pytest.mark.parametrize("ip", ["127.0.0.1", "10.0.0.5", "169.254.169.254", "::1", "fd00::1", "100.64.0.1"])
def test_an_address_that_turned_internal_is_not_visited(monkeypatch, tmp_path, ip):
    monkeypatch.setattr("panel.gitops.socket.getaddrinfo", lambda host, port, *a, **k: [(2, 1, 6, "", (ip, 0)), (2, 1, 6, "", ("93.184.216.34", 0))])
    monkeypatch.setattr(gitops, "_run", lambda *a, **k: pytest.fail("não podia chamar o git"))
    for call in (lambda u: gitops.sync(u, "tok", "main", tmp_path / "x"), lambda u: gitops.remote_head(u, "", "main"), lambda u: gitops.clone_shallow(u, "", "main", tmp_path / "y")):
        with pytest.raises(gitops.GitError, match="rede interna"):
            call(gitops.Public("https://git.exemplo.com/a/b.git"))


def test_a_public_repository_that_redirects_inside_is_refused(monkeypatch, web):
    """O servidor é liberado como se fosse da internet e manda o git para um endereço interno: ninguém bate lá."""
    inside = web()
    site = web(moves={"/a/b/info/refs": f"http://interno.test:{inside.server_port}/a/b/info/refs?service=git-upload-pack"})
    real = gitops.public_addresses

    def addresses(url):
        return ["127.0.0.1"] if gitops.repo_host(url) == "publico.test" else real(url)
    monkeypatch.setattr(gitops, "public_addresses", addresses)
    monkeypatch.setattr("panel.gitops.socket.getaddrinfo", lambda host, port, *a, **k: [(2, 1, 6, "", ("127.0.0.1", port or 0))])
    monkeypatch.setattr(gitops, "_env", lambda: {"PATH": os.environ["PATH"], "HOME": "/tmp", "GIT_TERMINAL_PROMPT": "0", "no_proxy": "*"})
    with pytest.raises(gitops.GitError, match="rede interna"):
        gitops.remote_head(gitops.Public(f"http://publico.test:{site.server_port}/a/b"), "segredo", "main")
    assert site.asked and inside.asked == []


# ------------------------------------------------------------------ webhook
def test_webhook_refuses_strange_requests_without_filling_the_audit(panel, admin, repo):
    aid = new_app(panel, admin, repo, name="loja")
    for signature in ("", "sha256=00", "sha256=ção", "sha1=x"):
        for provider in ("github", "gitlab"):
            with pytest.raises(PanelError) as e:
                panel.webhook(aid, {"X-Hub-Signature-256": signature, "X-Gitlab-Token": signature, "X-GitHub-Event": "push"}, b"{}", provider)
            assert e.value.status == 401
    with pytest.raises(PanelError):
        panel.webhook(9999, {}, b"{}")
    assert len(panel.db.q("SELECT 1 FROM audit WHERE action='webhook.rejeitado'")) == 1
    secret = panel.get_app(aid)["webhook_secret"]
    for body in (b"[]", b"1", b"null", b"x"):
        with pytest.raises(PanelError, match="payload inválido"):
            panel.webhook(aid, {"X-Gitlab-Token": secret, "X-Gitlab-Event": "Push Hook"}, body, "gitlab")


def test_an_organization_app_that_already_used_ssh_can_still_be_edited(panel, admin, two, http):
    app = two["alfa"]["app"]
    panel.db.x("UPDATE users SET org_admin=1 WHERE username='dev-alfa'")
    t = token(panel, "dev-alfa")
    panel.db.x("UPDATE apps SET repo_url='git@github.com:a/b.git' WHERE id=?", (app,))
    assert req(http, "PATCH", f"/api/apps/{app}", {"repo_url": "git@github.com:a/b.git", "container_port": 5000}, tok=t)[0] == 200
    assert "https://" in req(http, "PATCH", f"/api/apps/{app}", {"repo_url": "git@github.com:a/c.git"}, tok=t)[1]["error"]


def test_apps_an_organization_registered_with_a_token_follow_the_new_rule_once(panel, admin):
    from panel.db import DB
    cid = panel.client_create(admin, {"name": "Alfa"})["id"]
    panel.create_user(admin, "chefe", PW, "dev", client_id=cid, org_admin=True)
    ids = {}
    for name, who, token_ in (("dela", "chefe", "tok"), ("sem-token", "chefe", ""), ("da-equipe", "admin", "tok")):
        ids[name] = panel.create_app(admin, {"name": name, "repo_url": "https://github.com/a/b", "git_token": token_})
        panel.db.x("UPDATE apps SET client_id=?, git_account=0 WHERE id=?", (cid, ids[name]))
        panel.db.x("UPDATE audit SET user=? WHERE action='app.criada' AND target=?", (who, name))
    panel.db.x("DELETE FROM schema_migrations WHERE version=2")
    for _ in range(2):
        db = DB(panel.cfg.db_path)
        assert {n: db.one("SELECT git_account FROM apps WHERE id=?", (i,))["git_account"] for n, i in ids.items()} == {"dela": -1, "sem-token": 0, "da-equipe": 0}
