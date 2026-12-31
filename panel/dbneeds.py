"""O banco que o projeto pede: qual é, em que variável ele procura o endereço e o que falta ligar no painel.

A leitura acontece no guia, antes de publicar, e a cada publicação. O painel avisa e oferece o botão, mas não barra: um projeto pode ter um
endereço próprio dentro do código. Na dúvida (dois bancos possíveis, SQLite como alternativa), ele não diz nada."""
import json
import re
from typing import Any

from . import firststeps
from .area import Area
from .dbengines import DB_ENGINES
from .errors import PanelError

SCHEMES = {"mongodb": "mongo", "mongodb+srv": "mongo", "postgres": "postgres", "postgresql": "postgres", "mysql": "mysql", "mariadb": "mariadb", "redis": "redis"}
URL = re.compile(r"""(?m)^[ \t]*(?:-[ \t]*)?["']?(?:export[ \t]+)?([A-Z][A-Z0-9_]*)["']?[ \t]*[:=][ \t]*["']?(mongodb\+srv|mongodb|postgres(?:ql)?|mysql|mariadb|redis)(?:\+\w+)?://""")
READS = re.compile(r"""(?:process\.env(?:\.|\[["'`])|import\.meta\.env\.|os\.environ(?:\.get\(|\[)\s*["']|getenv\(\s*["']|\bENV(?:\.fetch\(|\[)\s*["']|\benv\(\s*["']|GetEnvironmentVariable\(\s*["'])([A-Z][A-Z0-9_]*)""")
NAME = re.compile(r"^(?:[A-Z0-9]+_)*?(MONGO(?:DB)?|POSTGRES(?:QL)?|PG|MYSQL|MARIADB|DATABASE|DB)_(?:CONNECTION_)?(?:URL|URI|DSN|CONNECTION_STRING|CONN)$")
BY_NAME = {"MONGO": "mongo", "MONGODB": "mongo", "POSTGRES": "postgres", "POSTGRESQL": "postgres", "PG": "postgres", "MYSQL": "mysql", "MARIADB": "mariadb"}
LIBS = (("mongo", r"""["'](?:mongoose|mongodb)["']\s*:|^\s*(?:pymongo|motor|mongoengine|beanie)\b|mongo-driver|provider\s*=\s*"mongodb\""""),
        ("postgres", r"""["'](?:pg|postgres|pg-promise)["']\s*:|^\s*(?:psycopg|asyncpg)|["']psycopg|lib/pq|jackc/pgx|gem ["']pg["']|provider\s*=\s*"postgres"""),
        ("mysql", r"""["'](?:mysql2?|mariadb)["']\s*:|^\s*(?:PyMySQL|mysqlclient|aiomysql)\b|go-sql-driver/mysql|gem ["']mysql2["']|provider\s*=\s*"mysql\""""))
MANIFESTS = ("package.json", "requirements.txt", "pyproject.toml", "Pipfile", "go.mod", "Gemfile", "prisma/schema.prisma", "schema.prisma")
COMPOSES = ("docker-compose.yml", "docker-compose.yaml", "compose.yml", "compose.yaml")
# o que o log de quem não achou o banco costuma dizer
IN_LOG = (("mongo", r"mongo|:27017\b"), ("postgres", r"postgres|psycopg|:5432\b"), ("mysql", r"mysql|mariadb|:3306\b"), ("redis", r"redis|:6379\b"))
CONNECT = re.compile(r"ECONNREFUSED|ENOTFOUND|refused|could not (?:connect|translate)|can't connect|ServerSelection|conectar|connect(?:ion)? (?:error|failed|timed? ?out)|not set|undefined|is required|must be a string", re.I)
SAME = {"mariadb": ("mariadb", "mysql"), "mysql": ("mysql", "mariadb")}       # os dois falam a mesma língua
STAGES = ("release", "candidate", "deploy", "smoke", "canary", "bluegreen")
NEVER_RAN = re.compile(r"Error response from daemon|failed to set up container networking", re.I)      # o Docker nem ligou o container: a culpa não é do banco
VAGUE = (None, "wrong_port", "db_conn", "missing_env", "app_5xx", "migration")


def _folders(folder) -> list[Any]:
    """A pasta e as de dentro, até dois níveis: há projetos com o Dockerfile na raiz e o código em backend/."""
    out = [folder]
    for level in ("*", "*/*"):
        out += [d for d in sorted(folder.glob(level)) if d.is_dir() and not d.is_symlink() and not any(p in firststeps.SKIP_DIRS or p.startswith(".") for p in d.relative_to(folder).parts)]
    return out[:60]


