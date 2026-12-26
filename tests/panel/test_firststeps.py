"""Primeiro acesso guiado: leitura do repositório e andamento calculado do estado real."""
import json
import os

import pytest

from helpers import Repo, deploy, git, new_app
from panel import firststeps as fs
from panel.service import PanelError


def make(tmp_path, files, name="projeto"):
    r = Repo(tmp_path / name)
    (r.path / "Dockerfile").unlink()
    for path, text in files.items():
        f = r.path / path
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(text)
    r.commit("arquivos")
    return r


def inspect(panel, admin, r, **d):
    return panel.repo_inspect(admin, {"repo_url": str(r.path), **d})


@pytest.mark.parametrize("text,url,branch", [
    ("github.com/ana/loja", "https://github.com/ana/loja", ""),
    ("https://github.com/ana/loja/tree/dev/api", "https://github.com/ana/loja", "dev"),
    ("https://github.com/ana/loja/pulls?q=1", "https://github.com/ana/loja", ""),
    ("https://gitlab.com/time/sub/loja/-/tree/main?ref=x", "https://gitlab.com/time/sub/loja", "main"),
    (" https://github.com/ana/loja.git/ ", "https://github.com/ana/loja.git", ""),
    ("git@github.com:ana/loja.git", "git@github.com:ana/loja.git", ""),
])
def test_address_copied_from_the_browser_is_understood(text, url, branch):
    assert fs.clean_repo_url(text) == (url, branch)


def test_name_comes_from_the_repository_and_never_repeats():
    assert fs.suggest_name("https://github.com/ana/Minha_Loja.git", set()) == "minha-loja"
    assert fs.suggest_name("https://github.com/ana/loja", {"loja", "loja-2"}) == "loja-3"
    assert fs.suggest_name("git@github.com:ana/x.git", set()) == "minha-app"


def test_node_project_is_read_without_asking_anything(panel, admin, tmp_path):
    r = make(tmp_path, {
        "package.json": json.dumps({"scripts": {"start": "node server.js", "test": "node --test"}, "dependencies": {"express": "4"}}),
        "server.js": "const porta = process.env.PORT || 4000;\napp.get('/healthz', ok);\napp.listen(porta);\n",
        "test/a.test.js": "fetch('/health')",
        ".env.example": "# exemplo\nPORT=4000\nLOG_LEVEL=info # nivel\nJWT_SECRET=troque-me\nDATABASE_URL=postgres://u:p@localhost/x\n",
    })
    o = inspect(panel, admin, r)
    assert o["found"] and o["stack"]["name"] == "Node.js" and not o["dockerfile"] and o["kind"] == "web"
    assert (o["container_port"], o["health_path"], o["branch"], o["name"]) == (4000, "/healthz", "main", "projeto")
    assert o["test"] == {"image": "node:22-alpine", "command": "npm install && npm test"}
    env = {e["key"]: e for e in o["env"]}
    assert set(env) == {"LOG_LEVEL", "JWT_SECRET", "DATABASE_URL"}
    assert env["LOG_LEVEL"]["value"] == "info" and env["JWT_SECRET"]["value"] == "" and env["JWT_SECRET"]["secret"] and env["JWT_SECRET"]["make"] == "chave"
    assert env["DATABASE_URL"]["database"] == "postgres" and env["DATABASE_URL"]["value"] == ""


def test_dockerfile_tells_port_and_health(panel, admin, tmp_path):
    r = make(tmp_path, {"Dockerfile": "FROM x\nEXPOSE 8000\nHEALTHCHECK --interval=30s \\\n  CMD curl -f http://localhost:8000/status || exit 1\n"})
    o = inspect(panel, admin, r)
    assert o["dockerfile"] and o["stack"] is None and (o["container_port"], o["health_path"], o["port_found"]) == (8000, "/status", True)


def test_project_inside_a_folder_is_chosen_and_two_are_offered(panel, admin, tmp_path):
    one = make(tmp_path, {"backend/go.mod": "module x\ngo 1.23\n", "backend/main.go": "package main\n"}, "um")
    assert inspect(panel, admin, one)["context_dir"] == "backend"
    two = make(tmp_path, {"api/requirements.txt": "flask", "api/app.py": "app = Flask(__name__)", "web/index.html": "<h1>oi</h1>"}, "dois")
    o = inspect(panel, admin, two)
    assert not o["found"] and [f["path"] for f in o["folders"]] == ["api", "web"]
    assert inspect(panel, admin, two, context_dir="web")["stack"]["name"].startswith("Site estático")


def test_compose_and_unknown_projects(panel, admin, tmp_path):
    c = make(tmp_path, {"compose.yaml": "services:\n  web:\n    image: nginx\n    ports: ['8080:80']\n"}, "comp")
    assert (o := inspect(panel, admin, c))["kind"] == "compose" and o["compose"]
    u = make(tmp_path, {"leia.md": "nada"}, "nada")
    assert not inspect(panel, admin, u)["found"]


