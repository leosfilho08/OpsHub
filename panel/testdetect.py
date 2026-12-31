"""Acha os testes que um repositório já tem, pela mesma pista que uma pessoa usaria: o arquivo de configuração de cada ferramenta.

Cada detector recebe a pasta (`Project`) e devolve sugestões {name, image, command, opens_app, reason}. Para dar suporte a outra ferramenta,
basta escrever o detector e acrescentá-lo a `DETECTORS`. Nada roda aqui: a pessoa confere a sugestão antes de salvar."""
import json
import re
from collections import Counter
from pathlib import Path
from typing import Any

from . import langversions, stackpython
from .stackdetect import Project
from .words import count

SKIP_DIRS = {"node_modules", "vendor", "dist", "build", "target", "venv", "coverage", "__pycache__", "bin", "obj"}
MAX_DIRS = 60
NAME_MAX = 60                   # o mesmo limite do cadastro do teste
JUNIT = "$REPORT_DIR/junit.xml"


def _suggest(name, image, command, reason, opens_app=False) -> dict[str, Any]:
    return {"name": name, "image": image, "command": command, "reason": reason, "opens_app": opens_app}


def _package(p):
    try:
        pkg = json.loads(p.read("package.json") or "{}")
    except ValueError:
        pkg = {}
    return pkg if isinstance(pkg, dict) else {}


def _pinned(p, pkg, dep, fallback):
    """Versão exata da ferramenta: a imagem com os navegadores precisa ser a mesma do pacote instalado."""
    try:
        lock = json.loads(p.read("package-lock.json") or "{}")["packages"][f"node_modules/{dep}"]["version"]
    except (ValueError, KeyError, TypeError):
        lock = ""
    m = re.search(r"\d+\.\d+\.\d+", lock or str({**(pkg.get("dependencies") or {}), **(pkg.get("devDependencies") or {})}.get(dep, "")))
    return m[0] if m else fallback


def node(p: Project) -> list[Any]:
    if not p.has("package.json"):
        return []
    pkg = _package(p)
    deps = {**(pkg.get("dependencies") or {}), **(pkg.get("devDependencies") or {})}
    script = str((pkg.get("scripts") or {}).get("test") or "")
    install, run = "npm ci" if p.has("package-lock.json") else "npm install", "npm test"
    if p.has("pnpm-lock.yaml"):
        install, run = "npm install -g pnpm@9 && pnpm install --frozen-lockfile", "pnpm test"
    elif p.has("yarn.lock"):
        install, run = "yarn install --frozen-lockfile", "yarn test"
    bun = p.first("bun.lock", "bun.lockb") and not p.first("package-lock.json", "pnpm-lock.yaml", "yarn.lock")
    if bun:
        install, run = "bun install --frozen-lockfile", "bun run test"
    out = []
    if "@playwright/test" in deps:
        ver = _pinned(p, pkg, "@playwright/test", "1.66.0")
        out.append(_suggest("Playwright", f"mcr.microsoft.com/playwright:v{ver}-noble", f"{install} && PLAYWRIGHT_JUNIT_OUTPUT_NAME={JUNIT} npx playwright test --reporter=list,junit", "@playwright/test no package.json", True))
    if "cypress" in deps:
        out.append(_suggest("Cypress", f"cypress/included:{_pinned(p, pkg, 'cypress', '15.0.0')}", f'{install} && npx cypress run --config "baseUrl=$TEST_URL"', "cypress no package.json", True))
    if script and "no test specified" not in script and not re.search(r"playwright|cypress", script):
        if "vitest" in script:
            run = f"npx vitest run --reporter=default --reporter=junit --outputFile.junit={JUNIT}"
        elif script.strip() == "node --test":
            run = f"node --test --test-reporter=spec --test-reporter-destination=stdout --test-reporter=junit --test-reporter-destination={JUNIT}"
        out.append(_suggest("Testes do Bun" if bun else "Testes do Node.js", langversions.BUN if bun else f"node:{langversions.node(p)}-alpine", f"{install} && {run}", f"script test do package.json: {script[:60]}"))
    return out


def python(p: Project) -> list[Any]:
    tests = [f for d in ("tests", "test", ".") for f in (p.root / d).glob("test_*.py") if f.is_file()]
    marker = p.first("pytest.ini", "conftest.py", "tests/conftest.py") or ("tests" if tests else "")
    if p.has("manage.py") and not marker:
        return [_suggest("Testes do Django", f"python:{langversions.python(p)}-slim", f"{_pip(p)} manage.py test", "manage.py")]
    if not marker and "[tool.pytest" not in p.read("pyproject.toml"):
        return []
    return [_suggest("pytest", f"python:{langversions.python(p)}-slim", f"{_pip(p, 'pytest')} -m pytest --junitxml={JUNIT}", count(len(tests), "arquivo test_*.py", "arquivos test_*.py") if tests else marker or "pyproject.toml")]


