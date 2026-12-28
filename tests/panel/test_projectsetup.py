"""Publicar um projeto inteiro: o que a leitura do repositório liga sozinha e o cadastro das partes de uma vez."""
import json

import pytest

from helpers import new_app
from panel import migratedetect, stackdetect
from panel.service import PanelError
from test_firststeps import inspect, make

API = {"back/package.json": '{"scripts":{"start":"node server.js","test":"node --test"},"dependencies":{"prisma":"6"}}', "back/server.js": "app.get('/health');app.listen(4000)",
       "back/prisma/schema.prisma": 'generator client {\n provider = "prisma-client-js"\n}\ndatasource db {\n provider = "postgresql"\n url = env("DATABASE_URL")\n}', "back/prisma/migrations/1/migration.sql": "select 1",
       "back/.env.example": "CORS_ORIGIN=http://localhost:5173\nJWT_SECRET=x\n"}
WEB = {"front/package.json": '{"scripts":{"build":"vite build"},"devDependencies":{"vite":"6"}}', "front/.env.example": "VITE_API_URL=http://localhost:4000\n"}


def folder(tmp_path, files):
    for name, text in files.items():
        f = tmp_path / name
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(text)
    return tmp_path


@pytest.mark.parametrize("files,command", [
    ({"manage.py": "x"}, "python manage.py migrate --noinput"),
    ({"alembic.ini": "", "requirements.txt": ""}, "alembic upgrade head"),
    ({"artisan": "", "database/migrations/a.php": ""}, "php artisan migrate --force"),
    ({"Gemfile": "", "db/migrate/1.rb": ""}, "bundle exec rails db:migrate"),
    ({"package.json": '{"scripts":{"db:migrate":"knex migrate:latest"},"dependencies":{"knex":"3"}}'}, "npm run db:migrate"),
    ({"package.json": '{"scripts":{"migrate:dev":"prisma migrate dev","migrate":"prisma migrate reset"}}'}, None),
    ({"package.json": "{}"}, None),
    ({"package.json": "[]"}, None),
    ({"prisma/schema.prisma": 'datasource db {\n provider = "sqlite"\n url = "file:./a.db"\n}', "prisma/migrations/a/m.sql": "", "package.json": "{}"}, None),
])
def test_migration_command_by_the_file_of_each_tool(tmp_path, files, command):
    found = migratedetect.detect(folder(tmp_path, files))
    assert (found and found["command"]) == command


@pytest.mark.parametrize("files,tool", [
    ({"pom.xml": "<artifactId>flyway-core</artifactId>"}, "Flyway"),
    ({"Program.cs": "db.Database.Migrate();"}, "Entity Framework"),
    ({"manage.py": "x", "Dockerfile": "FROM x\nCMD python manage.py migrate --noinput && gunicorn a"}, "Django"),
])
def test_program_that_migrates_by_itself_gets_no_command(tmp_path, files, tool):
    found = migratedetect.detect(folder(tmp_path, files))
    assert found["tool"] == tool and found["at_start"] and not found["command"]


def test_reading_turns_on_tests_migration_and_the_database_the_schema_asks_for(panel, admin, tmp_path):
    r = inspect(panel, admin, make(tmp_path, {k.removeprefix("back/"): v for k, v in API.items()}))
    assert [t["command"].split(" && ")[0] for t in r["tests"]] == ["npm install"] and r["tests"][0]["dir"] == "."
    assert r["migration"]["command"] == "npx prisma migrate deploy" and not r["migration"]["own_image"]
    assert {k: r["env"][0][k] for k in ("key", "value", "secret", "database", "main")} == {"key": "DATABASE_URL", "value": "", "secret": True, "database": "postgres", "main": True}
    assert r["parts"] == []


def test_front_and_back_come_with_the_address_of_each_other(panel, admin, tmp_path):
    r = inspect(panel, admin, make(tmp_path, {**API, **WEB}))
    parts = {p["path"]: p for p in r["parts"]}
    assert not r["found"] and set(parts) == {"front", "back"} and [f["path"] for f in r["folders"]] == ["back", "front"]
    assert next(e for e in parts["front"]["env"])["uses"] == "back"
    assert {e["key"]: e["uses"] for e in parts["back"]["env"]} == {"DATABASE_URL": "", "CORS_ORIGIN": "front", "JWT_SECRET": ""}
    assert parts["back"]["tests"][0]["dir"] == "back"


def body(repo, **over):
    return {"repo_url": str(repo.path), "branch": "main", "tag": "Loja", "parts": [
        {"name": "loja-front", "context_dir": "front", "container_port": 8080, "health_path": "/health", "env": [{"key": "VITE_API_URL", "uses": "loja-back"}]},
        {"name": "loja-back", "context_dir": "back", "container_port": 4000, "health_path": "/health", "release_command": "npx prisma migrate deploy", "backup": True,
         "tests": [{"name": "Testes do Node.js", "image": "node:22-alpine", "command": "npm test", "dir": "back"}],
         "env": [{"key": "DATABASE_URL", "database": "postgres"}, {"key": "FRONT_URL", "uses": "loja-front"}, {"key": "JWT_SECRET", "value": "abc", "secret": True}, {"key": "VAZIA", "value": ""}]}], **over}


