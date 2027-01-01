"""Templates de um clique: projeto inicial (código mínimo + Dockerfile + opsteira.toml) para as stacks mais comuns."""
import base64
import io
import json
import re
import zipfile
from pathlib import Path
from typing import Any

from . import gitops
from .area import Area
from .templates_compose import TEMPLATE as TEMPLATE_COMPOSE

IGNORE = "node_modules\n.git\n.env\n*.log\ndist\n.next\ntarget\n"


def _dockerfile_node(extra="") -> str:
    return f"""FROM node:22-alpine AS build
WORKDIR /app
COPY package*.json ./
RUN npm install
COPY . .
{extra}
FROM node:22-alpine
WORKDIR /app
ENV NODE_ENV=production
COPY --from=build /app .
USER node
EXPOSE 3000
HEALTHCHECK --interval=30s --timeout=3s CMD wget -qO- http://127.0.0.1:${{PORT:-3000}}/health || exit 1
"""


TEMPLATES: dict[str, dict[str, Any]] = {
    "nestjs": {
        "name": "NestJS (API)", "stack": "Node 22 · NestJS · TypeScript", "kind": "web", "port": 3000, "health": "/health", "needs_db": None,
        "desc": "API REST com /health e /version, testes com Jest e Dockerfile multi-stage.",
        "test_image": "node:22-alpine", "test_command": "npm install && npm test",
        "files": {
            "package.json": json.dumps({"name": "api-nestjs", "version": "1.0.0", "private": True, "scripts": {"build": "tsc -p tsconfig.json", "start": "node dist/main.js", "test": "jest"},
                                        "dependencies": {"@nestjs/common": "^10.4.0", "@nestjs/core": "^10.4.0", "@nestjs/platform-express": "^10.4.0", "reflect-metadata": "^0.2.2", "rxjs": "^7.8.1"},
                                        "devDependencies": {"@types/jest": "^29.5.12", "@types/node": "^22.0.0", "jest": "^29.7.0", "ts-jest": "^29.2.0", "typescript": "^5.5.0"},
                                        "jest": {"preset": "ts-jest", "testEnvironment": "node", "testMatch": ["**/*.spec.ts"]}}, indent=2) + "\n",
            "tsconfig.json": json.dumps({"compilerOptions": {"module": "commonjs", "target": "ES2022", "outDir": "dist", "rootDir": "src", "strict": True, "experimentalDecorators": True, "emitDecoratorMetadata": True, "skipLibCheck": True}, "include": ["src"]}, indent=2) + "\n",
            "src/main.ts": "import 'reflect-metadata';\nimport { NestFactory } from '@nestjs/core';\nimport { AppModule } from './app.module';\n\nasync function bootstrap() {\n  const app = await NestFactory.create(AppModule);\n  await app.listen(Number(process.env.PORT) || 3000, '0.0.0.0');\n}\nbootstrap();\n",
            "src/app.module.ts": "import { Module } from '@nestjs/common';\nimport { AppController } from './app.controller';\n\n@Module({ controllers: [AppController] })\nexport class AppModule {}\n",
            "src/app.controller.ts": "import { Controller, Get } from '@nestjs/common';\n\n@Controller()\nexport class AppController {\n  @Get('health')\n  health() {\n    return { status: 'ok' };\n  }\n\n  // o painel confere se o container novo devolve o commit esperado\n  @Get('version')\n  version() {\n    return { version: process.env.APP_VERSION || 'dev' };\n  }\n\n  @Get()\n  hello() {\n    return { message: 'Olá do NestJS na Opsteira' };\n  }\n}\n",
            "src/app.controller.spec.ts": "import { AppController } from './app.controller';\n\ndescribe('AppController', () => {\n  const c = new AppController();\n  it('health responde ok', () => expect(c.health()).toEqual({ status: 'ok' }));\n  it('version usa APP_VERSION', () => {\n    process.env.APP_VERSION = 'abc1234';\n    expect(c.version()).toEqual({ version: 'abc1234' });\n  });\n});\n",
            "Dockerfile": _dockerfile_node("RUN npm run build && npm prune --omit=dev").replace('USER node', 'CMD ["node", "dist/main.js"]\nUSER node').replace('CMD ["node", "dist/main.js"]\nUSER node\nEXPOSE 3000', 'USER node\nEXPOSE 3000') + 'CMD ["node", "dist/main.js"]\n',
            ".dockerignore": IGNORE,
        },
    },
    "spring-boot": {
        "name": "Spring Boot (API)", "stack": "Java 21 · Spring Boot 3 · Maven", "kind": "web", "port": 8080, "health": "/health", "needs_db": None,
        "desc": "API REST com /health e /version, teste JUnit e build Maven multi-stage com JRE enxuto.",
        "test_image": "maven:3.9-eclipse-temurin-21", "test_command": "mvn -B -q test",
        "files": {
            "pom.xml": """<?xml version="1.0" encoding="UTF-8"?>
<project xmlns="http://maven.apache.org/POM/4.0.0" xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance" xsi:schemaLocation="http://maven.apache.org/POM/4.0.0 https://maven.apache.org/xsd/maven-4.0.0.xsd">
  <modelVersion>4.0.0</modelVersion>
  <parent><groupId>org.springframework.boot</groupId><artifactId>spring-boot-starter-parent</artifactId><version>3.3.5</version></parent>
  <groupId>br.com.exemplo</groupId><artifactId>api</artifactId><version>1.0.0</version>
  <properties><java.version>21</java.version></properties>
  <dependencies>
    <dependency><groupId>org.springframework.boot</groupId><artifactId>spring-boot-starter-web</artifactId></dependency>
    <dependency><groupId>org.springframework.boot</groupId><artifactId>spring-boot-starter-test</artifactId><scope>test</scope></dependency>
  </dependencies>
  <build><finalName>app</finalName><plugins><plugin><groupId>org.springframework.boot</groupId><artifactId>spring-boot-maven-plugin</artifactId></plugin></plugins></build>
</project>
""",
            "src/main/resources/application.properties": "server.port=${PORT:8080}\nserver.address=0.0.0.0\n",
            "src/main/java/br/com/exemplo/Application.java": "package br.com.exemplo;\n\nimport org.springframework.boot.SpringApplication;\nimport org.springframework.boot.autoconfigure.SpringBootApplication;\n\n@SpringBootApplication\npublic class Application {\n    public static void main(String[] args) {\n        SpringApplication.run(Application.class, args);\n    }\n}\n",
            "src/main/java/br/com/exemplo/HealthController.java": "package br.com.exemplo;\n\nimport java.util.Map;\nimport org.springframework.web.bind.annotation.GetMapping;\nimport org.springframework.web.bind.annotation.RestController;\n\n@RestController\npublic class HealthController {\n    @GetMapping(\"/health\")\n    public Map<String, String> health() {\n        return Map.of(\"status\", \"ok\");\n    }\n\n    // o painel confere se o container novo devolve o commit esperado\n    @GetMapping(\"/version\")\n    public Map<String, String> version() {\n        String v = System.getenv(\"APP_VERSION\");\n        return Map.of(\"version\", v == null ? \"dev\" : v);\n    }\n}\n",
            "src/test/java/br/com/exemplo/HealthControllerTest.java": "package br.com.exemplo;\n\nimport static org.junit.jupiter.api.Assertions.assertEquals;\n\nimport org.junit.jupiter.api.Test;\n\nclass HealthControllerTest {\n    @Test\n    void healthIsOk() {\n        assertEquals(\"ok\", new HealthController().health().get(\"status\"));\n    }\n}\n",
            "Dockerfile": "FROM maven:3.9-eclipse-temurin-21 AS build\nWORKDIR /src\nCOPY pom.xml .\nRUN mvn -B -q dependency:go-offline\nCOPY src ./src\nRUN mvn -B -q package -DskipTests\n\nFROM eclipse-temurin:21-jre-alpine\nWORKDIR /app\nCOPY --from=build /src/target/app.jar app.jar\nRUN adduser -D -u 10001 app\nUSER app\nEXPOSE 8080\nHEALTHCHECK --interval=30s --timeout=3s --start-period=40s CMD wget -qO- http://127.0.0.1:${PORT:-8080}/health || exit 1\nCMD [\"java\", \"-XX:MaxRAMPercentage=75\", \"-jar\", \"app.jar\"]\n",
            ".dockerignore": IGNORE,
        },
    },
    "nextjs-postgres": {
        "name": "Next.js + PostgreSQL", "stack": "Node 22 · Next.js 14 · PostgreSQL", "kind": "web", "port": 3000, "health": "/api/health", "needs_db": "postgres",
        "desc": "App com página e API que usam o Postgres. O painel cria o banco e liga DATABASE_URL sozinho.",
        "test_image": "node:22-alpine", "test_command": "node --test",
        "files": {
            "package.json": json.dumps({"name": "app-next", "version": "1.0.0", "private": True, "scripts": {"dev": "next dev", "build": "next build", "start": "next start -H 0.0.0.0", "test": "node --test"},
                                        "dependencies": {"next": "^14.2.0", "react": "^18.3.0", "react-dom": "^18.3.0", "pg": "^8.12.0"}}, indent=2) + "\n",
            "next.config.js": "/** @type {import('next').NextConfig} */\nmodule.exports = { output: 'standalone' };\n",
            "lib/health.js": "// separado do Next para poder ser testado sem subir o servidor\nfunction healthPayload(dbOk) {\n  return { status: dbOk ? 'ok' : 'degraded', db: dbOk };\n}\nmodule.exports = { healthPayload };\n",
            "lib/db.js": "const { Pool } = require('pg');\nlet pool;\nfunction getPool() {\n  if (!process.env.DATABASE_URL) return null;\n  pool = pool || new Pool({ connectionString: process.env.DATABASE_URL, max: 5 });\n  return pool;\n}\nmodule.exports = { getPool };\n",
            "app/layout.js": "export const metadata = { title: 'App Opsteira' };\nexport default function Layout({ children }) {\n  return (<html lang=\"pt-BR\"><body style={{ fontFamily: 'system-ui', margin: 32 }}>{children}</body></html>);\n}\n",
            "app/page.js": "import { getPool } from '../lib/db';\n\nexport const dynamic = 'force-dynamic';\n\nexport default async function Home() {\n  const pool = getPool();\n  let count = null;\n  if (pool) {\n    await pool.query('CREATE TABLE IF NOT EXISTS visitas (id serial PRIMARY KEY, quando timestamptz DEFAULT now())');\n    await pool.query('INSERT INTO visitas DEFAULT VALUES');\n    count = (await pool.query('SELECT count(*)::int AS n FROM visitas')).rows[0].n;\n  }\n  return (<main><h1>Next.js + PostgreSQL na Opsteira</h1><p>{count === null ? 'Sem banco ligado (defina DATABASE_URL).' : `Visitas registradas no banco: ${count}`}</p></main>);\n}\n",
            "app/api/health/route.js": "import { getPool } from '../../../lib/db';\nimport { healthPayload } from '../../../lib/health';\n\nexport const dynamic = 'force-dynamic';\n\nexport async function GET() {\n  const pool = getPool();\n  let ok = true;\n  if (pool) {\n    try { await pool.query('SELECT 1'); } catch { ok = false; }\n  }\n  return Response.json(healthPayload(ok), { status: ok ? 200 : 503 });\n}\n",
            "app/version/route.js": "export const dynamic = 'force-dynamic';\nexport function GET() {\n  return Response.json({ version: process.env.APP_VERSION || 'dev' });\n}\n",
            "test/health.test.js": "const test = require('node:test');\nconst assert = require('node:assert');\nconst { healthPayload } = require('../lib/health');\n\ntest('health ok', () => assert.deepStrictEqual(healthPayload(true), { status: 'ok', db: true }));\ntest('health degradado', () => assert.strictEqual(healthPayload(false).status, 'degraded'));\n",
            "Dockerfile": "FROM node:22-alpine AS build\nWORKDIR /app\nCOPY package*.json ./\nRUN npm install\nCOPY . .\nRUN npm run build\n\nFROM node:22-alpine\nWORKDIR /app\nENV NODE_ENV=production HOSTNAME=0.0.0.0\nCOPY --from=build /app/.next/standalone ./\nCOPY --from=build /app/.next/static ./.next/static\nUSER node\nEXPOSE 3000\nHEALTHCHECK --interval=30s --timeout=3s CMD wget -qO- http://127.0.0.1:${PORT:-3000}/api/health || exit 1\nCMD [\"node\", \"server.js\"]\n",
            ".dockerignore": IGNORE,
        },
    },
    "node-worker": {
        "name": "Worker em segundo plano", "stack": "Node 22 · processo contínuo, sem porta", "kind": "worker", "port": 0, "health": "/", "needs_db": None,
        "desc": "Processo que fica rodando (fila, consumidor). Sem HTTP, o painel acompanha pelo estado do container.",
        "test_image": "node:22-alpine", "test_command": "node --test", "run_command": "node worker.js",
        "files": {
            "package.json": json.dumps({"name": "worker", "version": "1.0.0", "private": True, "scripts": {"start": "node worker.js", "test": "node --test"}}, indent=2) + "\n",
            "lib.js": "function processar(job) {\n  return { ...job, ok: true };\n}\nmodule.exports = { processar };\n",
            "worker.js": "const { processar } = require('./lib');\n\nconsole.log('worker iniciado', process.env.APP_VERSION || 'dev');\nlet parar = false;\nprocess.on('SIGTERM', () => { parar = true; });\n\n// troque pelo seu consumidor real (Redis, RabbitMQ, SQS...)\nsetInterval(() => {\n  if (parar) process.exit(0);\n  console.log('tick', JSON.stringify(processar({ id: Date.now() })));\n}, 5000);\n",
            "test/lib.test.js": "const test = require('node:test');\nconst assert = require('node:assert');\nconst { processar } = require('../lib');\n\ntest('processa job', () => assert.strictEqual(processar({ id: 1 }).ok, true));\n",
            "Dockerfile": "FROM node:22-alpine\nWORKDIR /app\nCOPY package*.json ./\nCOPY . .\nUSER node\nHEALTHCHECK --interval=30s CMD pgrep node || exit 1\nCMD [\"node\", \"worker.js\"]\n",
            ".dockerignore": IGNORE,
        },
    },
    "python-cron": {
        "name": "Cron job em Python", "stack": "Python 3.12 · tarefa agendada", "kind": "cron", "port": 0, "health": "/", "needs_db": None,
        "desc": "Script que roda no horário agendado (padrão: todo dia às 03:00), com histórico e alerta de falha.",
        "test_image": "python:3.12-slim", "test_command": "python -m unittest -q", "run_command": "python tarefa.py", "schedule": "0 3 * * *",
        "files": {
            "tarefa.py": "import os\nimport sys\nfrom datetime import datetime\n\n\ndef executar():\n    # troque pelo trabalho real: relatório, limpeza, sincronização...\n    print(f\"tarefa executada em {datetime.now().isoformat()} (versão {os.environ.get('APP_VERSION', 'dev')})\")\n    return 0\n\n\nif __name__ == \"__main__\":\n    sys.exit(executar())\n",
            "test_tarefa.py": "import unittest\n\nimport tarefa\n\n\nclass TarefaTest(unittest.TestCase):\n    def test_retorna_zero(self):\n        self.assertEqual(tarefa.executar(), 0)\n\n\nif __name__ == \"__main__\":\n    unittest.main()\n",
            "Dockerfile": "FROM python:3.12-slim\nWORKDIR /app\nCOPY . .\nRUN useradd -u 10001 app\nUSER app\nHEALTHCHECK CMD true\nCMD [\"python\", \"tarefa.py\"]\n",
            ".dockerignore": "__pycache__\n.git\n.env\n",
        },
    },
    "static-nginx": {
        "name": "Site estático (Nginx)", "stack": "HTML/CSS/JS · Nginx", "kind": "web", "port": 8080, "health": "/health", "needs_db": None,
        "desc": "Site simples servido por Nginx sem privilégios, com /health e cache de arquivos estáticos.",
        "test_image": "alpine:3.20", "test_command": "test -f public/index.html",
        "files": {
            "public/index.html": "<!doctype html>\n<html lang=\"pt-BR\"><head><meta charset=\"utf-8\"><meta name=\"viewport\" content=\"width=device-width,initial-scale=1\"><title>Meu site</title></head>\n<body style=\"font-family:system-ui;margin:48px\"><h1>Meu primeiro site está no ar</h1><p>Edite public/index.html e faça commit: o painel publica sozinho.</p></body></html>\n",
            "nginx.conf": "pid /tmp/nginx.pid;\nevents {}\nhttp {\n  include /etc/nginx/mime.types;\n  access_log /dev/stdout;\n  server {\n    listen 8080;\n    root /usr/share/nginx/html;\n    location = /health { default_type application/json; return 200 '{\"status\":\"ok\"}'; }\n    location = /version { default_type application/json; return 200 '{\"version\":\"__VERSAO__\"}'; }\n    location / { try_files $uri $uri/ =404; expires 1h; }\n  }\n}\n",
            "Dockerfile": "FROM nginxinc/nginx-unprivileged:1.30-alpine\nARG APP_VERSION=dev\nCOPY nginx.conf /etc/nginx/nginx.conf\nCOPY public /usr/share/nginx/html\nUSER 0\n# o painel confere em /version se quem responde é mesmo o commit publicado\nRUN sed -i \"s/__VERSAO__/$APP_VERSION/\" /etc/nginx/nginx.conf\nUSER 101\nEXPOSE 8080\nHEALTHCHECK --interval=30s CMD wget -qO- http://127.0.0.1:8080/health || exit 1\n",
            ".dockerignore": ".git\n",
        },
    },
    "node-compose": TEMPLATE_COMPOSE,
}


