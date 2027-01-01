"""Pacotes aproveitados entre publicações, e o processo inicial que encerra a aplicação sem espera."""
import json
import os

import pytest

from panel import pkgcache, stackdetect
from panel.engine import DockerEngine
from panel.stackbase import GENERATED


def docker_with(answers, seen):
    eng = DockerEngine()

    def run(args, **kw):
        seen.append(args)
        return next((r for k, r in answers.items() if " ".join(args).startswith(k)), (0, ""))
    eng._run = run
    return eng


def test_only_the_generated_dockerfile_gets_the_app_cache():
    text = f"{GENERATED} Python\nFROM python:3.13-slim\nCOPY . .\nRUN pip install --no-cache-dir -r requirements.txt\nRUN useradd app\n"
    out = pkgcache.with_mounts(text, "loja")
    assert "RUN --mount=type=cache,id=opsteira-loja-pip,target=/root/.cache/pip pip install -r requirements.txt" in out and "\nRUN useradd app\n" in out
    assert pkgcache.with_mounts(text.split("\n", 1)[1], "loja") == text.split("\n", 1)[1]
    assert pkgcache.with_mounts(text, "") == text
    assert pkgcache.slug_of("tb/loja:12-abcdef1") == "loja" and pkgcache.slug_of("tb-maquina:ab") == "" == pkgcache.slug_of("postgres:17")


@pytest.mark.parametrize("has, used", [(0, True), (1, False)])
def test_build_uses_the_cache_only_with_buildkit(tmp_path, has, used):
    f, seen = tmp_path / "Dockerfile", []
    f.write_text(f"{GENERATED} Go\nFROM golang\nRUN go mod download && go build -o /out/app .\n")
    assert docker_with({"buildx version": (has, "")}, seen).build("tb/loja:1-abc", tmp_path, f, {})[0]
    path = seen[-1][seen[-1].index("-f") + 1]
    assert (path != str(f)) is used and os.path.exists(path) is not used and "--mount" not in f.read_text()


def test_tests_keep_the_downloads_and_fall_back_when_not_root(tmp_path):
    seen = []
    eng = docker_with({}, seen)
    eng.run_tests("node:24", "npm ci", tmp_path, ".", cache="loja")
    run = next(a for a in seen if a[0] == "run")
    assert "tb-pacotes-loja:/tb-cache" in run and "npm_config_cache=/tb-cache/npm" in run and run[-1].startswith("[ -w /tb-cache ] || unset ") and run[-1].endswith("\nnpm ci")
    eng.run_tests("node:24", "npm ci", tmp_path, ".")
    assert seen[-1][-1] == "npm ci" and not any("tb-pacotes" in x for x in seen[-1])


def test_old_packages_are_dropped_after_a_month():
    seen, made = [], 1793527200          # 01/11/2026, 10:00 UTC
    eng = docker_with({"volume ls": (0, "tb-pacotes-a\n"), "volume inspect": (0, "2026-11-01T10:00:00Z\n")}, seen)
    eng.old_packages(made + 5 * 86400)
    assert seen[-1][:2] == ["volume", "inspect"]
    eng.old_packages(made + 31 * 86400)
    assert seen[-1] == ["volume", "rm", "tb-pacotes-a"]


@pytest.mark.parametrize("image, init", [('null ["node","server.js"]', True), ('["/init"] null', False), ('["/usr/bin/tini","--","/run.sh"] null', False), ('["docker-entrypoint.sh"] ["npm","start"]', True), ('null ["npm","run","init-db"]', True)])
def test_the_app_ends_when_asked(image, init):
    seen = []
    docker_with({"image inspect": (0, image)}, seen).start("tb-loja", "tb/loja:1-a", {}, 1, 1)
    assert ("--init" in seen[-1]) is init


BASE = {"scripts": {"start": "node server.js"}, "dependencies": {"express": "^5"}}


@pytest.mark.parametrize("pkg, files, first", [
    (BASE, {}, True),
    ({**BASE, "scripts": {**BASE["scripts"], "postinstall": "node gera.js"}}, {}, False),
    ({**BASE, "workspaces": ["pacotes/*"]}, {}, False),
    ({**BASE, "dependencies": {"comum": "file:../comum"}}, {}, False),
    ({**BASE, "dependencies": {"@prisma/client": "^6"}}, {}, False),
    (BASE, {".dockerignore": "dist\n"}, False),
    (BASE, {".dockerignore": "node_modules\n*.json\n"}, False),
    (BASE, {".dockerignore": "**/node_modules\n.env\n"}, True),
])
def test_dependencies_are_installed_before_the_code_only_when_safe(tmp_path, pkg, files, first):
    (tmp_path / "package.json").write_text(json.dumps(pkg))
    (tmp_path / "package-lock.json").write_text("{}")
    (tmp_path / "server.js").write_text("require('express')().listen(3000)")
    for name, text in files.items():
        (tmp_path / name).write_text(text)
    made = stackdetect.detect(tmp_path, 3000, "/", True).dockerfile
    assert ("COPY package.json package-lock.json ./\nRUN npm ci\nCOPY . .\n" in made) is first and ("COPY . .\nRUN npm ci\n" in made) is not first
