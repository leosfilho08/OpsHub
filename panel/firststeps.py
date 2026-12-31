"""Primeiro acesso guiado: o que falta para a primeira publicação e a leitura do repositório antes de cadastrar.

onboarding: o andamento sai do estado real do painel (nada é marcado à mão), sempre só com as aplicações que a pessoa pode ver.
repo_inspect: baixa o repositório numa pasta temporária e sugere branch, pasta, porta, health check e variáveis. Só lê arquivos:
nada do repositório é executado, e a pasta é apagada no fim."""
import json
import os
import re
import tempfile
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from . import compose, dbneeds, envguide, gitops, langversions, migratedetect, miniyaml, repoconfig, stackdetect, testdetect
from .area import Area
from .apps import ENVKEY, SLUG

SKIP_DIRS = {"node_modules", "vendor", "dist", "build", "target", "test", "tests", "__tests__", "spec", "docs", "coverage", "venv", "__pycache__"}
SOURCE = {".js", ".mjs", ".cjs", ".ts", ".tsx", ".jsx", ".py", ".go", ".java", ".kt", ".rb", ".php", ".cs"}
MAX_FILES, MAX_READ, MAX_FOLDERS = 400, 128 * 1024, 12
ENV_FILES = (".env.example", ".env.sample", ".env.template", ".env.dist", "env.example")
HEALTH_ROUTE = re.compile(r"""['"`](/(?:api/)?health(?:z|check)?)/?['"`]""")
HEALTH_NEST = re.compile(r"""@Get\(\s*['"`]/?(health(?:z|check)?)['"`]""")
LISTEN = (re.compile(r"\.listen\(\s*(\d{2,5})\b"), re.compile(r"""(?:process\.env\.PORT|getenv\(["']PORT["']\))[^\n;]{0,12}?(?:\|\||\?\?)\s*["']?(\d{2,5})"""),
          re.compile(r"""\bport\s*=\s*(\d{2,5})\b"""), re.compile(r"""ListenAndServe\(\s*["'][^"':]*:(\d{2,5})"""))

GIT_ERRORS = (
    (r"does not appear to be a git repository|not valid: is this a git", "Este endereço não é de um repositório Git.", "address"),
    (r"could not read Username|Authentication failed|not found|terminal prompts disabled|403|401|Permission denied|access rights",
     "Não consegui abrir este repositório. Confira o endereço. Se ele for privado, informe um token de acesso.", "auth"),
    (r"Could not resolve|Name or service|name resolution", "O servidor do painel não encontrou esse endereço na internet. Confira se ele foi digitado certo.", "network"),
    (r"timed out|timeout|demorou|Failed to connect|unreachable|reset by peer|early EOF", "O servidor do repositório não respondeu a tempo. Tente de novo em alguns instantes.", "network"),
    (r"git não está instalado", "O programa git não está instalado no servidor do painel. Abra o Diagnóstico para ver o comando de instalação.", "tool"),
)


def clean_repo_url(text) -> tuple[Any, Any]:
    """Aceita o que a pessoa copia do navegador: sem https://, com /tree/<branch>, com .git ou com barra no fim. Devolve (endereço, branch)."""
    url, branch = str(text or "").strip().rstrip("/"), ""
    if re.match(r"^(www\.)?(github\.com|gitlab\.com|bitbucket\.org)/", url):
        url = "https://" + url
    if not re.match(r"^https?://", url):
        return url, branch
    url = re.split(r"[?#]", url)[0].rstrip("/")
    m = re.match(r"^(https?://(?:www\.)?github\.com/[^/]+/[^/]+)/(?:tree|blob)/([^/]+)", url) or re.match(r"^(https?://.+?)/-/(?:tree|blob)/([^/]+)", url)
    if m:
        url, branch = m.group(1), m.group(2)
    else:
        url = re.sub(r"^(https?://(?:www\.)?github\.com/[^/]+/[^/]+)/.*$", r"\1", url)
    return url, branch


def explain_git(err):
    """(mensagem para a pessoa, tipo) de um erro do git."""
    for rx, text, kind in GIT_ERRORS:
        if re.search(rx, str(err), re.I):
            return text, kind
    return "Não consegui ler o repositório: " + str(err)[:200], "other"