def _pip(p, *extra) -> str:
    """Instala o que o teste precisa e termina no Python que enxerga isso."""
    if p.has("uv.lock"):
        return f"pip install -q '{stackpython.UV}' && uv run --frozen {' '.join(f'--with {x} ' for x in extra)}python"
    if p.has("poetry.lock"):
        return f"pip install -q '{stackpython.POETRY}' && poetry install -q --no-interaction --no-root && poetry run python"
    files = [f"-r {f}" for f in ("requirements.txt", "requirements-dev.txt", "requirements-test.txt") if p.has(f)]
    if not files and re.search(r"(?m)^\[(project|build-system)\]", p.read("pyproject.toml")):
        files = ["."]
    what = " ".join([*files, *extra])
    return f"pip install -q {what} && python" if what else "python"


def java(p: Project) -> list[Any]:
    if not (p.root / "src/test").is_dir():
        return []
    if p.has("pom.xml"):
        return [_suggest("Testes do Maven", "maven:3.9-eclipse-temurin-21", "mvn -B test", "pom.xml e src/test")]
    if p.first("build.gradle", "build.gradle.kts"):
        return [_suggest("Testes do Gradle", "gradle:8-jdk21", "gradle --no-daemon test", "build.gradle e src/test")]
    return []


def go(p: Project) -> list[Any]:
    if not p.has("go.mod") or not next(p.root.rglob("*_test.go"), None):
        return []
    m = re.search(r"(?m)^go\s+(1\.\d+)", p.read("go.mod"))
    ver = m[1] if m and int(m[1][2:]) >= 21 else "1.23"
    return [_suggest("Testes do Go", f"golang:{ver}-alpine", "go test -v ./...", "go.mod e arquivos _test.go")]


def php(p: Project) -> list[Any]:
    if not p.first("phpunit.xml", "phpunit.xml.dist"):
        return []
    return [_suggest("PHPUnit", "composer:2", f"composer install --no-interaction && vendor/bin/phpunit --log-junit {JUNIT}", "phpunit.xml")]


def ruby(p: Project) -> list[Any]:
    if not (p.has("Gemfile") and (p.root / "spec").is_dir()):
        return []
    return [_suggest("RSpec", "ruby:3.3", "bundle install && bundle exec rspec", "Gemfile e pasta spec")]


def rust(p: Project) -> list[Any]:
    return [_suggest("Testes do Rust", "rust:1-slim", "cargo test", "Cargo.toml")] if p.has("Cargo.toml") else []


def dotnet(p: Project) -> list[Any]:
    found = next((f for f in p.root.glob("*.csproj") if "Microsoft.NET.Test.Sdk" in p.read(f.name)), None)
    return [_suggest("Testes do .NET", "mcr.microsoft.com/dotnet/sdk:8.0", "dotnet test", found.name)] if found else []


DETECTORS = (node, python, java, go, php, ruby, rust, dotnet)


def _folders(root: Path) -> list[Any]:
    """A raiz e até dois níveis de subpastas: cobre os monorepos comuns (apps/web, services/api) sem varrer o projeto inteiro."""
    out, level = [root], [root]
    for _ in range(2):
        level = [d for parent in level for d in sorted(parent.iterdir()) if d.is_dir() and not d.is_symlink() and d.name not in SKIP_DIRS and not d.name.startswith(".")]
        out += level
    return out[:MAX_DIRS]


def distinct(tests) -> list:
    """Os mesmos testes sem nome repetido, que o cadastro recusa: client/ e server/ viram «Testes do Node.js (client)» e «Testes do Node.js (server)»."""
    names = Counter(t["name"].casefold() for t in tests)
    used, out = {n for n, times in names.items() if times == 1}, []
    for t in tests:
        name = t["name"]
        if names[name.casefold()] > 1:
            folder = str(t.get("dir") or ".").strip("/")
            tail = f" ({folder[-30:].lstrip('/')})" if folder not in ("", ".") else ""
            base, n = name[:NAME_MAX - 4 - len(tail)].rstrip() + tail, 1
            name = base
            while name.casefold() in used:
                n += 1
                name = f"{base} {n}"
            used.add(name.casefold())
        out.append({**t, "name": name})
    return out


def detect(root) -> list:
    """Sugestões de todo o repositório, com a pasta e um nome só de cada uma. Uma ferramenta já achada na pasta de cima não se repete embaixo."""
    root, out = Path(root), []
    for folder in _folders(root) if root.is_dir() else ():
        rel = folder.relative_to(root).as_posix()
        for find in DETECTORS:
            for s in find(Project(folder, 0, "/", False)):
                if not any(o["name"] == s["name"] and (o["dir"] == "." or rel.startswith(o["dir"] + "/")) for o in out):
                    out.append({**s, "dir": rel})
    return distinct(out)
