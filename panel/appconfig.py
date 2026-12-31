"""Configuração profissional de aplicações: modelos, grupos de variáveis, volumes e exportação/importação como código."""
import json
import re
from typing import Any

from . import gitops, legacy
from .area import Area
from .secretvault import is_ref

ENVKEY = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,63}$")
VOL = re.compile(r"^[a-z0-9][a-z0-9-]{0,30}$")
RESERVED_PATHS = {"/", "/etc", "/bin", "/sbin", "/usr", "/lib", "/proc", "/sys", "/dev", "/boot", "/root", "/var/run"}

TEMPLATES = [
    {"id": "node", "name": "Node.js (Express, Fastify, Nest)", "container_port": 3000, "health_path": "/health", "test_image": "node:22-alpine", "test_command": "npm ci && npm test",
     "release_command": "", "dockerfile": 'FROM node:22-alpine\nWORKDIR /app\nCOPY package*.json ./\nRUN npm ci --omit=dev\nCOPY . .\nARG APP_VERSION=dev\nENV APP_VERSION=$APP_VERSION NODE_ENV=production\nUSER node\nEXPOSE 3000\nHEALTHCHECK CMD wget -qO- http://127.0.0.1:3000/health || exit 1\nCMD ["node", "server.js"]\n'},
    {"id": "python", "name": "Python (FastAPI, Flask, Django)", "container_port": 8000, "health_path": "/health", "test_image": "python:3.12-slim", "test_command": "pip install -r requirements.txt pytest && pytest -q",
     "release_command": "python manage.py migrate", "dockerfile": 'FROM python:3.12-slim\nWORKDIR /app\nCOPY requirements.txt .\nRUN pip install --no-cache-dir -r requirements.txt\nCOPY . .\nARG APP_VERSION=dev\nENV APP_VERSION=$APP_VERSION PYTHONUNBUFFERED=1\nRUN useradd -m app\nUSER app\nEXPOSE 8000\nHEALTHCHECK CMD python -c "import urllib.request as u;u.urlopen(\'http://127.0.0.1:8000/health\')" || exit 1\nCMD ["python", "-m", "uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8000"]\n'},
    {"id": "java", "name": "Java (Spring Boot, Maven)", "container_port": 8080, "health_path": "/actuator/health", "test_image": "maven:3.9-eclipse-temurin-21", "test_command": "mvn -q test",
     "release_command": "", "dockerfile": 'FROM maven:3.9-eclipse-temurin-21 AS build\nWORKDIR /src\nCOPY pom.xml .\nRUN mvn -q dependency:go-offline\nCOPY src ./src\nRUN mvn -q package -DskipTests\n\nFROM eclipse-temurin:21-jre\nWORKDIR /app\nCOPY --from=build /src/target/*.jar app.jar\nARG APP_VERSION=dev\nENV APP_VERSION=$APP_VERSION\nRUN useradd -m app\nUSER app\nEXPOSE 8080\nHEALTHCHECK CMD curl -fs http://127.0.0.1:8080/actuator/health || exit 1\nENTRYPOINT ["java", "-jar", "app.jar"]\n'},
    {"id": "go", "name": "Go", "container_port": 8080, "health_path": "/health", "test_image": "golang:1.23-alpine", "test_command": "go test ./...",
     "release_command": "", "dockerfile": 'FROM golang:1.23-alpine AS build\nWORKDIR /src\nCOPY go.* ./\nRUN go mod download\nCOPY . .\nRUN CGO_ENABLED=0 go build -o /out/app .\n\nFROM gcr.io/distroless/static:nonroot\nCOPY --from=build /out/app /app\nARG APP_VERSION=dev\nENV APP_VERSION=$APP_VERSION\nUSER nonroot\nEXPOSE 8080\n# imagem distroless não tem curl/wget: faça o seu app aceitar a flag -healthcheck (GET /health em 127.0.0.1)\nHEALTHCHECK CMD ["/app", "-healthcheck"]\nENTRYPOINT ["/app"]\n'},
    {"id": "static", "name": "Site estático (HTML/CSS/JS com Nginx)", "container_port": 8080, "health_path": "/", "test_image": "", "test_command": "",
     "release_command": "", "dockerfile": 'FROM nginxinc/nginx-unprivileged:alpine\nCOPY . /usr/share/nginx/html\nARG APP_VERSION=dev\nENV APP_VERSION=$APP_VERSION\nUSER 101\nEXPOSE 8080\nHEALTHCHECK CMD wget -qO- http://127.0.0.1:8080/ || exit 1\n'},
]


