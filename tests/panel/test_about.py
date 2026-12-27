"""Configurações, Sobre: quem vê o quê, de onde vêm as versões e o que nunca pode sair."""
import json
import socket
import subprocess
from pathlib import Path

import pytest

from helpers import ADMIN_PW
from panel import __version__, about
from test_clientaccess import http, req  # noqa: F401  (http é uma fixture)

CODE = Path(__file__).resolve().parents[2]
PW = "Senha-Forte-123"


@pytest.fixture
def people(panel, admin):
    org = panel.client_create(admin, {"name": "Alfa"})["id"]
    for name, role, client in (("leitora", "viewer", None), ("dev-casa", "dev", None), ("dev-alfa", "dev", org)):
        panel.create_user(admin, name, PW, role, client_id=client)
    return {name: panel.auth(panel.login(name, PW)[0]) for name in ("leitora", "dev-casa", "dev-alfa")}


@pytest.mark.parametrize("name", ["leitora", "dev-casa", "dev-alfa"])
def test_only_the_administrator_gets_versions(panel, admin, people, name):
    r = panel.about(people[name])
    assert "panel" not in r and all("version" not in t for t in r["made_with"])
    assert __version__ not in json.dumps(r) and panel.about(admin)["made_with"][0]["version"] not in json.dumps(r)
    assert [t["name"] for t in r["made_with"]] == [t["name"] for t in panel.about(admin)["made_with"]]


def test_only_the_administrator_gets_the_number_beside_the_logo(http, panel, people):  # noqa: F811
    got = {name: req(http, "GET", "/api/me", tok=panel.login(name, pw)[0])[1].get("version") for name, pw in (("admin", ADMIN_PW), *((n, PW) for n in people))}
    assert got == {"admin": __version__, "leitora": None, "dev-casa": None, "dev-alfa": None}


def test_the_administrator_sees_what_is_installed(panel, admin):
    r = panel.about(admin)
    seen = {t["id"]: t["version"] for t in r["made_with"]}
    package = json.loads((CODE / "ui/package.json").read_text(encoding="utf-8"))
    assert r["panel"]["version"] == __version__ and r["panel"]["date"]
    assert seen["typescript"] == package["devDependencies"]["typescript"] and seen["caddy"] == "2.0.0-fake" and seen["docker"] == "1.0"
    assert all(seen[k] for k in ("python", "fastapi", "uvicorn", "sqlite", "git", "codemirror", "xterm"))


def test_nothing_identifies_the_server(panel, admin):
    text = json.dumps(panel.about(admin))
    assert socket.gethostname() not in text and str(panel.cfg.data_dir) not in text and str(CODE) not in text and "admin" not in text


def test_docker_and_caddy_stopped(panel, admin):
    panel.engine.docker_ok = False
    panel.which_fn = lambda name: None
    seen = {t["id"]: t["version"] for t in panel.about(admin)["made_with"]}
    assert seen["docker"] == seen["caddy"] == "" and seen["python"]


def test_versions_are_read_once_in_a_while(panel, admin, monkeypatch):
    reads = []
    real = panel._read_versions
    monkeypatch.setattr(panel, "_read_versions", lambda: reads.append(1) or real())
    panel.about(admin)
    panel.about(admin)
    assert len(reads) == 1


def test_links_come_from_where_the_panel_was_downloaded(panel, admin, tmp_path):
    subprocess.run(["git", "init", "-q", "-b", "develop", str(tmp_path / "x")], check=True)
    panel.update_root = tmp_path / "x"
    assert panel.about(admin)["project"] == {"home": "", "manual": ""}
    subprocess.run(["git", "remote", "add", "origin", "https://ana:segredo@git.example/ana/painel.git"], cwd=tmp_path / "x", check=True)
    assert panel.about(admin)["project"]["home"] == "https://git.example/ana/painel"


def test_needs_a_login(http):  # noqa: F811
    assert req(http, "GET", "/api/about")[0] == 401


def test_every_logo_exists_and_has_a_license():
    logos = [logo for *_, logo in about.MADE_WITH if logo]
    assert all((CODE / "panel/static/img" / f"{logo}.svg").is_file() for logo in logos)
    own = {p.name for p in (CODE / "panel/static/img/about").glob("*.svg")}
    text = (CODE / "panel/static/img/about/LICENCAS.txt").read_text(encoding="utf-8")
    assert own == {logo.partition("/")[2] + ".svg" for logo in logos if logo.startswith("about/")} and all(name in text for name in own)


@pytest.mark.parametrize("text, version", [("git version 2.43.0\n", "2.43.0"), ("v2.10.2 h1:abc=", "2.10.2"), ("27.5.1", "27.5.1"), ("sem número", ""), (None, "")])
def test_only_the_number(text, version):
    assert about.number(text) == version
