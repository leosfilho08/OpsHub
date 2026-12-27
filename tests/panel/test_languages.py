"""Linguagens além das primeiras: reconhecimento, linguagem cadastrada pela tela e a explicação de quando não dá para rodar."""
import struct
import time

import pytest

from helpers import new_app
from panel import security, stackdetect as sd
from panel.service import PanelError
from test_firststeps import inspect, make
from test_projectsetup import folder

CSPROJ = '<Project Sdk="{sdk}"><PropertyGroup><TargetFramework>net8.0</TargetFramework>{more}</PropertyGroup></Project>'
WEB = CSPROJ.format(sdk="Microsoft.NET.Sdk.Web", more="")
ELF = b"\x7fELF\x02\x01\x01" + b"\0" * 9 + struct.pack("<HH", 2, 62) + b"\0" * 200
RECIPE = {"name": "Nim", "files": ["*.nimble"], "dockerfile": "FROM nimlang/nim:2.2.0\nCOPY . .\nRUN nim c -o:/srv app.nim\nENV PORT={{PORT}}\nUSER 10001\nHEALTHCHECK CMD wget -qO- http://127.0.0.1:{{PORT}}{{HEALTH}}\nCMD [\"/srv\"]"}

PROJECTS = {
    "dotnet": {"src/Loja/Loja.csproj": WEB, "src/Loja/Program.cs": ""},
    "php": {"public/index.php": "<?php echo 1;", "composer.json": '{"require":{"php":"^8.2"}}'},
    "ruby": {"Gemfile": 'gem "sinatra"\ngem "puma"', "config.ru": "run App"},
    "rust": {"Cargo.toml": '[package]\nname = "api"\n', "src/main.rs": "fn main(){}"},
    "c": {"main.c": "#include <stdio.h>\nint main(){return 0;}"},
    "node": {"package.json": '{"scripts":{"start":"node a.js"}}', "main.c": "int main(){}"},
    "go": {"go.mod": "module x\ngo 1.23", "main.go": "package main"},
}


@pytest.mark.parametrize("stack", PROJECTS)
def test_each_language_gets_a_sound_dockerfile(tmp_path, stack):
    root = folder(tmp_path, PROJECTS[stack])
    found = sd.ensure_dockerfile(root, "Dockerfile", 4000, "/health")
    assert found.id == stack
    text = (root / "Dockerfile").read_text()
    assert "4000" in text and "\nCMD " in text and not security.lint_dockerfile(root / "Dockerfile")


def test_program_built_elsewhere_runs_from_the_release_folder(tmp_path):
    folder(tmp_path, {"Servidor.dpr": "program Servidor;"})
    out = tmp_path / "Linux64" / "Release"
    out.mkdir(parents=True)
    (out / "Servidor").write_bytes(ELF)
    found = sd.detect(tmp_path, 9000)
    assert found.id != "c" and "Linux64/Release" in found.dockerfile and "9000" in found.dockerfile


@pytest.mark.parametrize("files,words", [
    ({"Loja.csproj": CSPROJ.format(sdk="Microsoft.NET.Sdk", more="<UseWindowsForms>true</UseWindowsForms>")}, "Windows"),
    ({"Loja.csproj": CSPROJ.format(sdk="Microsoft.NET.Sdk", more="<UseWPF>true</UseWPF>")}, "Windows"),
    ({"Loja.csproj": "<Project><PropertyGroup><TargetFrameworkVersion>v4.8</TargetFrameworkVersion></PropertyGroup></Project>"}, "Windows"),
    ({"Loja.dpr": "program Loja; uses Vcl.Forms;", "Tela.dfm": "object Form1"}, "telas do Windows"),
    ({"Loja.vbp": "Type=Exe"}, "Visual Basic 6"),
])
def test_what_does_not_run_on_linux_is_explained(tmp_path, files, words):
    root = folder(tmp_path, files)
    why = sd.why_not(root)
    assert sd.detect(root) is None and words in why["title"] and len(why["text"]) > 40


def test_unknown_project_without_a_known_reason(tmp_path):
    assert sd.why_not(folder(tmp_path, {"leia.txt": "oi"})) is None