def _toml(t) -> str:
    out = ["[app]", f"port = {t['container_port']}", f'health_path = "{t["health_path"]}"', ""]
    if t["test_command"]:
        out += ["[test]", f'image = "{t["test_image"]}"', f'command = "{t["test_command"]}"', ""]
    out += ["[security]", "trivy = true", "trivy_block = false   # true: CVE crítica com correção impede a publicação", "", "[deploy]", "backup = true       # backup dos bancos vinculados antes de cada publicação", "approval = false", ""]
    if t["release_command"]:
        out += ["[release]", f'command = "{t["release_command"]}"   # roda na imagem nova antes de trocar a produção', ""]
    out += ["[env]            # variáveis NÃO secretas, versionadas junto com o código", 'LOG_LEVEL = "info"', "", "[resources]", 'memory = "512m"', 'cpus = "1"']
    return "\n".join(out) + "\n"


for _t in TEMPLATES:
    _t["opshub_toml"] = _toml(_t)


class AppConfigMixin(Area):
    # ------------------------------------------------------------------ modelos
    def templates(self):
        return TEMPLATES

    # ------------------------------------------------------------------ grupos de variáveis compartilhadas
    def env_groups(self, actor, reveal=False) -> list[Any]:
        if reveal:
            self.require(actor, "admin")
            self.db.audit(actor["username"], "grupo_env.revelado")
        out = []
        for g in self.db.q("SELECT * FROM env_groups ORDER BY name"):
            vars_ = self.db.q("SELECT key,value,secret FROM env_group_vars WHERE group_id=? ORDER BY key", (g["id"],))
            out.append({"id": g["id"], "name": g["name"], "description": g["description"],
                        "vars": [{"key": v["key"], "value": v["value"] if (reveal or not v["secret"] or is_ref(v["value"])) else "••••••••", "secret": bool(v["secret"])} for v in vars_],
                        "apps": [{"id": a["id"], "name": a["name"]} for a in self.db.q("SELECT a.id,a.name FROM app_env_groups x JOIN apps a ON a.id=x.app_id WHERE x.group_id=?", (g["id"],))]})
        return out

    def create_env_group(self, actor, name, description="") -> int:
        self.require(actor, "dev")
        name = name.strip().lower()
        if not re.match(r"^[a-z0-9][a-z0-9-]{1,38}[a-z0-9]$", name):
            raise self.Error("nome: 3 a 40 caracteres, minúsculas, números e hífen", 400, {"field": "name"})
        if self.db.one("SELECT id FROM env_groups WHERE name=?", (name,)):
            raise self.Error("já existe um grupo com esse nome", 409, {"field": "name"})
        gid = self.db.x("INSERT INTO env_groups(name,description) VALUES(?,?)", (name, description[:200]))
        self.db.audit(actor["username"], "grupo_env.criado", name)
        return gid

    def set_group_vars(self, actor, gid, items, delete=()) -> None:
        self.require(actor, "dev")
        g = self.db.one("SELECT * FROM env_groups WHERE id=?", (gid,))
        if not g:
            raise self.Error("grupo não encontrado", 404)
        old = {r["key"]: r["value"] for r in self.db.q("SELECT key,value FROM env_group_vars WHERE group_id=?", (gid,))}
        for it in items:
            self.p.vaults.check_env_ref(actor, str(it.get("value", "")), previous=old.get(str(it.get("key", ""))))
        for it in items:
            k, v = str(it.get("key", "")), str(it.get("value", ""))
            if not ENVKEY.match(k):
                raise self.Error(f"nome de variável inválido: {k}")
            if "\n" in v or "\r" in v:
                raise self.Error(f"o valor de {k} não pode ter quebra de linha")
            if v == "••••••••":
                continue
            self.db.x("INSERT INTO env_group_vars(group_id,key,value,secret) VALUES(?,?,?,?) ON CONFLICT(group_id,key) DO UPDATE SET value=excluded.value, secret=excluded.secret",
                      (gid, k, self.db.seal(v), 1 if it.get("secret", True) else 0))
        for k in delete:
            self.db.x("DELETE FROM env_group_vars WHERE group_id=? AND key=?", (gid, k))
        self.db.audit(actor["username"], "grupo_env.alterado", g["name"], ",".join([i["key"] for i in items] + [f"-{k}" for k in delete]))

    def delete_env_group(self, actor, gid) -> None:
        self.require(actor, "admin")
        g = self.db.one("SELECT * FROM env_groups WHERE id=?", (gid,))
        if not g:
            raise self.Error("grupo não encontrado", 404)
        if self.db.one("SELECT 1 FROM app_env_groups WHERE group_id=?", (gid,)):
            raise self.Error("desvincule o grupo das aplicações antes de remover", 409)
        for t in ("env_group_vars", "env_groups"):
            self.db.x(f"DELETE FROM {t} WHERE {'group_id' if t == 'env_group_vars' else 'id'}=?", (gid,))
        self.db.audit(actor["username"], "grupo_env.removido", g["name"])

    def attach_env_group(self, actor, app_id, gid, attach=True) -> None:
        self.require(actor, "dev")
        a = self.get_app(app_id)
        g = self.db.one("SELECT * FROM env_groups WHERE id=?", (gid,))
        if not g:
            raise self.Error("grupo não encontrado", 404)
        if attach:
            self.db.x("INSERT OR IGNORE INTO app_env_groups(app_id,group_id) VALUES(?,?)", (app_id, gid))
        else:
            self.db.x("DELETE FROM app_env_groups WHERE app_id=? AND group_id=?", (app_id, gid))
        self.db.audit(actor["username"], "grupo_env.vinculado" if attach else "grupo_env.desvinculado", f"{a['name']}↔{g['name']}")

    def app_env_groups(self, app_id) -> list[Any]:
        return [r["group_id"] for r in self.db.q("SELECT group_id FROM app_env_groups WHERE app_id=?", (app_id,))]

    def effective_env(self, app_id) -> dict[Any, Any]:
        """Variáveis como estão guardadas; as que moram num cofre externo continuam como referência (veja `runtime_env`).

        Prioridade (menor → maior): grupos compartilhados < [env] do opshub.toml < variáveis da aplicação < URLs dos bancos."""
        env = {}
        for r in self.db.q("SELECT v.key,v.value FROM app_env_groups x JOIN env_group_vars v ON v.group_id=x.group_id WHERE x.app_id=? ORDER BY x.group_id", (app_id,)):
            env[r["key"]] = r["value"]
        a = self.db.one("SELECT repo_env FROM apps WHERE id=?", (app_id,))
        try:
            env.update(json.loads(a["repo_env"] or "{}"))
        except ValueError:
            pass
        env.update({r["key"]: r["value"] for r in self.db.q("SELECT key,value FROM envs WHERE app_id=?", (app_id,))})
        for l in self.db.q("SELECT d.*, ad.env_name FROM app_databases ad JOIN databases d ON d.id=ad.database_id WHERE ad.app_id=?", (app_id,)):
            env[l["env_name"]] = self.p.data.db_url(l)
        return env

    def env_sources(self, app_id) -> dict[Any, Any]:
        """Mostra de onde vem cada variável (sem valores secretos) — ajuda a entender a prioridade."""
        src = {}
        for r in self.db.q("SELECT v.key,v.secret,g.name FROM app_env_groups x JOIN env_group_vars v ON v.group_id=x.group_id JOIN env_groups g ON g.id=x.group_id WHERE x.app_id=?", (app_id,)):
            src[r["key"]] = {"from": f"grupo {r['name']}", "secret": bool(r["secret"])}
        a = self.db.one("SELECT repo_env FROM apps WHERE id=?", (app_id,))
        for k in json.loads(a["repo_env"] or "{}"):
            src[k] = {"from": "opshub.toml", "secret": False}
        for r in self.db.q("SELECT key,secret FROM envs WHERE app_id=?", (app_id,)):
            src[r["key"]] = {"from": "aplicação", "secret": bool(r["secret"])}
        for l in self.db.q("SELECT d.name, ad.env_name FROM app_databases ad JOIN databases d ON d.id=ad.database_id WHERE ad.app_id=?", (app_id,)):
            src[l["env_name"]] = {"from": f"banco {l['name']}", "secret": True}
        return src

    # ------------------------------------------------------------------ volumes persistentes
    def volumes(self, app_id) -> list[dict[str, Any]]:
        a = self.get_app(app_id)
        return [{"name": v["name"], "path": v["path"], "volume": f"tb-vol-{a['slug']}-{v['name']}"} for v in self.db.q("SELECT * FROM app_volumes WHERE app_id=? ORDER BY name", (app_id,))]

    def volume_mounts(self, app_id) -> list[tuple[Any, Any]]:
        return [(v["volume"], v["path"]) for v in self.volumes(app_id)]

    def set_volumes(self, actor, app_id, items) -> None:
        self.require(actor, "dev")
        a = self.get_app(app_id)
        if a["kind"] == "compose":
            raise self.Error("os volumes desta aplicação vêm do arquivo do Compose, no repositório", 409)
        if len(items) > 5:
            raise self.Error("no máximo 5 volumes por aplicação")
        seen, paths = set(), set()
        for it in items:
            n, p = str(it.get("name", "")), str(it.get("path", ""))
            if not VOL.match(n):
                raise self.Error("nome do volume: minúsculas, números e hífen")
            if not p.startswith("/") or ".." in p.split("/") or "\n" in p or p.rstrip("/") in RESERVED_PATHS or not re.match(r"^/[A-Za-z0-9._/-]+$", p):
                raise self.Error(f"caminho de montagem inválido: {p}")
            if n in seen or p in paths:
                raise self.Error("nome ou caminho de volume repetido")
            seen.add(n); paths.add(p)
        self.db.x("DELETE FROM app_volumes WHERE app_id=?", (app_id,))
        for it in items:
            self.db.x("INSERT INTO app_volumes(app_id,name,path) VALUES(?,?,?)", (app_id, it["name"], it["path"]))
        self.db.audit(actor["username"], "volumes.alterados", a["name"], ",".join(f"{i['name']}:{i['path']}" for i in items))

    # ------------------------------------------------------------------ exportar / importar como código
    EXPORT_KEYS = ("branch", "context_dir", "dockerfile", "container_port", "health_path", "test_image", "test_command", "trivy", "trivy_block", "auto_deploy", "deploy_window", "memory", "cpus",
                   "replicas", "domain", "require_approval", "backup_before_deploy", "release_command", "require_ci", "custom_stages", "kind", "schedule", "run_command", "compose_file", "compose_service")

    def export_app(self, actor, app_id) -> dict[str, Any]:
        self.require(actor, "dev")
        a = self.get_app(app_id)
        envs = self.db.q("SELECT key,value,secret FROM envs WHERE app_id=? ORDER BY key", (app_id,))
        d = {"opshub_export": 1, "name": a["name"], "repo_url": gitops.redact_url(a["repo_url"]),
             **{k: a[k] for k in self.EXPORT_KEYS}, "tags": json.loads(a["tags"] or "[]"),
             "env": [{"key": e["key"], "value": None if e["secret"] else e["value"], "secret": bool(e["secret"])} for e in envs],
             "env_groups": [g["name"] for g in self.db.q("SELECT g.name FROM app_env_groups x JOIN env_groups g ON g.id=x.group_id WHERE x.app_id=? ORDER BY g.name", (app_id,))],
             "volumes": [{"name": v["name"], "path": v["path"]} for v in self.volumes(app_id)],
             "databases": [{"name": r["name"], "env_name": r["env_name"]} for r in self.db.q("SELECT d.name, ad.env_name FROM app_databases ad JOIN databases d ON d.id=ad.database_id WHERE ad.app_id=?", (app_id,))]}
        self.db.audit(actor["username"], "app.exportada", a["name"])
        return d

    def export_all(self, actor) -> dict[str, Any]:
        self.require(actor, "admin")
        groups = []
        for g in self.db.q("SELECT * FROM env_groups ORDER BY name"):
            vs = self.db.q("SELECT key,value,secret FROM env_group_vars WHERE group_id=? ORDER BY key", (g["id"],))
            groups.append({"name": g["name"], "description": g["description"], "vars": [{"key": v["key"], "value": None if v["secret"] else v["value"], "secret": bool(v["secret"])} for v in vs]})
        return {"opshub_export_all": 1, "apps": [self.export_app(actor, a["id"]) for a in self.db.q("SELECT id FROM apps ORDER BY name")], "env_groups": groups,
                "servers": [{"name": s["name"], "host": s["host"], "ssh_user": s["ssh_user"], "ssh_port": s["ssh_port"]} for s in self.db.q("SELECT * FROM servers ORDER BY name")]}

    def import_app(self, actor, d, repo_url=None, name=None) -> dict[str, Any]:
        """Cria uma aplicação a partir de um export. Segredos nunca viajam no arquivo: voltam como pendências a preencher."""
        self.require(actor, "dev")
        if not isinstance(d, dict) or 1 not in (d.get(f"{who}_export") for who in (legacy.NAME, legacy.OLD)):
            raise self.Error("arquivo de exportação inválido")
        url = repo_url or d.get("repo_url", "")
        body = {"name": name or d.get("name", ""), "repo_url": url, **{k: d[k] for k in (*self.EXPORT_KEYS, "tags") if k in d and d[k] is not None}}
        notes = []
        if body.get("domain") and self.p.network.domain_owner(body["domain"].lower()):
            notes.append(f"o domínio {body['domain']} já pertence a outra aplicação e não foi copiado")
            body["domain"] = ""
        aid = self.create_app(actor, body)
        missing = []
        items = []
        for e in d.get("env", []):
            if e.get("value") is None:
                missing.append(e["key"])
            else:
                items.append({"key": e["key"], "value": e["value"], "secret": bool(e.get("secret"))})
        if items:
            self.set_env(actor, aid, items)
        if d.get("volumes") and d.get("kind") != "compose":
            self.set_volumes(actor, aid, d["volumes"])
        for gname in d.get("env_groups", []):
            g = self.db.one("SELECT id FROM env_groups WHERE name=?", (gname,))
            if g:
                self.attach_env_group(actor, aid, g["id"])
            else:
                notes.append(f"grupo de variáveis '{gname}' não existe neste painel")
        for dbl in d.get("databases", []):
            row = self.db.one("SELECT id FROM databases WHERE name=?", (dbl["name"],))
            if row:
                self.p.data.link_database(actor, aid, row["id"], dbl.get("env_name"))
            else:
                notes.append(f"banco '{dbl['name']}' não existe neste painel")
        self.db.audit(actor["username"], "app.importada", body["name"])
        return {"id": aid, "missing_secrets": missing, "notes": notes}
