"""Detecção de stack: quando o repositório não tem Dockerfile, descobre a tecnologia pelos arquivos e gera um.

A ordem de `DETECTORS` é a ordem de decisão. Cada detector recebe um `Project` e devolve um `Stack`, ou None se não reconhecer o projeto;
o Node e o Bun ficam em stacknode.py, o Python em stackpython.py, as tecnologias menos comuns em stackmore.py, e as cadastradas pela tela (stackrecipes.py) valem antes de todas.
O Dockerfile gerado vale só para aquele build (não é enviado ao repositório). Quando o repositório tem o seu, é sempre o dele que vale.
"""
import json
import re
from pathlib import Path

from . import langversions, stackmore, stackpython, stackrecipes
from .stackbase import nginx, Project, Stack
from .stacknode import detect_node

# Variáveis que as ferramentas de frontend leem no build e gravam nos arquivos do site: por natureza são públicas
PUBLIC_ENV = re.compile(r"^(?:VITE|NEXT_PUBLIC|REACT_APP|VUE_APP|NUXT_PUBLIC|PUBLIC|GATSBY|EXPO_PUBLIC)_[A-Z0-9_]+$")
GENERATED = "# Gerado pelo painel:"
DOCKERIGNORE = ".git\n.env\n.env.*\nnode_modules\n.svelte-kit\n.nuxt\n.output\n.angular\n.astro\n__pycache__\n*.pyc\n.venv\nvenv\ntarget\n.next\n*.log\n"


def detect_java(p: Project):
    marker = p.first("pom.xml", "build.gradle", "build.gradle.kts")
    if not marker:
        return None
    jdk = langversions.java(p, marker)
    if marker == "pom.xml":
        build = f"FROM maven:3.9-eclipse-temurin-{jdk} AS build\nWORKDIR /src\nCOPY . .\nRUN mvn -B -q package -DskipTests\n"
        jars = "target"
    else:
        build = f"FROM gradle:{'9' if jdk == '25' else '8'}-jdk{jdk} AS build\nWORKDIR /src\nCOPY . .\nRUN gradle --no-daemon -q assemble\n"
        jars = "build/libs"
    # o "-plain.jar"/"original-" não é executável; sobra o jar com tudo dentro
    build += f"RUN cp \"$(ls -S {jars}/*.jar | grep -v -e '-plain.jar$' -e '/original-' | head -n 1)\" /app.jar\n"
    spring = "spring-boot" in p.read(marker) or "springframework.boot" in p.read(marker)
    cmd = ["java", "-jar", "app.jar"] + ([f"--server.port={p.port}"] if spring and p.web else [])
    return Stack("java", "Java (Spring Boot)" if spring else "Java", marker,
                 f"{build}\nFROM eclipse-temurin:{jdk}-jre-alpine\nWORKDIR /app\nCOPY --from=build /app.jar app.jar\nRUN adduser -D -u 10001 app\n" + p.footer("10001", p.wget, cmd))


def detect_go(p: Project):
    if not p.has("go.mod"):
        return None
    m = re.search(r"(?m)^go\s+(\d+\.\d+)", p.read("go.mod"))
    ver = m.group(1) if m and tuple(map(int, m.group(1).split('.'))) >= (1, 21) else "1.23"
    target = "."
    if not any("package main" in p.read(f.name) for f in p.root.glob("*.go")):
        cmds = sorted(d.name for d in p.root.glob("cmd/*") if d.is_dir() and re.fullmatch(r"[\w.-]+", d.name))
        if not cmds:
            return None
        target = f"./cmd/{cmds[0]}"
    return Stack("go", "Go", "go.mod", f"FROM golang:{ver}-alpine AS build\nWORKDIR /src\nCOPY . .\nRUN go mod download && CGO_ENABLED=0 go build -o /out/app {target}\n\n"
                 f"FROM {langversions.ALPINE}\nRUN adduser -D -u 10001 app\nCOPY --from=build /out/app /app\n" + p.footer("10001", p.wget, ["/app"]))


def detect_static(p: Project):
    if not p.web:
        return None
    for folder in (".", "public", "dist", "site"):
        name = "index.html" if folder == "." else f"{folder}/index.html"
        if p.has(name):
            return Stack("static", "Site estático (Nginx)", name, nginx(p, f"COPY {folder} /usr/share/nginx/html"))
    return None


DETECTORS = (*stackmore.FIRST, detect_node, stackpython.detect_python, detect_java, detect_go, *stackmore.LAST, detect_static)
# Nome e arquivos que levam a cada tecnologia, para as telas
KNOWN = [{"name": n, "files": f} for n, f in (
    ("Node.js, NestJS, Next.js, Nuxt, SvelteKit, Angular, Astro, Docusaurus e Bun", "package.json"), ("Python, Django, Flask, FastAPI, Streamlit, Gradio e Dash", "requirements.txt, pyproject.toml ou manage.py"), ("Java e Spring Boot", "pom.xml ou build.gradle"), ("Go", "go.mod"),
    ("C# e outros .NET", ".csproj, .fsproj ou .vbproj"), ("PHP e Laravel", "index.php ou public/index.php"), ("Ruby e Rails", "Gemfile"), ("Rust", "Cargo.toml"), ("C e C++", "CMakeLists.txt, Makefile ou arquivos .c e .cpp"),
    ("Delphi e outros programas já compilados para Linux", "o programa gerado, como em Linux64/Release"), ("Site estático", "index.html"))]


def detect(root, port=3000, health_path="/health", web=True, recipes=(), public=()):
    project = Project(root, port, health_path, web, public)
    return stackrecipes.detect(project, recipes) or next((s for s in (d(project) for d in DETECTORS) if s), None)


def why_not(root):
    """Por que um projeto não reconhecido não roda em container Linux ({title, text}), ou None se não der para dizer."""
    return stackmore.why_not(Project(root, 3000, "/", True))


def ensure_dockerfile(ctx: Path, dockerfile: str, port, health_path, web=True, recipes=(), public=()):
    """Gera o Dockerfile que falta e devolve a stack; None quando não há o que fazer (o arquivo já existe ou a stack é desconhecida).

    Só age no nome padrão: quem configurou outro caminho espera um arquivo próprio, e trocar por um gerado esconderia o erro."""
    target = ctx / dockerfile
    if dockerfile != "Dockerfile" or target.exists() or target.is_symlink():
        return None
    stack = detect(ctx, port, health_path, web, recipes, public)
    if stack:
        target.write_text(f"{GENERATED} {stack.name}, detectado por {stack.reason}\n{stack.dockerfile}")
        ignore = ctx / ".dockerignore"
        if not ignore.exists() and not ignore.is_symlink():
            ignore.write_text(DOCKERIGNORE)
    return stack