def test_whole_project_is_created_and_published_in_one_call(panel, admin, tmp_path):
    repo = make(tmp_path, {**API, **WEB})
    r = panel.project_create(admin, body(repo))
    assert panel.wait_idle(40) and r["databases"] == ["loja-db"] and [a["name"] for a in r["apps"]] == ["loja-front", "loja-back"]
    front, back = (panel.get_app(a["id"]) for a in r["apps"])
    for t in panel.threads:
        t.join(20)
    assert panel.wait_idle(40)
    assert front["tags"] == back["tags"] == '["Loja"]' and back["release_command"] == "npx prisma migrate deploy" and back["backup_before_deploy"]
    env = panel.effective_env(back["id"])
    assert env["DATABASE_URL"].startswith("postgres") and env["FRONT_URL"] == f"http://127.0.0.1:{front['host_port']}" and "VAZIA" not in env
    assert panel.effective_env(front["id"])["VITE_API_URL"] == f"http://127.0.0.1:{back['host_port']}" and len(r["notes"]) == 2
    test = panel.db.one("SELECT * FROM app_tests WHERE app_id=?", (back["id"],))
    assert (test["blocking"], test["moment"], test["dir"]) == (0, "before", "back")
    assert all(panel.db.one("SELECT 1 FROM deployments WHERE app_id=? AND status='success'", (a["id"],)) for a in (front, back))


def test_two_parts_share_the_database_and_inner_address_uses_the_docker_name(panel, admin, tmp_path):
    repo = make(tmp_path, {**API, **WEB})
    d = body(repo, deploy=False)
    d["parts"][0]["env"] = [{"key": "API_URL", "uses": "loja-back"}, {"key": "DATABASE_URL", "database": "postgres"}, {"key": "REDIS_URL", "database": "redis"}]
    r = panel.project_create(admin, d)
    assert sorted(r["databases"]) == ["loja-db", "loja-redis"] and r["deployment"] is None and not panel.db.one("SELECT 1 FROM deployments")
    env = panel.effective_env(r["apps"][0]["id"])
    assert env["API_URL"] == "http://tb-loja-back:4000" and env["DATABASE_URL"] == panel.effective_env(r["apps"][1]["id"])["DATABASE_URL"]


def test_failure_in_the_middle_leaves_nothing_behind(panel, admin, tmp_path):
    repo = make(tmp_path, {**API, **WEB})
    d = body(repo)
    d["parts"][1]["tests"][0]["image"] = "imagem ruim"
    with pytest.raises(PanelError):
        panel.project_create(admin, d)
    assert not panel.db.one("SELECT 1 FROM apps") and not panel.db.one("SELECT 1 FROM databases") and not panel.db.one("SELECT 1 FROM envs")


def test_project_refuses_what_makes_no_sense(panel, admin, repo):
    new_app(panel, admin, repo, name="existe")
    ok = {"name": "nova", "container_port": 80}
    for parts, why in (([], "partes"), ([{"name": "x"}], "caracteres"), ([ok, ok], "diferente"), ([{**ok, "name": "existe"}], "já existe"), ([{**ok, "env": [{"key": "A", "uses": "outra"}]}], "outras partes"), ([{**ok, "env": ["x"]}], "lista")):
        with pytest.raises(PanelError, match=why):
            panel.project_create(admin, {"repo_url": str(repo.path), "parts": parts})
    assert panel.db.one("SELECT COUNT(*) n FROM apps")["n"] == 1
    with pytest.raises(PanelError):
        panel.project_create({"username": "v", "role": "viewer", "client_id": None}, {"repo_url": str(repo.path), "parts": [ok]})
    with pytest.raises(PanelError, match="plataforma"):
        panel.project_create({"username": "o", "role": "dev", "client_id": 1}, {"repo_url": str(repo.path), "parts": [ok]})


def test_public_variables_reach_the_frontend_build_and_no_other_does(panel, admin, engine, tmp_path, monkeypatch):
    seen = {}
    real = engine.build
    monkeypatch.setattr(engine, "build", lambda image, ctx, df, args, **k: (seen.update(args=args, text=df.read_text()), real(image, ctx, df, args, **k))[1])
    repo = make(tmp_path, {k.removeprefix("front/"): v for k, v in WEB.items()})
    aid = panel.create_app(admin, {"name": "site", "repo_url": str(repo.path), "container_port": 8080, "health_path": "/"})
    panel.set_env(admin, aid, [{"key": "VITE_API_URL", "value": "https://api"}, {"key": "SEGREDO", "value": "s"}])
    panel.start_deploy("t", aid)
    assert panel.wait_idle(30)
    assert seen["args"]["VITE_API_URL"] == "https://api" and "SEGREDO" not in seen["args"] and "SEGREDO" not in seen["text"]
    text = seen["text"]
    assert text.index("npm install") < text.index("ARG VITE_API_URL") < text.index("npm run build")
    assert not stackdetect.PUBLIC_ENV.match("DATABASE_URL")