def suggest_name(url, taken):
    base = re.sub(r"[^a-z0-9]+", "-", re.sub(r"\.git$", "", (urlsplit(url).path or url).rstrip("/").split("/")[-1].split(":")[-1].lower())).strip("-")[:36].strip("-")
    base = base if SLUG.match(base) else "minha-app"
    name, n = base, 2
    while name in taken:
        name, n = f"{base}-{n}", n + 1
    return name


def _text(root, path) -> str:
    """Conteúdo de um arquivo do repositório; vazio se for link, grande demais ou estiver fora da pasta."""
    try:
        if path.is_symlink() or not path.is_file() or not compose.inside(root, path):
            return ""
        with open(path, "rb") as f:
            return f.read(MAX_READ).decode("utf-8", "ignore")
    except OSError:
        return ""


def _sources(folder) -> Iterator[Any]:
    seen = 0
    for base, dirs, files in os.walk(folder):        # não segue links
        dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS and not d.startswith("."))
        for f in sorted(files):
            if Path(f).suffix in SOURCE and not re.search(r"\.(test|spec)\.", f):
                seen += 1
                if seen > MAX_FILES:
                    return
                yield Path(base) / f


def _port_ok(value) -> bool:
    return 1 <= int(value) <= 65535


def guess_runtime(root, folder, dockerfile) -> tuple[int, Any, bool]:
    """(porta, caminho do health check, porta encontrada?). Na dúvida, 3000 e a página inicial."""
    port = health = None
    for ln in dockerfile.replace("\\\n", " ").splitlines():
        m = re.match(r"\s*EXPOSE\s+(\d{2,5})", ln, re.I)
        if m and _port_ok(m.group(1)):
            port = int(m.group(1))
        m = re.search(r"https?://(?:localhost|127\.0\.0\.1)(?::[^/\s\"']+)?(/[\w./-]*)", ln) if ln.lstrip().upper().startswith("HEALTHCHECK") else None
        if m:
            health = m.group(1)
    for path in _sources(folder):
        if port and health:
            break
        src = _text(root, path)
        if not health:
            hit, nest = HEALTH_ROUTE.search(src), HEALTH_NEST.search(src)
            health = hit.group(1) if hit else "/" + nest.group(1) if nest else None
            if not health and re.search(r"(?:^|/)(?:app|pages)/api/health(?:/route)?\.\w+$", path.as_posix()):
                health = "/api/health"
        if not port:
            found = next((m.group(1) for rx in LISTEN if (m := rx.search(src)) and _port_ok(m.group(1))), None)
            port = int(found) if found else None
    if not health and any("actuator" in _text(root, folder / f) for f in ("pom.xml", "build.gradle", "build.gradle.kts")):
        health = "/actuator/health"
    return port or 3000, health or "/", bool(port)


def env_example(root, folder):
    """Variáveis que o projeto declara no .env.example."""
    text = next((t for f in ENV_FILES if (t := _text(root, folder / f))), "")
    return envguide.read(text, ENVKEY.match, laravel=(folder / "artisan").is_file())


# Bibliotecas que gravam o banco num arquivo dentro da aplicação
FILE_DB = re.compile(r"""["'](?:better-sqlite3|sqlite3|sqlite)["']\s*:|provider\s*=\s*"sqlite"|sqlite:///|\bsqlite3\.connect\(|jdbc:sqlite:""")


def file_database(root, folder) -> bool:
    """O projeto guarda dados num arquivo SQLite? Só diz que sim quando a pista está no código ou nas dependências."""
    names = ("package.json", "prisma/schema.prisma", ".env.example", "src/main/resources/application.properties", "app.py", "main.py", "config.py", "database.py", "app/database.py", "app/__init__.py", "src/main.py")
    return any(FILE_DB.search(_text(root, folder / n)) for n in names)