def toml_for(t) -> str:
    L = ["[app]", f"port = {t['port'] or 3000}", f'health_path = "{t["health"]}"', ""]
    if t.get("test_command"):
        L += ["[test]", f'image = "{t["test_image"]}"', f'command = "{t["test_command"]}"', ""]
    L += ["[security]", "trivy = true", ""]
    return "\n".join(L)


def files_of(tid) -> dict[str, Any]:
    t = TEMPLATES[tid]
    f = dict(t["files"])
    f["opsteira.toml"] = toml_for(t)
    f["README.md"] = f"# {t['name']}\n\nProjeto inicial criado pela Opsteira.\n\n- Stack: {t['stack']}\n- Pipeline: veja `opsteira.toml` (testes, segurança, deploy)\n- Variáveis de ambiente: cadastre no painel (aba Variáveis)\n- Endpoints: `/health` (health check) e `/version` (commit publicado)\n" if t["kind"] in ("web", "compose") else \
        f"# {t['name']}\n\nProjeto inicial criado pela Opsteira.\n\n- Tipo: {t['kind']}\n- Comando: `{t.get('run_command','')}`\n" + (f"- Agendamento: `{t['schedule']}`\n" if t.get("schedule") else "")
    return f


def catalog() -> list[dict[str, Any]]:
    return [{"id": k, "name": t["name"], "stack": t["stack"], "kind": t["kind"], "desc": t["desc"], "port": t["port"], "needs_db": t["needs_db"], "schedule": t.get("schedule", ""),
             "files": sorted(files_of(k))} for k, t in TEMPLATES.items()]


