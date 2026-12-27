"""Repositório sem Dockerfile: a tecnologia é reconhecida e um Dockerfile é gerado só para o build."""
import json

import pytest

from helpers import deploy, new_app
from panel import devsecops, security, stackdetect

PKG = {"name": "x", "scripts": {"start": "node server.js"}}


def make(tmp_path, files):
    for name, text in files.items():
        f = tmp_path / name
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(text)
    return tmp_path


def tool(name, version="1", **scripts):
    return {"package.json": json.dumps({"scripts": scripts, "devDependencies": {name: version}})}


ANGULAR = tool("@angular/core", start="ng serve", build="ng build")
CASES = {
    "node com start": ({"package.json": json.dumps(PKG)}, "node", '["npm", "start"]'),
    "node só com main": ({"package.json": '{"main": "api.js"}', "api.js": ""}, "node", '["node", "api.js"]'),
    "vite": ({"package.json": json.dumps({"scripts": {"build": "vite build"}, "devDependencies": {"vite": "5"}})}, "node-site", "/app/dist"),
    "create-react-app": ({"package.json": json.dumps({"scripts": {"build": "b", "start": "s"}, "dependencies": {"react-scripts": "5"}})}, "node-site", "/app/build"),
    "vite com start de desenvolvimento": ({"package.json": json.dumps({"scripts": {"build": "tsc && vite build", "start": "vite --host"}, "devDependencies": {"vite": "8"}}), "vite.config.ts": "build: { outDir: './site' }"}, "node-site", "/app/site "),
    "vite com servidor próprio": ({"package.json": json.dumps({"scripts": {"build": "vite build", "start": "node server.js"}, "devDependencies": {"vite": "8"}})}, "node", '["npm", "start"]'),
    "angular": ({**ANGULAR, "angular.json": json.dumps({"projects": {"loja": {"architect": {"build": {"builder": "@angular/build:application", "options": {}}}}}})}, "node-site", "/app/dist/loja/browser "),
    "angular antigo": ({**ANGULAR, "angular.json": json.dumps({"projects": {"loja": {"architect": {"build": {"builder": "@angular-devkit/build-angular:browser", "options": {"outputPath": "dist"}}}}}})}, "node-site", "/app/dist "),
    "angular com servidor": ({**ANGULAR, "angular.json": json.dumps({"projects": {"loja": {"architect": {"build": {"builder": "@angular/build:application", "options": {"outputMode": "server", "ssr": {"entry": "x"}}}}}}})}, "node",
                             '["node", "dist/loja/server/server.mjs"]'),
    "astro": ({**tool("astro", start="astro dev", build="astro build"), "astro.config.mjs": "export default {}"}, "node-site", "error_page 404 /404.html"),
    "astro com servidor": ({**tool("astro", start="astro dev"), "astro.config.mjs": "import node from '@astrojs/node'"}, "node", '["node", "dist/server/entry.mjs"]'),
    "docusaurus": (tool("@docusaurus/core", start="docusaurus start", build="docusaurus build"), "node-site", "/app/build "),
    "sveltekit novo": ({**tool("@sveltejs/kit", "^3.2.0", build="vite build"), "vite.config.ts": "import adapter from '@sveltejs/adapter-auto'"}, "node", "@sveltejs/adapter-node@6 && sed"),
    "sveltekit estático": ({**tool("@sveltejs/kit", build="vite build"), "svelte.config.js": "import a from '@sveltejs/adapter-static'; a({pages: 'site', fallback: '200.html'})"}, "node-site", "cp site/200.html site/index.html"),
    "sveltekit com node": ({**tool("@sveltejs/kit", build="vite build"), "svelte.config.js": "import a from '@sveltejs/adapter-node'"}, "node", '["node", "build"]'),
    "nuxt": (tool("nuxt", "^4", build="nuxt build"), "node", '["node", ".output/server/index.mjs"]'),
    "nuxt estático": (tool("nuxt", "^4", build="nuxt generate"), "node-site", "/app/.output/public "),
    "bun": ({"package.json": json.dumps({"module": "src/index.js", "dependencies": {"elysia": "1"}}), "bun.lock": "", "src/index.ts": "new Elysia().listen(3000)"}, "node", '["bun", "src/index.ts"]'),
    "bun com start": ({"package.json": json.dumps({"scripts": {"start": "bun run src/x.ts"}})}, "node", "FROM oven/bun:"),
    "uv": ({"pyproject.toml": "[project]\nname='x'\n", "uv.lock": "", "main.py": "app = FastAPI()\n"}, "python", "uv sync --frozen --no-dev --no-install-project"),
    "poetry": ({"pyproject.toml": "[tool.poetry]\npackage-mode = false\n", "poetry.lock": "", "app.py": "app = Flask(__name__)\n"}, "python", "poetry install --only main --no-interaction --no-cache --no-root\n"),
    "fastapi": ({"requirements.txt": "fastapi", "main.py": "from fastapi import FastAPI\napi = FastAPI()\n"}, "python", '"main:api"'),
    "flask em módulo": ({"app/main.py": "app = Flask(__name__)\n", "pyproject.toml": "[project]\nname='x'\n"}, "python", '"app.main:app"'),
    "django": ({"manage.py": "os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'loja.settings')"}, "python", '"loja.wsgi:application"'),
    "script python": ({"main.py": "print(1)"}, "python", '["python", "main.py"]'),
    "spring boot": ({"pom.xml": "<artifactId>spring-boot-starter-web</artifactId>"}, "java", "--server.port=4000"),
    "go": ({"go.mod": "module x\n\ngo 1.22\n", "main.go": "package main\n"}, "go", "golang:1.22-alpine"),
    "go em cmd/": ({"go.mod": "module x\n", "cmd/api/main.go": "package main\n"}, "go", "./cmd/api"),
    "html puro": ({"index.html": "<h1>oi</h1>"}, "static", "listen 4000;"),
    "html em public/": ({"public/index.html": "<h1>oi</h1>"}, "static", "COPY public "),
}


