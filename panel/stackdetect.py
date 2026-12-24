"""Detecção de stack: quando o repositório não tem Dockerfile, descobre a tecnologia pelos arquivos e gera um.

A ordem de `DETECTORS` é a ordem de decisão. Cada detector recebe um `Project` e devolve um `Stack`, ou None se não reconhecer o projeto;
para dar suporte a outra tecnologia, basta escrever o detector e acrescentá-lo à lista.
O Dockerfile gerado vale só para aquele build (não é enviado ao repositório). Quando o repositório tem o seu, é sempre o dele que vale.
"""
import json
import re
from dataclasses import dataclass
from pathlib import Path

DOCKERIGNORE = ".git\n.env\n.env.*\nnode_modules\n__pycache__\n*.pyc\n.venv\nvenv\ntarget\n.next\n*.log\n"
MAX_READ = 256 * 1024


@dataclass(frozen=True)
class Stack:
    id: str
    name: str        # como aparece para as pessoas
    reason: str      # arquivo que levou à conclusão
    dockerfile: str


class Project:
    """Leitura segura da pasta do código, com o que o Dockerfile precisa saber da aplicação."""

    def __init__(self, root: Path, port: int, health_path: str, web: bool):
        self.root, self.port, self.health, self.web = Path(root), int(port or 3000), health_path or "/", web

    def has(self, name):
        p = self.root / name
        return p.is_file() and not p.is_symlink()

    def first(self, *names):
        return next((n for n in names if self.has(n)), None)

    def read(self, name):
        if not self.has(name):
            return ""
        with open(self.root / name, "rb") as f:
            return f.read(MAX_READ).decode("utf-8", "ignore")

    def footer(self, user, probe, cmd):
        """Final comum a todas as imagens: versão, porta, usuário sem privilégios, health check e comando."""
        out = ["ARG APP_VERSION=dev", f"ENV APP_VERSION=$APP_VERSION PORT={self.port}", f"USER {user}"]
        if self.web:
            out += [f"EXPOSE {self.port}", f"HEALTHCHECK --interval=30s --timeout=3s --start-period=20s CMD {probe}"]
        return "\n".join(out + ["CMD " + json.dumps(cmd)]) + "\n"

    @property
    def wget(self):
        return f"wget -qO- http://127.0.0.1:{self.port}{self.health} || exit 1"


def _nginx(p: Project, copy):
    """Site estático em Nginx sem privilégios; o caminho de saúde sempre responde e rotas de SPA caem no index.html."""
    health = f"  location = {p.health} {{ access_log off; return 200 \"ok\"; }}\n" if p.health != "/" else ""
    conf = f"server {{\n  listen {p.port};\n  root /usr/share/nginx/html;\n{health}  location / {{ try_files $uri $uri/ /index.html; }}\n}}\n"
    lines = "".join(f"    {json.dumps(line)} \\\n" for line in conf.splitlines()).replace("$", "\\$")
    return (f"FROM nginxinc/nginx-unprivileged:1.27-alpine\nUSER 0\nRUN printf '%s\\n' \\\n{lines}    > /etc/nginx/conf.d/default.conf\n"
            f"{copy}\n" + p.footer("101", p.wget, ["nginx", "-g", "daemon off;"]))