def detect(root, folder) -> list[Any]:
    """[{engine, envs, where}] dos bancos que o código procura. `envs`: qualquer uma dessas variáveis serve, a mais usada primeiro."""
    root, folder = root.resolve(), folder.resolve()
    found, libs = {}, set()

    def add(engine, env, where) -> None:
        row = found.setdefault(engine, {"engine": engine, "envs": [], "where": where})
        if env not in row["envs"]:
            row["envs"].append(env)
    folders = _folders(folder)
    for d in folders:
        for name in (*firststeps.ENV_FILES, *COMPOSES):
            for m in URL.finditer(firststeps._text(root, d / name)):
                add(SCHEMES[m[2]], m[1], (d / name).relative_to(root).as_posix())
        text = "\n".join(firststeps._text(root, d / name) for name in MANIFESTS)
        libs |= {engine for engine, rx in LIBS if re.search(rx, text, re.M)}
    for path in firststeps._sources(folder):
        for line in firststeps._text(root, path).splitlines():
            if len(line) > 1000 or "sqlite" in line.lower():
                continue
            for m in READS.finditer(line):
                kind = NAME.match(m[1])
                engine = BY_NAME.get(kind[1]) or (next(iter(libs)) if len(libs) == 1 else "") if kind else ""
                if engine and "TEST" not in m[1]:
                    add(engine, m[1], path.relative_to(root).as_posix())
    if any(firststeps.file_database(root, d) for d in folders):         # também funciona com um arquivo: o banco à parte é uma escolha
        found = {k: v for k, v in found.items() if k == "mongo"}
    return list(found.values())


def best_env(need):
    """O nome em que o banco deve entrar: o que o painel já usa, se o projeto o aceita."""
    usual = DB_ENGINES[need["engine"]]["env"]
    return usual if usual in need["envs"] or not need["envs"] else need["envs"][0]