def test_folder_and_links_never_leave_the_repository(panel, admin, tmp_path):
    (tmp_path / "fora").mkdir()
    (tmp_path / "fora" / "index.html").write_text("segredo")
    (tmp_path / "fora" / ".env.example").write_text("SEGREDO_DO_SERVIDOR=1")
    r = make(tmp_path, {"index.html": "ok"})
    os.symlink(tmp_path / "fora", r.path / "atalho")
    os.symlink(tmp_path / "fora" / ".env.example", r.path / ".env.example")
    git(r.path, "add", "-A"), git(r.path, "commit", "-q", "-m", "links")
    for folder in ("../fora", "atalho", str(tmp_path / "fora")):
        o = inspect(panel, admin, r, context_dir=folder)
        assert o["context_dir"] == "." and o["env"] == []


def test_problems_are_explained_in_plain_words(panel, admin, tmp_path):
    for bad in ("", "minha loja", "--upload-pack=x", "ftp://x/y"):
        with pytest.raises(PanelError, match="endereço completo"):
            panel.repo_inspect(admin, {"repo_url": bad})
    with pytest.raises(PanelError) as e:
        panel.repo_inspect(admin, {"repo_url": str(tmp_path / "nao-existe")})
    assert e.value.extra["kind"] == "address" and "fatal" not in str(e.value)
    assert fs.explain_git("fatal: could not read Username for 'https://github.com'")[1] == "auth"
    empty = tmp_path / "vazio"
    empty.mkdir()
    git(empty, "init", "-q")
    with pytest.raises(PanelError, match="vazio"):
        panel.repo_inspect(admin, {"repo_url": str(empty)})


def test_inspect_needs_dev_and_leaves_nothing_behind(panel, admin, repo):
    panel.create_user(admin, "vera", "Viewer-Senha-123", "viewer")
    with pytest.raises(PanelError):
        panel.repo_inspect(panel.db.one("SELECT * FROM users WHERE username='vera'"), {"repo_url": str(repo.path)})
    inspect(panel, admin, repo)
    assert not panel.db.q("SELECT id FROM apps") and not any(panel.cfg.repos_dir.iterdir())


def test_progress_follows_the_real_state(panel, admin, repo):
    o = panel.onboarding(admin)
    steps = {s["key"]: s["done"] for s in o["steps"]}
    assert steps["app"] is False and steps["deploy"] is False and not o["complete"] and not o["published"]
    for k, v in (("public_url", "https://painel.exemplo.com.br"), ("smtp_host", "smtp.exemplo.com.br"), ("panel_last_backup", "123456")):
        panel.db.set_setting(k, v)
    panel.db.x("UPDATE users SET totp_enabled=1 WHERE role='admin'")
    steps = {s["key"]: s["done"] for s in panel.onboarding(admin)["steps"]}
    assert steps["url"] and steps["notify"] and steps["backup"] and steps["2fa"] and not steps["app"]
    aid = new_app(panel, admin, repo)
    o = panel.onboarding(admin)
    assert o["pending_app"] == {"id": aid, "name": "demo-app"} and next(s for s in o["steps"] if s["key"] == "deploy")["link"] == f"#/start/app/{aid}"
    assert deploy(panel, aid)["status"] == "success"
    o = panel.onboarding(admin)
    assert o["published"] and o["pending_app"] is None and o["complete"]


def test_client_sees_only_its_own_progress(panel, admin, repo):
    deploy(panel, new_app(panel, admin, repo))
    cid = panel.client_create(admin, {"name": "Colégio"})["id"]
    panel.create_user(admin, "caio", "Cliente-Senha-123", "dev", client_id=cid)
    o = panel.onboarding(panel.db.one("SELECT * FROM users WHERE username='caio'"))
    assert [s["key"] for s in o["steps"]] == ["app", "deploy"] and not o["published"]


def test_guide_opens_by_itself_only_once_and_only_without_apps(panel, admin, repo):
    assert panel.guide_first(admin)
    panel.create_user(admin, "vera", "Viewer-Senha-123", "viewer")
    panel.create_user(admin, "davi", "Dev-Senha-12345", "dev")
    who = {u["username"]: u for u in panel.db.q("SELECT * FROM users")}
    assert not panel.guide_first(who["vera"]) and panel.guide_first(who["davi"])
    panel.onboarding_seen(admin)
    assert not panel.guide_first(admin) and panel.guide_first(who["davi"])
    new_app(panel, admin, repo)
    assert not panel.guide_first(who["davi"])


def test_dismiss_is_admin_only_and_audited(panel, admin):
    panel.create_user(admin, "vera", "Viewer-Senha-123", "viewer", "")
    with pytest.raises(PanelError):
        panel.onboarding_dismiss(panel.db.one("SELECT * FROM users WHERE username='vera'"))
    assert not panel.onboarding(admin)["dismissed"]
    panel.onboarding_dismiss(admin)
    assert panel.onboarding(admin)["dismissed"] and panel.db.one("SELECT 1 FROM audit WHERE action='onboarding.ocultado'")