def node_tests(root, folder) -> dict[str, Any] | None:
    try:
        test = json.loads(_text(root, folder / "package.json") or "{}")["scripts"]["test"]
    except (ValueError, KeyError, TypeError):
        return None
    if not isinstance(test, str) or "no test specified" in test:
        return None
    lock = (folder / "package-lock.json").is_file()
    return {"image": f"node:{langversions.node(stackdetect.Project(folder, 0, '/', False))}-alpine", "command": f"{'npm ci' if lock else 'npm install'} && npm test"}


def read_folder(root, folder, recipes=()) -> dict[str, Any] | None:
    """O que o painel sabe publicar nesta pasta; None quando não reconhece nada."""
    dockerfile = _text(root, folder / "Dockerfile")
    port, health, sure = guess_runtime(root, folder, dockerfile)
    stack = None if dockerfile else stackdetect.detect(folder, port, health, recipes=recipes)
    has_compose = False
    try:
        doc = miniyaml.load(_text(root, compose.find_file(folder)))
        has_compose = isinstance(doc, dict) and isinstance(doc.get("services"), dict)
    except (compose.ComposeError, ValueError):
        pass
    if not (dockerfile or stack or has_compose):
        return None
    kind = "compose" if not (dockerfile or stack) else "web" if not stack or stack.web else "worker"
    # na imagem gerada pelo painel a aplicação recebe PORT, e o site estático usa a porta que o painel escolher
    return {"kind": kind, "compose": has_compose, "dockerfile": bool(dockerfile), "stack": {"id": stack.id, "name": stack.name, "reason": stack.reason} if stack else None,
            "keeps": stack.keeps if stack else "", "file_db": bool(stack and stack.keeps) or file_database(root, folder),
            "container_port": port, "port_found": sure or bool(stack), "health_path": health, "test": node_tests(root, folder), "env": env_example(root, folder)}


FRONT_NAME = re.compile(r"front|web|site|client|ui$|^app$", re.I)
API_KEY = re.compile(r"(?:API|BACKEND|SERVER)(?:_|$).*(?:URL|URI|HOST|BASE|ENDPOINT|ORIGIN)|(?:API|BACKEND)$", re.I)
FRONT_KEY = re.compile(r"FRONT|CLIENT_URL|CORS|ALLOWED_ORIGIN|SITE_URL|WEB_URL", re.I)


def read_setup(root, folder, info) -> dict[str, Any]:
    """O que dá para ligar sozinho nesta pasta: os testes que só precisam do código, a migração do banco e a variável que ela usa."""
    rel = "" if folder == root else folder.relative_to(root).as_posix() + "/"
    tests = [{**t, "dir": (rel + t["dir"]).removesuffix("/.") if rel else t["dir"]} for t in testdetect.detect(folder)]
    migration = None if info["kind"] == "compose" else migratedetect.detect(folder)
    if not migration and info.get("keeps") and info["stack"]["name"] == "Django":      # com a pasta guardada, o banco em arquivo continua existindo depois do Release
        migration = {"tool": "Django", "reason": "manage.py", "command": "python manage.py migrate --noinput", "at_start": False, "engine": "", "env": "", "own_image": False}
    env = info["env"]
    if migration and migration["env"] and migration["engine"]:
        row = next((e for e in env if e["key"] == migration["env"]), None)
        if row:
            row["database"] = row["database"] or migration["engine"]
        else:
            env.insert(0, {**envguide.describe(migration["env"], ""), "database": migration["engine"], "main": True, "note": ""})
    for need in dbneeds.detect(root, folder) if info["kind"] != "compose" else []:
        if need["engine"] == "redis" or any(e["database"] for e in env if e["key"] in need["envs"]):
            continue
        row = next((e for e in env if e["key"] in need["envs"]), None)
        if row:
            row.update(database=need["engine"], main=True, note="")
        else:
            env.insert(0, {**envguide.describe(dbneeds.best_env(need), ""), "database": need["engine"], "main": True, "note": ""})
    return {**info, "env": env, "tests": tests, "migration": migration}


def _is_front(part) -> bool:
    return bool(part["stack"] and part["stack"]["id"] in ("node-site", "static")) or bool(FRONT_NAME.search(part["path"].split("/")[-1]))