class DbNeedsMixin(Area):
    def app_needs(self, a):
        try:
            return json.loads(a["db_needs"] or "[]")
        except ValueError:
            return []

    def note_needs(self, a, folder, log) -> bool:
        """Na pré-verificação: guarda o que o código pede e diz no log o que falta. Devolve True quando há algo a resolver."""
        root = self.cfg.repos_dir / a["slug"]
        needs = detect(root, folder)
        self.db.x("UPDATE apps SET db_needs=? WHERE id=?", (json.dumps(needs), a["id"]))
        missing = self.db_need({**a, "db_needs": json.dumps(needs)})
        for n in needs if not missing else []:
            log(f"✔ banco {DB_ENGINES[n['engine']]['label']}: a aplicação recebe o endereço")
        if missing:
            log(f"⚠ {missing['cause']} {missing['fix']}")
        return bool(missing)

    def db_need(self, a, log="", engine=""):
        """O banco que falta a esta aplicação, ou None: {engine, label, env, state, database, choices, cause, fix}.

        `state`: missing (nenhum vinculado), wrong_name (vinculado em uma variável que o código não lê) ou down (vinculado, mas fora do ar).
        `log`: o da etapa que falhou; com ele, vale também o banco que só o erro mostra."""
        if a["kind"] == "compose" or a["store_item"]:
            return None
        env = self.effective_env(a["id"])
        linked = self.db.q("SELECT d.*, x.env_name FROM app_databases x JOIN databases d ON d.id=x.database_id WHERE x.app_id=? ORDER BY d.id", (a["id"],))
        said = [e for e, rx in IN_LOG if re.search(rx, log, re.I)] if CONNECT.search(log) else []
        needs = [n for n in self.app_needs(a) if n["engine"] != "redis" or "redis" in said or engine == "redis"]
        needs += [{"engine": e, "envs": [], "where": ""} for e in said if not any(e in SAME.get(n["engine"], (n["engine"],)) for n in needs)]
        for n in needs:
            if engine and n["engine"] != engine:
                continue
            mine = next((d for d in linked if d["engine"] in SAME.get(n["engine"], (n["engine"],))), None)
            has = any(env.get(k) for k in n["envs"])
            if mine and (mine["env_name"] in n["envs"] or not n["envs"]):
                if self.p.data.database_now(mine)["status"] != "running":
                    return self._need(a, n, "down", mine)
            elif mine and not has:
                return self._need(a, n, "wrong_name", mine)
            elif not mine and not has and (n["envs"] or not any(re.match(r"(?:mongodb|postgres|mysql|mariadb|redis)", str(v)) for v in env.values())):
                return self._need(a, n, "missing", None)
        return None

    def _need(self, a, n, state, mine) -> dict[str, Any]:
        label, env = DB_ENGINES[n["engine"]]["label"], best_env(n)
        reads = f"Ela procura o endereço na variável {env}." if n["envs"] else ""
        choices = [] if mine else [{"id": d["id"], "name": d["name"]} for d in self.db.q("SELECT * FROM databases ORDER BY name") if d["engine"] in SAME.get(n["engine"], (n["engine"],)) and self._can_link(a, d)]
        if state == "missing":
            cause = f"Falta o banco de dados: esta aplicação precisa de um {label}, e nenhum está vinculado a ela. {reads}".strip()
            fix = f"{'Vincule um banco que já existe ou crie outro' if choices else 'Crie um banco e vincule'} em Variáveis e bancos, nesta aplicação."
        elif state == "wrong_name":
            cause = f"O banco {mine['name']} está vinculado na variável {mine['env_name']}, mas o código procura o endereço em {env}."
            fix = f"Troque o nome da variável do vínculo para {env}."
        else:
            why = self.p.data.database_now(mine)["trouble"]
            cause = f"O banco {mine['name']}, que esta aplicação usa, não está no ar." + (f" {why['cause']}" if why else "")
            fix = why["fix"][0] if why else "Abra a página do banco, clique em Iniciar e publique de novo."
        return {"engine": n["engine"], "label": label, "env": env, "state": state, "database": {"id": mine["id"], "name": mine["name"]} if mine else None, "choices": choices, "cause": cause, "fix": fix}

    def _can_link(self, a, d) -> bool:
        try:
            self.p.data._same_org_database(a, d)
        except PanelError:
            return False
        return True

    def db_envs(self, a) -> dict[Any, Any]:
        return {n["engine"]: best_env(n) for n in self.app_needs(a)}

    def wanted_env(self, a, engine):
        """A variável em que o código desta aplicação procura um banco deste tipo."""
        need = next((n for n in self.app_needs(a) if n["engine"] in SAME.get(engine, (engine,))), None)
        return best_env(need) if need else DB_ENGINES[engine]["env"]

    # ------------------------------------------------------------------ na publicação que falhou
    def need_diagnosis(self, d, r, stage, log):
        """Troca «não respondeu» pelo motivo de verdade, quando falta o banco. Uma causa certa que o log mostrou continua valendo."""
        if stage not in STAGES or r.get("matched") not in VAGUE or NEVER_RAN.search(log):
            return r
        a = self.db.one("SELECT * FROM apps WHERE id=?", (d["app_id"],))
        need = self.db_need(a, log) if a else None
        if not need:
            return r
        shown = bool(CONNECT.search(log) and any(e in SAME.get(need["engine"], (need["engine"],)) and re.search(rx, log, re.I) for e, rx in IN_LOG))
        if not shown and r.get("matched") not in (None, "wrong_port", "db_conn", "app_5xx"):
            return r
        return {**r, "matched": "no_database", "category": "banco de dados", "transient": False, "confidence": "alta" if shown else "média", "cause": need["cause"], "engine": need["engine"],
                "fix": [need["fix"], "Depois, publique de novo: a aplicação recebe o endereço e a senha sozinha."], "summary": f"{need['cause'].split('. ')[0].rstrip('.')}."[:300]}

    def need_for(self, actor, d):
        """O que ainda falta, para a tela da publicação que falhou por causa do banco."""
        g = d.get("diagnosis") or {}
        if g.get("matched") != "no_database" or actor.get("client_id") is not None:
            return None
        a = self.get_app(d["app_id"])
        if self.db.one("SELECT MAX(id) id FROM deployments WHERE app_id=?", (a["id"],))["id"] != d["id"] or a["id"] in self.p._running:
            return None
        failed = next((s["log"] for s in d["stages"] if s["status"] == "failed"), "") or ""
        return self.db_need(a, failed, g.get("engine", ""))

    def need_solve(self, actor, app_id, engine, database_id=None) -> dict[str, Any]:
        """Vincula o banco escolhido, ou cria um, na variável que o código lê; espera ele responder e publica de novo."""
        self.require(actor, "dev")
        a = self.get_app(app_id)
        last = self.db.one("SELECT MAX(id) id FROM deployments WHERE app_id=?", (app_id,))["id"]
        failed = self.db.one("SELECT log FROM stages WHERE deployment_id=? AND status='failed' ORDER BY ord LIMIT 1", (last,)) if last else None
        need = self.db_need(a, (failed or {}).get("log") or "", engine)
        if not need or need["state"] == "down":
            raise PanelError("isto já foi resolvido, ou o banco precisa ser ligado antes; recarregue a página", 409)
        if need["state"] == "wrong_name":
            did = need["database"]["id"]
        elif database_id:
            did = int(database_id)
            if did not in [c["id"] for c in need["choices"]]:
                raise PanelError("este banco não serve para esta aplicação", 409)
        else:
            did = self.p.data.create_database(actor, self._new_database_name(a["slug"], engine, {}), engine)
        self.p.data.link_database(actor, app_id, did, need["env"])
        d = self.p.data._db(did)
        try:
            self.p.copies._wait_db(d, 60)
        except PanelError:
            why = self.p.data.database_now(d)["trouble"]
            raise PanelError(f"o banco {d['name']} foi vinculado, mas ainda não respondeu. " + (f"{why['cause']} {why['fix'][0]}" if why else "Espere um instante e publique de novo."), 409) from None
        return {"database": d["name"], "env": need["env"], **(self.p.deploys.request_deploy(actor, app_id, queue=True) if last and app_id not in self.p._running else {})}
