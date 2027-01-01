"""Projetos em Python: sites (Django, Flask, FastAPI), telas de dados (Streamlit, Gradio, Dash) e programas que não atendem pela rede."""
import json
import re

from .langversions import python as version
from .stackbase import KEEP, Project, Stack

_APP = r"(?m)^(\w+)(?:\s*:\s*[\w.]+)?\s*=\s*(?:\w+\.)?%s\("
MAINS = ("main.py", "app.py", "server.py", "wsgi.py", "bot.py", "run.py", "app/main.py", "src/main.py", "src/app.py")
VENV, UV, POETRY = "/app/.venv", "uv==0.14.0", "poetry>=2.1,<3"
PAGES = ("streamlit_app.py", "Home.py", "home.py")
# quem atende pedidos pela rede; sem nada disto, o programa roda em segundo plano
SERVES = re.compile(r"\b(?:flask|fastapi|django|starlette|aiohttp\.web|aiohttp\s+import\s+web|tornado|bottle|sanic|falcon|cherrypy|quart|uvicorn|gunicorn|hypercorn|waitress|streamlit|gradio|dash|nicegui|panel|bokeh|"
                    r"http\.server|socketserver|wsgiref|serve_forever|start_webhook|run_webhook)\b|\.listen\(|\.bind\(|HTTPServer", re.I)
SQLITE_NAME = re.compile(r"""['"]NAME['"]\s*:[^\n]*?['"]([\w.-]+\.(?:sqlite3?|db))['"]""")
# Arquivos de CSS e imagens: o gunicorn não os entrega. Quem já usa o WhiteNoise no projeto fica com o dele
STATIC_WSGI = '''from {mod}.wsgi import application as site
from django.conf import settings
from django.contrib.staticfiles import finders
from whitenoise import WhiteNoise

application = WhiteNoise(site)
base = settings.STATIC_URL or ""
for finder in finders.get_finders() if base.startswith("/") else ():
    for storage in getattr(finder, "storages", {{}}).values():
        prefix = getattr(storage, "prefix", "") or ""
        application.add_files(storage.location, prefix=base.rstrip("/") + "/" + prefix)
'''


def _write(path, text) -> str:
    """Etapa que grava um arquivo pequeno na imagem, sem depender do repositório."""
    return "RUN printf '%s\\n' \\\n" + "".join(f"    {json.dumps(ln)} \\\n" for ln in text.rstrip("\n").splitlines()).replace("$", "\\$") + f"    > {path}\n"


def _settings(p, module) -> str:
    """Texto das configurações do Django: um arquivo ou uma pasta settings/."""
    path = module.replace(".", "/")
    return p.read(path + ".py") + "".join(p.read(f"{path}/{n}.py") for n in ("__init__", "base", "production", "prod"))


def _django(p):
    """(nome do servidor a instalar, comando, etapas finais, arquivo do banco guardado)."""
    m = re.search(r"DJANGO_SETTINGS_MODULE['\"]\s*,\s*['\"]([\w.]+)['\"]", p.read("manage.py"))
    module = m[1] if m else ""
    if not re.search(r"\.settings(?:\.|$)", module):
        return "", None, "", ""
    mod, conf = module.split(".settings")[0], _settings(p, module)
    steps, wsgi, install = "", f"{mod}.wsgi:application", "gunicorn"
    if "django.contrib.staticfiles" in conf and "whitenoise" not in conf.lower():
        steps, wsgi, install = _write("opsteira_wsgi.py", STATIC_WSGI.format(mod=mod)), "opsteira_wsgi:application", "gunicorn whitenoise"
    elif "whitenoise" in conf.lower() and "STATIC_ROOT" in conf:
        steps = "RUN python manage.py collectstatic --noinput || echo 'aviso: o collectstatic falhou; confira as variáveis que ele pede'\n"
    name = SQLITE_NAME.search(conf)
    keeps = name[1] if name and "sqlite3" in conf and not re.search(r"dj_database_url|DATABASE_URL|postgres|mysql", conf) else ""
    if keeps:
        steps += f"RUN mkdir -p {KEEP} && if [ -f {keeps} ]; then mv {keeps} {KEEP}/{keeps}; fi && ln -s {KEEP}/{keeps} {keeps}\n"
    return install, ["gunicorn", wsgi, "--bind", f"0.0.0.0:{p.port}"], steps, keeps