def link_parts(parts) -> None:
    """Num projeto com frontend e backend, as variáveis de um que pedem o endereço do outro. Só quando há um candidato só: na dúvida, a pessoa escolhe."""
    fronts, backs = [p for p in parts if _is_front(p)], [p for p in parts if not _is_front(p)]
    for part, others, wanted in [(p, backs, API_KEY) for p in fronts] + [(p, fronts, FRONT_KEY) for p in backs]:
        for e in part["env"]:
            e["uses"] = others[0]["path"] if len(others) == 1 and not e["database"] and wanted.search(e["key"]) else ""


def candidate_folders(root, recipes=()) -> list[dict[str, Any]]:
    """Subpastas (até dois níveis) com algo que o painel sabe publicar: repositórios com frontend/ e backend/."""
    return [{"path": p["path"], "name": p["name"]} for p in read_folders(root, recipes)]


def read_folders(root, recipes=()) -> list[Any]:
    """O mesmo de candidate_folders, com tudo o que foi lido de cada pasta."""
    out = []
    for level in ("*", "*/*"):
        for d in sorted(root.glob(level)):
            rel = d.relative_to(root)
            if len(out) < MAX_FOLDERS and d.is_dir() and not d.is_symlink() and not any(p in SKIP_DIRS or p.startswith(".") for p in rel.parts):
                info = read_folder(root, d, recipes)
                if info:
                    out.append({**info, "path": rel.as_posix(), "name": info["stack"]["name"] if info["stack"] else "Dockerfile" if info["dockerfile"] else "Docker Compose"})
    return out