def detect_node(p: Project):
    if not p.has("package.json"):
        return None
    try:
        pkg = json.loads(p.read("package.json"))
    except ValueError:
        return None
    pkg = pkg if isinstance(pkg, dict) else {}
    scripts = pkg.get("scripts") if isinstance(pkg.get("scripts"), dict) else {}
    deps = {**(pkg.get("dependencies") or {}), **(pkg.get("devDependencies") or {})}
    if p.has("pnpm-lock.yaml"):
        install, run = "npm install -g pnpm@9 && pnpm install --frozen-lockfile", "pnpm run"
    elif p.has("yarn.lock"):
        install, run = "yarn install --frozen-lockfile", "yarn run"
    else:
        install, run = ("npm ci" if p.has("package-lock.json") else "npm install"), "npm run"
    build = f"RUN {run} build\n" if "build" in scripts else ""
    base = f"FROM node:22-alpine AS build\nWORKDIR /app\nCOPY . .\nRUN {install}\n{build}"
    main = pkg.get("main") if isinstance(pkg.get("main"), str) and p.has(pkg["main"]) else None
    entry = main or p.first("server.js", "index.js", "app.js", "src/server.js", "src/index.js", "src/app.js")
    site = next((d for d in ("vite", "react-scripts", "@vue/cli-service") if d in deps), None)
    if build and site and ("start" not in scripts or site == "react-scripts"):      # só gera arquivos: não há servidor para rodar
        out = "build" if site == "react-scripts" else "dist"
        return Stack("node-site", "Site em JavaScript (build com Node, servido por Nginx)", "package.json", f"{base}\n" + _nginx(p, f"COPY --from=build /app/{out} /usr/share/nginx/html"))
    if "start:prod" in scripts and "@nestjs/core" in deps:       # no NestJS, `start` recompila com as ferramentas de desenvolvimento a cada subida
        cmd = ["npm", "run", "start:prod"]
    elif "start" in scripts:
        cmd = ["npm", "start"]
    elif entry:
        cmd = ["node", entry]
    else:
        return None
    name = "Next.js" if "next" in deps else "NestJS" if "@nestjs/core" in deps else "Node.js"
    return Stack("node", name, "package.json",
                 f"{base}\nFROM node:22-alpine\nWORKDIR /app\nENV NODE_ENV=production\nCOPY --from=build --chown=node:node /app ./\n" + p.footer("node", p.wget, cmd))


_PY_APP = r"(?m)^(\w+)(?:\s*:\s*\w+)?\s*=\s*(?:\w+\.)?%s\("


def detect_python(p: Project):
    marker = p.first("requirements.txt", "pyproject.toml", "manage.py", "main.py", "app.py")
    if not marker:
        return None
    install, server, cmd = [], "", None
    if p.has("requirements.txt"):
        install.append("RUN pip install --no-cache-dir -r requirements.txt")
    elif p.has("pyproject.toml") and re.search(r"(?m)^\[(project|build-system)\]", p.read("pyproject.toml")):
        install.append("RUN pip install --no-cache-dir .")
    name = "Python"
    if p.has("manage.py"):
        name = "Django"
        m = re.search(r"DJANGO_SETTINGS_MODULE['\"]\s*,\s*['\"]([\w.]+)\.settings", p.read("manage.py"))
        if m:
            server, cmd = "gunicorn", ["gunicorn", f"{m.group(1)}.wsgi:application", "--bind", f"0.0.0.0:{p.port}"]
    files = [f for f in ("main.py", "app.py", "server.py", "wsgi.py", "app/main.py", "src/main.py") if p.has(f)]
    for f in files if cmd is None else ():
        src, mod = p.read(f), f[:-3].replace("/", ".")
        if m := re.search(_PY_APP % "FastAPI", src):
            name, server, cmd = "FastAPI", "uvicorn", ["uvicorn", f"{mod}:{m.group(1)}", "--host", "0.0.0.0", "--port", str(p.port)]
        elif m := re.search(_PY_APP % "Flask", src):
            name, server, cmd = "Flask", "gunicorn", ["gunicorn", f"{mod}:{m.group(1)}", "--bind", f"0.0.0.0:{p.port}"]
        if cmd:
            break
    if cmd is None:
        if not files:
            return None
        cmd = ["python", files[0]]
    if server:
        install.append(f"RUN pip install --no-cache-dir {server}")
    probe = f"python -c \"import urllib.request as u; u.urlopen('http://127.0.0.1:{p.port}{p.health}', timeout=3)\" || exit 1"
    return Stack("python", name, marker, "FROM python:3.12-slim\nWORKDIR /app\nENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1\nCOPY . .\n" + "".join(i + "\n" for i in install)
                 + "RUN useradd --uid 10001 --create-home app\n" + p.footer("10001", probe, cmd))