@pytest.mark.parametrize("files,stack_id,expected", CASES.values(), ids=CASES.keys())
def test_detects_stack_and_generates_a_dockerfile_that_passes_the_panel_lint(tmp_path, files, stack_id, expected):
    ctx = make(tmp_path, files)
    s = stackdetect.ensure_dockerfile(ctx, "Dockerfile", 4000, "/health")
    assert s.id == stack_id and expected in s.dockerfile
    assert security.lint_dockerfile(ctx / "Dockerfile") == []      # sem root, com HEALTHCHECK e versão fixa
    refs, unresolved = devsecops.dockerfile_refs(ctx / "Dockerfile")
    assert refs and not unresolved
    assert ".git" in (ctx / ".dockerignore").read_text().split()


@pytest.mark.parametrize("files", [{}, {"README.md": "oi"}, {"package.json": "não é json"}, {"package.json": "[]"}, {"package.json": '{"name": "sem-nada-para-rodar"}'}])
def test_unknown_project_is_not_guessed(tmp_path, files):
    assert stackdetect.ensure_dockerfile(make(tmp_path, files), "Dockerfile", 3000, "/health") is None
    assert not (tmp_path / "Dockerfile").exists()


def test_never_replaces_a_file_or_follows_a_link(tmp_path):
    ctx = make(tmp_path / "a", {"package.json": json.dumps(PKG), "Dockerfile": "FROM meu:1\n", ".dockerignore": "x\n"})
    assert stackdetect.ensure_dockerfile(ctx, "Dockerfile", 3000, "/health") is None
    assert (ctx / "Dockerfile").read_text() == "FROM meu:1\n"
    ctx = make(tmp_path / "b", {"package.json": json.dumps(PKG)})
    (ctx / "Dockerfile").symlink_to(tmp_path / "fora.txt")
    assert stackdetect.ensure_dockerfile(ctx, "Dockerfile", 3000, "/health") is None and not (tmp_path / "fora.txt").exists()
    assert stackdetect.ensure_dockerfile(make(tmp_path / "c", {"package.json": json.dumps(PKG)}), "docker/Prod.Dockerfile", 3000, "/health") is None


def test_worker_has_no_port_nor_http_healthcheck(tmp_path):
    s = stackdetect.detect(make(tmp_path, {"main.py": "print(1)"}), web=False)
    assert "EXPOSE" not in s.dockerfile and "HEALTHCHECK" not in s.dockerfile


@pytest.mark.parametrize("declared,expected", [("1.9", "1.23"), ("1.21", "1.21"), ("1.24.2", "1.24")])
def test_go_version_is_compared_numerically(tmp_path, declared, expected):
    ctx = make(tmp_path, {"go.mod": f"module exemplo\n\ngo {declared}\n", "main.go": "package main\n"})
    stack = stackdetect.detect(ctx)
    assert f"FROM golang:{expected}-alpine" in stack.dockerfile


def test_pipeline_publishes_repo_without_dockerfile_and_then_respects_the_one_committed(panel, admin, repo):
    repo.commit("sem dockerfile", **{"Dockerfile": None, "package.json": json.dumps(PKG), "server.js": ""})
    aid = new_app(panel, admin, repo)
    d = deploy(panel, aid)
    log = next(s["log"] for s in d["stages"] if s["name"] == "preflight")
    assert d["status"] == "success", d["note"]
    assert "detectei Node.js (por package.json)" in log and "FROM node:22-alpine" in log
    repo.commit("agora com o meu", Dockerfile="FROM node:20-alpine\nHEALTHCHECK CMD true\nUSER node\nCMD [\"node\"]\n")
    d = deploy(panel, aid)
    log = next(s["log"] for s in d["stages"] if s["name"] == "preflight")
    assert d["status"] == "success" and "detectei" not in log and "node:20-alpine" in log