def make_zip(tid):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for name, text in files_of(tid).items():
            z.writestr(f"{tid}/{name}", text)
    return buf.getvalue()


def write_repo(tid, dest: Path) -> None:
    """Cria um repositório Git local com os arquivos do template e um commit inicial."""
    gitops.create_repo(dest, files_of(tid), f"Projeto inicial ({TEMPLATES[tid]['name']})")


class TemplatesMixin(Area):
    def starters(self) -> list[dict[str, Any]]:
        return catalog()

    def starter_files(self, tid):
        if tid not in TEMPLATES:
            raise self.Error("template não encontrado", 404)
        return files_of(tid)

    def starter_zip(self, tid):
        if tid not in TEMPLATES:
            raise self.Error("template não encontrado", 404)
        return make_zip(tid)

    def starter_create(self, actor, tid, d) -> dict[str, Any]:
        """Cria a aplicação já configurada. Código vai para um repo GitHub (existente ou novo) ou, sem GitHub, para um repositório local gerenciado pelo painel."""
        self.require(actor, "dev")
        if tid not in TEMPLATES:
            raise self.Error("template não encontrado", 404)
        t = TEMPLATES[tid]
        name = str(d.get("name", "")).strip().lower()
        if not re.match(r"^[a-z0-9][a-z0-9-]{1,38}[a-z0-9]$", name):
            raise self.Error("nome: 3 a 40 caracteres, minúsculas, números e hífen", 400, {"field": "name"})
        if self.db.one("SELECT id FROM apps WHERE slug=?", (name,)):
            raise self.Error("já existe uma aplicação com esse nome", 409, {"field": "name"})
        repo_url, where = "", ""
        gh_repo = str(d.get("github_repo", "")).strip()
        gl_repo = str(d.get("gitlab_repo", "")).strip()
        if gh_repo and gl_repo:
            raise self.Error("informe o repositório de um provedor só: GitHub ou GitLab")
        if gl_repo:
            repo_url, where = self._template_push_gitlab(actor, tid, gl_repo, bool(d.get("create_repo")), name, d.get("gitlab_host"))
        elif gh_repo:
            repo_url, where = self._template_push_github(actor, tid, gh_repo, bool(d.get("create_repo")), name)
        else:
            managed = self.cfg.data_dir / "managed-repos" / name
            if managed.exists():
                raise self.Error("já existe um repositório gerenciado com esse nome", 409, {"field": "name"})
            write_repo(tid, managed)
            repo_url, where = str(managed), "repositório local gerenciado pelo painel (baixe o ZIP para continuar no seu Git)"
        body = {"name": name, "repo_url": repo_url, "container_port": t["port"] or 3000, "health_path": t["health"], "test_image": t.get("test_image", ""), "test_command": t.get("test_command", ""),
                "kind": t["kind"], "run_command": t.get("run_command", ""), "schedule": d.get("schedule") or t.get("schedule", "")}
        aid = self._create_app_managed(actor, body)
        db_id = None
        if t["needs_db"] and d.get("create_db", True):
            dbname = f"{name}-db"[:40].strip("-")
            self.p.data.create_database(actor, dbname, t["needs_db"])
            db_id = self.db.one("SELECT id FROM databases WHERE name=?", (dbname,))["id"]
            self.p.data.link_database(actor, aid, db_id)
        self.db.audit(actor["username"], "app.criada_do_template", name, tid)
        did = None
        if d.get("deploy", True):
            did = self.p.deploys.start_deploy(actor["username"], aid, "manual")
        return {"app_id": aid, "deployment": did, "database_id": db_id, "repo": where, "repo_url": gitops.redact_url(repo_url)}

    def _create_app_managed(self, actor, body):
        """Repositórios locais gerenciados ficam dentro de data/managed-repos: só eles passam pela validação de caminho local."""
        was = self.cfg.allow_local_repos
        self.cfg.allow_local_repos = True
        try:
            p = Path(body["repo_url"]).resolve()
            if body["repo_url"].startswith("/") and not p.is_relative_to((self.cfg.data_dir / "managed-repos").resolve()):
                self.cfg.allow_local_repos = was
            return self.create_app(actor, body)
        finally:
            self.cfg.allow_local_repos = was

    def _template_push_gitlab(self, actor, tid, gl_repo, create, app_name, host=None) -> tuple[str, str]:
        from . import gitlab
        parts = gl_repo.split("/")
        if len(parts) < 2 or not all(re.match(r"^[A-Za-z0-9._-]{1,100}$", p) and p not in (".", "..") for p in parts):
            raise self.Error("repositório GitLab no formato grupo/projeto (subgrupos: grupo/sub/projeto)")
        tok = self.db.setting("gitlab_token")
        if not tok:
            raise self.Error("configure o token do GitLab (Integrações, GitHub e GitLab) para o painel enviar o código", 409)
        host = str(host or gitlab.DEFAULT_HOST).strip().lower()
        if host not in {gitlab.DEFAULT_HOST, *self.p.git.gitlab_hosts()}:
            raise self.Error("host do GitLab não cadastrado (Integrações, GitHub e GitLab)")
        gl = gitlab.GitLab(tok, host, self.p.git.github_transport)
        owner, repo = "/".join(parts[:-1]), parts[-1]
        if create:
            st, data = gl.create_project(owner, repo, f"Criado pela Opsteira ({TEMPLATES[tid]['name']})")
            if st not in (200, 201):
                raise self.Error(f"não foi possível criar o projeto no GitLab: {data.get('message', st)}", 502)
        st, data, _ = gl.push_files(owner, repo, files_of(tid), "main", f"Opsteira: código inicial ({TEMPLATES[tid]['name']})")
        if st not in (200, 201):
            raise self.Error(f"falha ao enviar os arquivos: {data.get('message', st)} (o projeto existe e está vazio?)", 502)
        return f"https://{host}/{owner}/{repo}.git", f"GitLab {owner}/{repo}"

    def _template_push_github(self, actor, tid, gh_repo, create, app_name) -> tuple[str, str]:
        from .github import GitHub
        m = re.match(r"^([A-Za-z0-9-]{1,39})/([A-Za-z0-9._-]{1,100})$", gh_repo)
        if not m:
            raise self.Error("repositório GitHub no formato dono/nome")
        owner, repo = m.group(1), m.group(2)
        tok = ("" if create else self.p.git.github_app_token(owner, repo)) or self.db.setting("github_token")
        if not tok:
            raise self.Error("para criar o repositório, o painel precisa de um token (Integrações, GitHub e GitLab); com o GitHub conectado pelo botão, crie o repositório vazio lá e autorize-o" if create
                             else "conecte o GitHub ou cadastre um token (Integrações, GitHub e GitLab) para o painel enviar o código", 409)
        gh = GitHub(tok, self.p.git.github_transport)
        if create:
            st0, who, _ = gh.whoami()
            who = who if st0 == 200 and isinstance(who, dict) else {}
            payload = {"name": repo, "private": True, "auto_init": False, "description": f"Criado pela Opsteira ({TEMPLATES[tid]['name']})"}
            path = "/user/repos" if (not who or who.get("login", "").lower() == owner.lower()) else f"/orgs/{owner}/repos"
            st, data, _ = gh.request("POST", path, payload)
            if st not in (200, 201):
                raise self.Error(f"não foi possível criar o repositório: {data.get('message', st)}", 502)
        for name, text in files_of(tid).items():
            st, data, _ = gh.request("PUT", f"/repos/{owner}/{repo}/contents/{name}", {"message": f"Opsteira: {name}", "content": base64.b64encode(text.encode()).decode(), "branch": "main"})
            if st not in (200, 201):
                raise self.Error(f"falha ao enviar {name}: {data.get('message', st)} (o repositório existe e está vazio?)", 502)
        return f"https://github.com/{owner}/{repo}.git", f"GitHub {owner}/{repo}"
