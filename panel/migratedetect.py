"""Acha as migrações de banco que o projeto já usa, pelo arquivo de cada ferramenta, e diz o comando que as aplica.

Só lê arquivos. O comando vira a etapa Release, que roda na imagem nova antes de trocar a versão no ar. Quando é o próprio programa que migra ao
subir (Flyway, Liquibase, `start` com migrate), não há comando: a sugestão é só o backup antes de publicar."""
import json
import re
from typing import Any

from .stackbase import Project

PRISMA_ENGINES = {"postgresql": "postgres", "postgres": "postgres", "mysql": "mysql", "mongodb": ""}
# nomes usados em package.json para aplicar migrações; os que levam `dev`, `create`, `reset` ou `undo` mexem no projeto e ficam de fora
SCRIPT = re.compile(r"^(?:(?:db|prisma|typeorm|knex|sequelize|drizzle)[:.-])?(?:migrate|migrations?)(?:[:.-](?:deploy|prod|production|run|up|latest))?$")
UNSAFE = re.compile(r"\bdev\b|reset|\bundo\b|rollback|\bdown\b|create|generate")


def _found(tool, reason, command="", engine="", env="") -> dict[str, Any]:
    return {"tool": tool, "reason": reason, "command": command, "at_start": not command, "engine": engine, "env": env}


def _node(p) -> dict[str, Any] | None:
    try:
        pkg = json.loads(p.read("package.json") or "{}")
        scripts, deps = pkg.get("scripts") or {}, {**(pkg.get("dependencies") or {}), **(pkg.get("devDependencies") or {})}
    except (ValueError, AttributeError, TypeError):
        return None
    tool = next((name for dep, name in (("prisma", "Prisma"), ("@prisma/client", "Prisma"), ("drizzle-kit", "Drizzle"), ("knex", "Knex"), ("sequelize-cli", "Sequelize"), ("typeorm", "TypeORM"), ("node-pg-migrate", "node-pg-migrate"))
                 if dep in deps), "")
    if any("migrate" in str(scripts.get(k) or "") and not UNSAFE.search(str(scripts[k])) for k in ("start", "prestart", "start:prod")):
        return _found(tool or "o script do projeto", "script start do package.json")
    schema = next((f for f in ("prisma/schema.prisma", "schema.prisma") if p.has(f)), None)
    if schema and (p.root / schema).parent.joinpath("migrations").is_dir():
        text = p.read(schema)
        engine, env = re.search(r'provider\s*=\s*"(\w+)"', re.sub(r"(?s)generator\s+\w+\s*\{.*?\}", "", text)), re.search(r'url\s*=\s*env\("(\w+)"\)', text)
        if engine and engine[1] == "sqlite":        # o arquivo do banco nasce dentro do container do Release e some com ele
            return None
        return _found("Prisma", schema, "npx prisma migrate deploy", PRISMA_ENGINES.get(engine[1], "") if engine else "", env[1] if env else "")
    name = next((k for k in scripts if SCRIPT.match(k) and not UNSAFE.search(f"{k} {scripts[k]}")), None)
    if name:
        return _found(tool or "o script do projeto", f"script {name} do package.json", f"npm run {name}")
    if p.first("knexfile.js", "knexfile.cjs", "knexfile.mjs") and (p.root / "migrations").is_dir():
        return _found("Knex", "knexfile e pasta migrations", "npx knex migrate:latest")
    if "sequelize-cli" in deps and (p.has(".sequelizerc") or (p.root / "migrations").is_dir()):
        return _found("Sequelize", "sequelize-cli no package.json", "npx sequelize-cli db:migrate")
    drizzle = p.first("drizzle.config.ts", "drizzle.config.js")
    return _found("Drizzle", drizzle, "npx drizzle-kit migrate") if drizzle and "drizzle-kit" in deps else None


def _python(p) -> dict[str, Any] | None:
    if p.has("manage.py"):
        m = re.search(r"DJANGO_SETTINGS_MODULE['\"]\s*,\s*['\"]([\w.]+)['\"]", p.read("manage.py"))
        conf = p.read(m[1].replace(".", "/") + ".py") if m else ""
        if "sqlite3" in conf and not re.search(r"postgres|mysql|dj_database_url|environ|getenv|config\(", conf):
            return None
        return _found("Django", "manage.py", "python manage.py migrate --noinput")
    if p.has("alembic.ini"):
        return _found("Alembic", "alembic.ini", "alembic upgrade head")
    return _found("Flask-Migrate", "migrations/alembic.ini", "flask db upgrade") if p.has("migrations/alembic.ini") else None


def _java(p):
    marker = p.first("pom.xml", "build.gradle", "build.gradle.kts")
    text = p.read(marker) if marker else ""
    return next((_found(name, marker) for key, name in (("flyway", "Flyway"), ("liquibase", "Liquibase")) if key in text), None)


def _other(p) -> dict[str, Any] | None:
    if p.has("artisan") and (p.root / "database/migrations").is_dir():
        return _found("Laravel", "database/migrations", "php artisan migrate --force")
    if p.has("Gemfile") and (p.root / "db/migrate").is_dir():
        return _found("Rails", "db/migrate", "bundle exec rails db:migrate")
    for name in ("Program.cs", "Startup.cs"):
        if re.search(r"\.Database\.Migrate(?:Async)?\(", p.read(name)):
            return _found("Entity Framework", name)
    return None


def detect(folder) -> dict[str, Any] | None:
    """{tool, reason, command, at_start, engine, env} ou None. `own_image`: o projeto tem Dockerfile, então o painel não sabe se a ferramenta vai junto."""
    p = Project(folder, 0, "/", False)
    found = next((m for m in (find(p) for find in (_node, _python, _java, _other)) if m), None)
    if not found:
        return None
    script = p.read("Dockerfile") + p.read("docker-entrypoint.sh") + p.read("entrypoint.sh")
    if found["command"] and re.search(r"(?m)^\s*(?:CMD|ENTRYPOINT)\b.*migrat|^\s*[^#\s].*migrat.*(?:upgrade|deploy|--noinput|--force)", script):
        found.update(command="", at_start=True, reason="comando de partida do container")
    return {**found, "own_image": p.has("Dockerfile")}