def _screens(p, needs, files):
    """Streamlit, Gradio e Dash sobem com comando ou variáveis próprias: (nome, o que instalar, comando, etapas) ou None."""
    for f in (*(x for x in PAGES if p.has(x)), *files):
        src, mod = p.read(f), f[:-3].replace("/", ".")
        if re.search(r"(?m)^\s*(?:import|from)\s+streamlit\b", src):
            cmd = ["streamlit", "run", f, f"--server.port={p.port}", "--server.address=0.0.0.0", "--server.headless=true", "--browser.gatherUsageStats=false"]
            return "Streamlit", "" if "streamlit" in needs else "streamlit", cmd, ""
        if re.search(r"(?m)^\s*(?:import|from)\s+gradio\b", src):
            return "Gradio", "" if "gradio" in needs else "gradio", ["python", f], f"ENV GRADIO_SERVER_NAME=0.0.0.0 GRADIO_SERVER_PORT={p.port} GRADIO_ANALYTICS_ENABLED=False\n"
        dash = re.search(_APP % "Dash", src)
        if dash:
            return "Dash", "gunicorn", ["gunicorn", "opsteira_wsgi:application", "--bind", f"0.0.0.0:{p.port}"], _write("opsteira_wsgi.py", f"from {mod} import {dash[1]} as tela\napplication = tela.server")
    return None


def _tool(p) -> tuple[list[str], str] | None:
    """uv e Poetry instalam as versões travadas em um ambiente próprio: (etapas, comando para instalar mais um pacote) ou None.

    Primeiro tentam instalar também o próprio projeto; quando ele não é um pacote (várias pastas soltas, por exemplo), ficam só as dependências."""
    toml, path = p.read("pyproject.toml"), f'ENV PATH="{VENV}/bin:$PATH"'
    if p.has("uv.lock") and toml:
        sync = "uv sync --frozen --no-dev"
        env = f"ENV UV_PYTHON=/usr/local/bin/python3 UV_LINK_MODE=copy UV_NO_CACHE=1 VIRTUAL_ENV={VENV}"
        return [f"RUN pip install --no-cache-dir {UV}", env, f"RUN {sync} || {sync} --no-install-project", path], "uv pip install"
    if p.has("poetry.lock") or re.search(r"(?m)^\[tool\.poetry(?:\.dependencies)?\]", toml):
        add = "poetry install --only main --no-interaction --no-cache"
        own = "" if re.search(r"(?m)^\s*package-mode\s*=\s*false", toml) else " && (poetry install --only-root --no-interaction || echo 'aviso: o projeto não é um pacote; ficam só as dependências')"
        return [f"RUN python -m venv /opt/poetry && /opt/poetry/bin/pip install --no-cache-dir '{POETRY}' && ln -s /opt/poetry/bin/poetry /usr/local/bin/poetry",
                "ENV POETRY_VIRTUALENVS_IN_PROJECT=true", f"RUN {add} --no-root{own}", path], f"/opt/poetry/bin/pip --python {VENV}/bin/python install --no-cache-dir"
    return None


def detect_python(p: Project):
    marker = p.first("requirements.txt", "pyproject.toml", "manage.py", *PAGES, "main.py", "app.py", "bot.py")
    if not marker:
        return None
    install, server, cmd, steps, keeps, name, serves = [], "", None, "", "", "Python", True
    needs = p.read("requirements.txt") + p.read("pyproject.toml")
    tool, add = _tool(p) or ([], "pip install --no-cache-dir")
    if tool:
        install += tool
    elif p.has("requirements.txt"):
        install.append("RUN pip install --no-cache-dir -r requirements.txt")
    elif p.has("pyproject.toml") and re.search(r"(?m)^\[(project|build-system)\]", p.read("pyproject.toml")):
        # com várias pastas na raiz, o projeto não vira pacote: aí valem só as dependências que ele declara
        install.append(f"RUN pip install --no-cache-dir . || (pip install --no-cache-dir {UV} && uv pip install --system --no-cache -r pyproject.toml)")
    if p.has("manage.py"):
        name = "Django"
        server, cmd, steps, keeps = _django(p)
    files = [f for f in MAINS if p.has(f)]
    if cmd is None and (screen := _screens(p, needs.lower(), files)):
        name, server, cmd, steps = screen
    for f in files if cmd is None else ():
        src, mod = p.read(f), f[:-3].replace("/", ".")
        if m := re.search(_APP % "FastAPI", src):
            name, server, cmd = "FastAPI", "uvicorn", ["uvicorn", f"{mod}:{m.group(1)}", "--host", "0.0.0.0", "--port", str(p.port)]
        elif m := re.search(_APP % "Flask", src):
            name, server, cmd = "Flask", "gunicorn", ["gunicorn", f"{mod}:{m.group(1)}", "--bind", f"0.0.0.0:{p.port}"]
        if cmd:
            break
    if cmd is None:
        if not files:
            return None
        cmd = ["python", files[0]]
        serves = bool(SERVES.search(needs) or any(SERVES.search(p.read(f)) for f in files))
    if server:
        install.append(f"RUN {add} {server}")
    probe = f"python -c \"import urllib.request as u; u.urlopen('http://127.0.0.1:{p.port}{p.health}', timeout=3)\" || exit 1"
    own = f" && chown -R 10001 {KEEP}" if keeps else ""
    return Stack("python", name, marker, f"FROM python:{version(p)}-slim\nWORKDIR /app\nENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1\nCOPY . .\n" + "".join(i + "\n" for i in install) + steps
                 + f"RUN useradd --uid 10001 --create-home app{own}\n" + p.footer("10001", probe, cmd), keeps=keeps, web=serves)