def test_guide_and_pipeline_say_why(panel, admin, tmp_path):
    repo = make(tmp_path, {"Loja.dpr": "program Loja; uses Vcl.Forms;", "Tela.dfm": "object Form1"})
    r = inspect(panel, admin, repo)
    assert not r["found"] and "Windows" in r["why_not"]["title"]
    did = panel.start_deploy("t", panel.create_app(admin, {"name": "loja", "repo_url": str(repo.path)}))
    assert panel.wait_idle(30)
    d = panel.deployment_view(did)
    assert d["status"] == "failed" and d["diagnosis"]["matched"] == "not_linux" and "Windows" in d["diagnosis"]["cause"]


def test_registered_language_is_used_by_guide_and_pipeline(panel, admin, engine, tmp_path):
    repo = make(tmp_path, {"loja.nimble": "", "app.nim": "echo 1"})
    assert not inspect(panel, admin, repo)["found"]
    saved = panel.recipe_save(admin, RECIPE)
    assert saved["warnings"] == [] and inspect(panel, admin, repo)["stack"]["name"] == "Nim"
    aid = panel.create_app(admin, {"name": "loja", "repo_url": str(repo.path), "container_port": 5000, "health_path": "/health"})
    did = panel.start_deploy("t", aid)
    assert panel.wait_idle(30) and panel.deployment_view(did)["status"] == "success"
    log = panel.db.one("SELECT log FROM stages WHERE deployment_id=? AND name='preflight'", (did,))["log"]
    assert "http://127.0.0.1:5000/health" in log and "{{" not in log
    panel.recipe_save(admin, {**RECIPE, "name": "Nim 2"}, saved["id"])
    assert [r["name"] for r in panel.languages(admin)["recipes"]] == ["Nim 2"]
    panel.recipe_remove(admin, saved["id"])
    assert not inspect(panel, admin, repo)["found"]


def test_registered_language_wins_over_the_builtin(tmp_path):
    root = folder(tmp_path, PROJECTS["node"])
    recipe = {**RECIPE, "id": "x", "files": ["package.json"], "name": "Bun"}
    assert sd.detect(root, recipes=[recipe]).name == "Bun" and sd.detect(root).id == "node"


@pytest.mark.parametrize("bad", [{"name": ""}, {"files": []}, {"files": ["*"]}, {"files": ["../x"]}, {"files": ["/etc/passwd"]}, {"dockerfile": "RUN x"}, {"dockerfile": "FROM x\n" + "#" * 21000 + "\nCMD x"}])
def test_registering_refuses_nonsense(panel, admin, bad):
    with pytest.raises(PanelError):
        panel.recipe_save(admin, {**RECIPE, **bad})
    assert panel.recipes() == []


def test_only_admin_registers(panel, admin):
    dev = {"username": "d", "role": "dev", "client_id": None}
    with pytest.raises(PanelError):
        panel.recipe_save(dev, RECIPE)
    assert panel.languages(dev)["examples"] == [] and panel.languages(admin)["examples"]
    with pytest.raises(PanelError, match="já existe"):
        panel.recipe_save(admin, RECIPE)
        panel.recipe_save(admin, {**RECIPE, "name": "nim"})


def test_recognizing_is_quick_even_in_a_big_repository(tmp_path):
    for i in range(3000):
        f = tmp_path / f"pasta{i % 60}" / f"arquivo{i}.txt"
        f.parent.mkdir(exist_ok=True)
        f.write_text("x")
    start = time.perf_counter()
    assert sd.detect(tmp_path, recipes=[{**RECIPE, "id": str(i)} for i in range(40)]) is None and sd.why_not(tmp_path) is None
    assert time.perf_counter() - start < 1.5


def test_own_dockerfile_never_goes_through_detection(panel, admin, repo, monkeypatch):
    monkeypatch.setattr(sd, "detect", lambda *a, **k: pytest.fail("não deveria procurar a tecnologia"))
    did = panel.start_deploy("t", new_app(panel, admin, repo))
    assert panel.wait_idle(30) and panel.deployment_view(did)["status"] == "success"