def test_own_dockerfile_without_the_arg_is_warned(panel, admin, repo):
    aid = new_app(panel, admin, repo)
    panel.set_env(admin, aid, [{"key": "NEXT_PUBLIC_API", "value": "x"}])
    did = panel.start_deploy("t", aid)
    assert panel.wait_idle(30)
    log = panel.db.one("SELECT log FROM stages WHERE deployment_id=? AND name='build'", (did,))["log"]
    assert "NEXT_PUBLIC_API" in log and "ARG" in log
    assert json.loads(panel.get_app(aid)["tags"] or "[]") == []


def test_file_database_is_kept_and_the_candidate_sees_it(panel, admin, engine, tmp_path, monkeypatch):
    """O Release cria as tabelas na pasta guardada; sem ela, a versão em teste subiria sem tabela nenhuma."""
    seen, real = [], type(engine).start
    monkeypatch.setattr(type(engine), "start", lambda self, name, *a, **k: seen.append((name, k.get("volumes"))) or real(self, name, *a, **k))
    settings = "DATABASES = {'default': {'ENGINE': 'django.db.backends.sqlite3', 'NAME': BASE_DIR / 'db.sqlite3'}}\n"
    repo = make(tmp_path, {"manage.py": "os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'loja.settings')\n", "loja/settings.py": settings, "requirements.txt": "django\n"})
    got = panel.repo_inspect(admin, {"repo_url": str(repo.path)})
    assert got["stack"]["name"] == "Django" and "db.sqlite3" in str(got)
    r = panel.project_create(admin, {"repo_url": str(repo.path), "branch": "main", "deploy": True, "parts": [{"name": "loja", "context": ".", "kind": "web", "container_port": 3000, "health_path": "/", "keep": True}]})
    assert panel.wait_idle(40)
    slug = r["apps"][0]["name"]
    mounts = {name: volumes for name, volumes in seen if slug in name}
    assert mounts and all(v == [(f"tb-vol-{slug}-dados", "/data")] for v in mounts.values()), mounts
    assert any("cand" in n for n in mounts)


TWIN = '{"scripts":{"start":"node index.js","test":"node --test"}}'


def test_folders_with_the_same_kind_of_test_publish_together(panel, admin, tmp_path):
    """Dois package.json lado a lado: os dois testes se chamavam «Testes do Node.js», e o segundo derrubava o cadastro inteiro."""
    repo = make(tmp_path, {"package.json": '{"scripts":{"start":"node index.js"}}', "index.js": "require('http').createServer().listen(3000)", "client/package.json": TWIN, "server/package.json": TWIN})
    read = inspect(panel, admin, repo)
    assert [(t["name"], t["dir"]) for t in read["tests"]] == [("Testes do Node.js (client)", "client"), ("Testes do Node.js (server)", "server")]
    part = {"name": "loja", "container_port": 3000, "health_path": "/", "tests": read["tests"]}
    r = panel.project_create(admin, {"repo_url": str(repo.path), "branch": "main", "parts": [part], "deploy": False})
    saved = panel.tests_overview(r["apps"][0]["id"])["tests"]
    assert [(t["name"], t["dir"]) for t in saved] == [("Testes do Node.js (client)", "client"), ("Testes do Node.js (server)", "server")]


def test_repeated_test_names_from_an_old_screen_are_told_apart(panel, admin, tmp_path):
    repo = make(tmp_path, {"package.json": TWIN, "index.js": ""})
    test = {"name": "Testes", "image": "node:22-alpine", "command": "npm test"}
    tests = [{**test, "dir": "a"}, {**test, "name": "testes", "dir": "b"}, {**test, "dir": "b"}, {**test, "name": "Testes (a)"}, {**test, "name": "N" * 60, "dir": "x"}, {**test, "name": "N" * 60, "dir": "y/" * 20 + "z"}]
    r = panel.project_create(admin, {"repo_url": str(repo.path), "branch": "main", "parts": [{"name": "loja", "container_port": 3000, "tests": tests}], "deploy": False})
    names = [t["name"] for t in panel.tests_overview(r["apps"][0]["id"])["tests"]]
    assert names[:4] == ["Testes (a) 2", "testes (b)", "Testes (b) 2", "Testes (a)"] and len(names) == 6 and max(map(len, names)) <= 60
