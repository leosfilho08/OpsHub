"""O banco que o projeto pede: a leitura do código, o motivo na publicação que falhou e o botão que resolve."""
import json

import pytest

from panel import dbneeds, firststeps
from panel.errors import PanelError

LOG = "✖ Erro ao conectar ao MongoDB: connect ECONNREFUSED 127.0.0.1:27017"
CODE = "const uri = process.env.MONGO_URI || process.env.MONGODB_URI || 'mongodb://127.0.0.1:27017/gap';\n"


def tree(tmp_path, **files):
    for name, text in files.items():
        p = tmp_path / name.replace("__", "/")
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)
    return tmp_path


def found(root):
    return [(n["engine"], n["envs"]) for n in dbneeds.detect(root, root)]


def test_reads_code_in_a_subfolder(tmp_path):
    root = tree(tmp_path, **{"Dockerfile": "FROM node:22\nEXPOSE 4000\n", "backend__config__db.js": CODE, "backend__.env.example": "MONGO_URI=mongodb://127.0.0.1:27017/gap\nJWT_SECRET=x\n"})
    assert found(root) == [("mongo", ["MONGO_URI", "MONGODB_URI"])]
    env = firststeps.read_setup(root, root, firststeps.read_folder(root, root))["env"]
    assert [(e["key"], e["database"], e["main"]) for e in env] == [("MONGODB_URI", "mongo", True)]       # o nome que o painel já usa, porque o código o aceita


@pytest.mark.parametrize("files,expected", [
    ({"package.json": '{"dependencies": {"pg": "8"}}', "a.js": "new Pool({connectionString: process.env.DATABASE_URL})"}, [("postgres", ["DATABASE_URL"])]),
    ({"requirements.txt": "PyMySQL==1\n", "a.py": 'os.environ["DB_URL"]'}, [("mysql", ["DB_URL"])]), ({"docker-compose.yml": "services:\n  a:\n    environment:\n      - PG_DSN=postgresql://u:p@db/x\n"}, [("postgres", ["PG_DSN"])]),
    ({"package.json": '{"dependencies": {"pg": "8", "mysql2": "3"}}', "a.js": "process.env.DATABASE_URL"}, []),                    # dois bancos possíveis: não adivinha
    ({"requirements.txt": "psycopg2\n", "app.py": 'url = os.getenv("DATABASE_URL", "sqlite:///dados.db")'}, []),                    # funciona com um arquivo
    ({".env.example": "# MONGO_URI=mongodb://x\nSPRING_DATASOURCE_URL=jdbc:postgresql://x/y\n"}, []), ({"tests__a.js": CODE}, [])])
def test_what_counts_as_a_need(tmp_path, files, expected):
    assert found(tree(tmp_path, **files)) == expected


@pytest.fixture
def app(panel, admin, repo):
    repo.commit("banco", **{"db.js": CODE, "BREAK": "1"})
    return panel.create_app(admin, {"name": "almox", "repo_url": str(repo.path), "container_port": 3000, "health_path": "/health", "trivy": False})


def publish(panel, aid):
    did = panel.start_deploy("admin", aid)
    assert panel.wait_idle(30)
    return panel.deployment_view(did)


def test_failure_says_the_database_is_missing_and_the_button_solves_it(panel, admin, app, repo):
    d = publish(panel, app)
    g, need = d["diagnosis"], panel.need_for(admin, d)
    assert d["status"] == "failed" and g["matched"] == "no_database" and "precisa de um MongoDB" in g["cause"] and "MONGODB_URI" in g["cause"]
    assert need["state"] == "missing" and need["choices"] == [] and panel.app_summary(admin, app)["need"]["engine"] == "mongo"
    assert "⚠ Falta o banco de dados" in next(s["log"] for s in d["stages"] if s["name"] == "preflight")
    assert "precisa de um MongoDB" in panel.db.one("SELECT body FROM inbox WHERE event='deploy.failed'")["body"]
    repo.commit("conserta", BREAK=None)
    out = panel.need_solve(admin, app, "mongo")
    assert out["env"] == "MONGODB_URI" and out["deployment"] and panel.effective_env(app)["MONGODB_URI"].startswith("mongodb://")
    for t in panel.threads:
        t.join(30)
    assert panel.db_need(panel.get_app(app)) is None
    with pytest.raises(PanelError, match="já foi resolvido"):
        panel.need_solve(admin, app, "mongo")


def test_picks_an_existing_database(panel, admin, app):
    did = panel.create_database(admin, "dados", "mongo")
    d = publish(panel, app)
    assert [c["name"] for c in panel.need_for(admin, d)["choices"]] == ["dados"]
    with pytest.raises(PanelError, match="não serve"):
        panel.need_solve(admin, app, "mongo", panel.create_database(admin, "outro", "redis"))
    panel.need_solve(admin, app, "mongo", did)
    assert len(panel.db.q("SELECT * FROM databases WHERE engine='mongo'")) == 1


def test_wrong_variable_and_stopped_database(panel, admin, app):
    did = panel.create_database(admin, "dados", "mongo")
    panel.link_database(admin, app, did, "OUTRO_NOME")
    d = publish(panel, app)
    assert panel.need_for(admin, d)["state"] == "wrong_name" and "OUTRO_NOME" in d["diagnosis"]["cause"]
    panel.need_solve(admin, app, "mongo")
    assert [r["env_name"] for r in panel.db.q("SELECT env_name FROM app_databases")] == ["MONGODB_URI"]
    for t in panel.threads:
        t.join(30)
    panel.database_action(admin, did, "stop")
    assert "não está no ar" in publish(panel, app)["diagnosis"]["cause"]


def test_link_by_hand_uses_the_name_the_code_reads(panel, admin, app):
    panel.db.x("UPDATE apps SET db_needs=? WHERE id=?", (json.dumps([{"engine": "mongo", "envs": ["MONGO_URL"], "where": "a.js"}]), app))
    panel.link_database(admin, app, panel.create_database(admin, "dados", "mongo"))
    assert "MONGO_URL" in panel.effective_env(app) and panel.app_view(panel.get_app(app))["db_env"] == {"mongo": "MONGO_URL"}


def test_only_the_log_shows_it(panel, admin, app):
    panel.db.x("UPDATE apps SET db_needs='[]' WHERE id=?", (app,))
    a = panel.get_app(app)
    assert panel.db_need(a) is None and panel.db_need(a, LOG)["engine"] == "mongo"
    assert panel.db_need(a, "Error: connect ECONNREFUSED 10.0.0.9:9999") is None


def test_a_clear_cause_is_kept(panel, admin, app):
    r = {"matched": "oom", "cause": "memória"}
    assert panel.need_diagnosis({"app_id": app}, r, "candidate", LOG) is r
    vague = {"matched": None, "cause": ""}
    assert panel.need_diagnosis({"app_id": app}, vague, "candidate", "docker: Error response from daemon: network x not found") is vague


def test_a_working_app_is_left_alone(panel, admin, app, repo):
    repo.commit("funciona sem o banco", BREAK=None)
    assert publish(panel, app)["status"] == "success" and panel.app_summary(admin, app)["need"] is None