class FirstStepsMixin(Area):
    # ------------------------------------------------------------------ andamento
    def onboarding(self, user=None) -> dict[str, Any]:
        apps = [a for a in self.p.orgs.visible_apps(user) if not a["preview_of"]]
        live = [a for a in apps if a["current_deployment_id"]]
        steps = [
            ("app", "Criar a primeira aplicação", bool(apps), "#/start", "Escolha um projeto pronto ou cole o endereço do seu repositório. O guia preenche o resto."),
            ("deploy", "Publicar com sucesso", bool(live), f"#/start/app/{apps[-1]['id']}" if len(apps) == 1 else "#/start" if not apps else "#/apps",
             "O guia acompanha cada etapa. Se algo falhar, ele mostra o motivo e o que corrigir."),
        ]
        if (user or {}).get("client_id") is None:
            steps = [("docker", "Docker funcionando", self.engine.available()[0], "#/doctor", "O painel precisa falar com o Docker para montar e rodar as aplicações."), *steps, *self._platform_steps()]
        out = [{"key": k, "title": t, "done": bool(d), "link": ln, "hint": h} for k, t, d, ln, h in steps]
        done = sum(1 for s in out if s["done"])
        pending = max((a for a in apps if not a["current_deployment_id"]), key=lambda a: a["id"], default=None)
        return {"steps": out, "done": done, "total": len(out), "dismissed": self.db.setting("onboarding_dismissed") == "1", "complete": done == len(out),
                "published": bool(live), "pending_app": {"id": pending["id"], "name": pending["name"]} if pending else None}

    def _platform_steps(self) -> list[Any]:
        g = self.db.setting
        two_factor = self.db.one("SELECT 1 FROM users WHERE role='admin' AND disabled=0 AND totp_enabled=1")
        return [
            ("notify", "Receber avisos (e-mail ou webhook)", g("smtp_host") or g("notify_webhook") or g("notify_urls") or g("wa_phone_id") or g("tg_token"), "#/integrations/canais", "Assim você sabe quando um pipeline falha sem precisar abrir o painel."),
            ("url", "Definir o endereço do painel", g("public_url"), "#/network/dominios", "Usada nos links de e-mails, no login com Google e nos webhooks."),
            ("backup", "Fazer o primeiro backup do painel", float(g("panel_last_backup") or 0), "#/backups", "Sem backup, perder o disco significa perder usuários, segredos e configurações."),
            ("2fa", "Ativar a verificação em duas etapas do administrador", two_factor, "#/settings/conta", "É a proteção mais importante da conta que pode publicar containers."),
        ]

    def onboarding_dismiss(self, actor) -> dict[str, Any]:
        self.require(actor, "admin")
        self.db.set_setting("onboarding_dismissed", "1")
        self.db.audit(actor["username"], "onboarding.ocultado", "", "")
        return {"ok": True}

    def onboarding_seen(self, actor) -> dict[str, Any]:
        """A pessoa abriu ou adiou o guia: ele não abre mais sozinho para ela."""
        self.db.x("UPDATE users SET guide_at=? WHERE id=?", (time.time(), actor["id"]))
        return {"ok": True}

    def guide_first(self, actor) -> bool:
        """Abrir o guia sozinho? Só para quem nunca o viu, pode publicar e ainda não tem nenhuma aplicação."""
        if actor["role"] not in ("dev", "admin"):
            return False
        row = self.db.one("SELECT guide_at FROM users WHERE id=?", (actor["id"],))
        return bool(row and not row["guide_at"] and not self.p.orgs.visible_apps(actor))

    # ------------------------------------------------------------------ leitura do repositório
    def repo_inspect(self, actor, d) -> dict[str, Any]:
        self.require(actor, "dev")
        url, url_branch = clean_repo_url(d.get("repo_url"))
        err = gitops.validate_repo_url(url, self.cfg.allow_local_repos)
        if err:
            raise self.Error("Cole o endereço completo do repositório, por exemplo https://github.com/sua-conta/seu-projeto")
        if actor.get("client_id") is not None:
            if not self.p.orgs.org_brief(actor)["max_apps"]:
                raise self.Error("a equipe da plataforma cadastra as aplicações da sua organização; peça a ela", 403)
            self.p.orgs.org_repo_guard(actor, url)
            url = gitops.Public(url)
        token = str(d.get("git_token") or "").strip()[:500]
        token = token or (self.p.git.account_token(url) if self.p.git.may_use_account(actor) else "")
        try:
            default, branches = gitops.remote_branches(url, token)
            branch = str(d.get("branch") or url_branch or default)
            if not branches:
                raise self.Error("Este repositório está vazio. Envie o código para ele e tente de novo.", 409)
            if branch not in branches:
                branch = default
            with tempfile.TemporaryDirectory(prefix="tb-guia-", ignore_cleanup_errors=True) as tmp:
                root = Path(tmp) / "repo"
                gitops.clone_shallow(url, token, branch, root)
                return {"repo_url": url, "branch": branch, "branches": branches[:100], "name": suggest_name(url, {r["slug"] for r in self.db.q("SELECT slug FROM apps")}),
                        **self._inspect_tree(root, str(d.get("context_dir") or "."))}
        except gitops.GitError as e:
            text, kind = explain_git(e)
            raise self.Error(text, 422, {"kind": kind}) from None

    def _inspect_tree(self, root, wanted) -> dict[str, Any]:
        root = root.resolve()
        folder = root / wanted
        if not compose.inside(root, folder) or not folder.is_dir():
            wanted, folder = ".", root
        recipes = self.recipes()
        info = read_folder(root, folder.resolve(), recipes)
        parts = read_folders(root, recipes)
        folders = [{"path": p["path"], "name": p["name"]} for p in parts]
        if not info and wanted == "." and len(folders) == 1:      # só há um projeto, dentro de uma pasta
            wanted = folders[0]["path"]
            info = read_folder(root, root / wanted, recipes)
        if info:
            info, parts = read_setup(root, (root / wanted).resolve(), info), []
        elif len(parts) > 1:                                       # vários projetos: a tela oferece publicar todos juntos
            parts = [read_setup(root, root / p["path"], p) for p in parts]
            link_parts(parts)
        toml = _text(root, root / (repoconfig.file_in(root) or repoconfig.FILENAME))
        return {"context_dir": Path(wanted).as_posix(), "folders": folders, "parts": parts if len(parts) > 1 else [], "found": bool(info), "why_not": None if info or folders else stackdetect.why_not(folder), "has_config": bool(toml), **(info or {"kind": "web", "compose": False, "dockerfile": False, "stack": None,
                "container_port": 3000, "port_found": False, "health_path": "/", "keeps": "", "file_db": False, "test": None, "env": [], "tests": [], "migration": None})}