def detect_java(p: Project):
    marker = p.first("pom.xml", "build.gradle", "build.gradle.kts")
    if not marker:
        return None
    if marker == "pom.xml":
        build = "FROM maven:3.9-eclipse-temurin-21 AS build\nWORKDIR /src\nCOPY . .\nRUN mvn -B -q package -DskipTests\n"
        jars = "target"
    else:
        build = "FROM gradle:8-jdk21 AS build\nWORKDIR /src\nCOPY . .\nRUN gradle --no-daemon -q assemble\n"
        jars = "build/libs"
    # o "-plain.jar"/"original-" não é executável; sobra o jar com tudo dentro
    build += f"RUN cp \"$(ls -S {jars}/*.jar | grep -v -e '-plain.jar$' -e '/original-' | head -n 1)\" /app.jar\n"
    spring = "spring-boot" in p.read(marker) or "springframework.boot" in p.read(marker)
    cmd = ["java", "-jar", "app.jar"] + ([f"--server.port={p.port}"] if spring and p.web else [])
    return Stack("java", "Java (Spring Boot)" if spring else "Java", marker,
                 f"{build}\nFROM eclipse-temurin:21-jre-alpine\nWORKDIR /app\nCOPY --from=build /app.jar app.jar\nRUN adduser -D -u 10001 app\n" + p.footer("10001", p.wget, cmd))


def detect_go(p: Project):
    if not p.has("go.mod"):
        return None
    m = re.search(r"(?m)^go\s+(\d+\.\d+)", p.read("go.mod"))
    ver = m.group(1) if m and m.group(1) >= "1.21" and len(m.group(1)) == 4 else "1.23"
    target = "."
    if not any("package main" in p.read(f.name) for f in p.root.glob("*.go")):
        cmds = sorted(d.name for d in p.root.glob("cmd/*") if d.is_dir() and re.fullmatch(r"[\w.-]+", d.name))
        if not cmds:
            return None
        target = f"./cmd/{cmds[0]}"
    return Stack("go", "Go", "go.mod", f"FROM golang:{ver}-alpine AS build\nWORKDIR /src\nCOPY . .\nRUN go mod download && CGO_ENABLED=0 go build -o /out/app {target}\n\n"
                 "FROM alpine:3.20\nRUN adduser -D -u 10001 app\nCOPY --from=build /out/app /app\n" + p.footer("10001", p.wget, ["/app"]))


def detect_static(p: Project):
    if not p.web:
        return None
    for folder in (".", "public", "dist", "site"):
        name = "index.html" if folder == "." else f"{folder}/index.html"
        if p.has(name):
            return Stack("static", "Site estático (Nginx)", name, _nginx(p, f"COPY {folder} /usr/share/nginx/html"))
    return None


DETECTORS = (detect_node, detect_python, detect_java, detect_go, detect_static)


def detect(root, port=3000, health_path="/health", web=True):
    project = Project(root, port, health_path, web)
    return next((s for s in (d(project) for d in DETECTORS) if s), None)


def ensure_dockerfile(ctx: Path, dockerfile: str, port, health_path, web=True):
    """Gera o Dockerfile que falta e devolve a stack; None quando não há o que fazer (o arquivo já existe ou a stack é desconhecida).

    Só age no nome padrão: quem configurou outro caminho espera um arquivo próprio, e trocar por um gerado esconderia o erro."""
    target = ctx / dockerfile
    if dockerfile != "Dockerfile" or target.exists() or target.is_symlink():
        return None
    stack = detect(ctx, port, health_path, web)
    if stack:
        target.write_text(f"# Gerado pelo painel: {stack.name}, detectado por {stack.reason}\n{stack.dockerfile}")
        ignore = ctx / ".dockerignore"
        if not ignore.exists() and not ignore.is_symlink():
            ignore.write_text(DOCKERIGNORE)
    return stack
