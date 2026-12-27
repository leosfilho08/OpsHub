"""O logo de cada item nas listas: a tecnologia lida do código já baixado, ou o aplicativo do Catálogo."""
import json
from pathlib import Path

import pytest

from panel import apptech

CODE = Path(__file__).resolve().parents[2]
NODE = {"package.json": "{}"}


def pkg(*deps):
    return {"package.json": json.dumps({"dependencies": dict.fromkeys(deps, "1")})}


def write(folder, files):
    for name, text in files.items():
        (folder / name).parent.mkdir(parents=True, exist_ok=True)
        (folder / name).write_text(text)


@pytest.mark.parametrize("files, tech", [
    (NODE, "node"), ({"package.json": "não é json"}, "node"), ({"package.json": "[]"}, "node"), ({**NODE, "bun.lock": ""}, "bun"),
    (pkg("react", "next"), "next"), (pkg("react"), "react"), (pkg("@angular/core"), "angular"),
    ({"requirements.txt": "Flask==3\n"}, "flask"), ({"requirements.txt": "flaskish\n"}, "python"), ({"manage.py": "", **NODE}, "django"), ({"artisan": "", **NODE}, "laravel"),
    ({"pom.xml": "<g>org.springframework.boot</g>"}, "spring"), ({"build.gradle": ""}, "java"), ({"Gemfile": "gem 'rails'"}, "rails"), ({"go.mod": ""}, "go"),
    ({"loja.csproj": ""}, "dotnet"), ({"index.html": ""}, "html"),
    ({"Dockerfile": "FROM --platform=linux/amd64 golang:1.23 AS b\nFROM alpine\n"}, "go"), ({"Dockerfile": "FROM alpine\n"}, "docker"), ({"compose.yaml": ""}, "docker"), ({"leia.txt": ""}, "")])
def test_the_code_tells_the_technology(tmp_path, files, tech):
    write(tmp_path, files)
    assert apptech.recognize(tmp_path) == tech


def test_every_technology_has_a_name_and_a_logo():
    logos = {p.stem for p in (CODE / "panel/static/img/tech").glob("*.svg")}
    known = {t for _, t in (*apptech.NODE, *apptech.IMAGES)} | set(apptech.PYTHON)
    assert set(apptech.NAMES) == logos and known <= logos


def test_the_list_brings_the_logo_and_reads_the_folder_once(panel, admin, monkeypatch):
    aid = panel.db.x("INSERT INTO apps(name,slug,repo_url,branch,context_dir,dockerfile,host_port,webhook_secret,created_at) VALUES('loja','loja','https://x.example/loja.git','main','api','Dockerfile',23999,'s',1)")
    one = lambda: next(a for a in panel.apps_with_faces(admin) if a["id"] == aid)["face"]       # noqa: E731
    assert one() == {"name": "", "logo": ""}                # nada baixado ainda
    write(panel.cfg.repos_dir / "loja" / "api", {"go.mod": ""})
    assert one() == {"name": "Go", "logo": "/img/tech/go.svg"}
    monkeypatch.setattr(apptech, "recognize", lambda *a: pytest.fail("leu a pasta de novo"))
    assert one()["name"] == "Go"


def test_a_folder_outside_the_repository_is_not_read(panel, admin, tmp_path):
    write(tmp_path / "fora", {"go.mod": ""})
    (panel.cfg.repos_dir / "loja").mkdir(parents=True)
    (panel.cfg.repos_dir / "loja" / "api").symlink_to(tmp_path / "fora")
    assert panel.app_tech({"id": 1, "slug": "loja", "context_dir": "api", "dockerfile": "Dockerfile"}, 1) == ""


def test_what_came_from_the_store_uses_its_logo(panel, admin):
    sid = panel.db.x("INSERT INTO catalog_sources(name,kind,url,enabled,builtin) VALUES('loja','portainer','https://loja.example',1,0)")
    panel.db.x("INSERT INTO catalog_items(source_id,key,title,logo) VALUES(?,'wiki','Wiki','https://loja.example/w.png')", (sid,))
    a = {"id": 1, "slug": "w", "context_dir": ".", "dockerfile": "Dockerfile", "store_item": "loja/wiki"}
    panel.db.x("INSERT INTO databases(name,engine,container,volume,db_password,port,status,created_at,store_item) VALUES('b','postgres','c','v','p',1,'error',1,'loja/wiki'),('d','mongo','e','v2','p',2,'error',1,'')")
    face = panel._face(a, 1, panel.store_logos())
    assert face["name"] == "Wiki" and face["logo"].startswith("/api/catalog/logo/")
    assert {d["name"]: d["logo"] for d in panel.databases(admin)} == {"b": face["logo"], "d": "/img/catalog/mongodb.svg"}
