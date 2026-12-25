"""Duplicar uma aplicação e etiquetas: a cópia leva a configuração e os testes, nunca os dados nem o que identifica a original."""
import pytest

from panel.duplicate import COPIED
from panel.errors import PanelError

from helpers import deploy, new_app


@pytest.fixture
def app(panel, admin, repo):
    aid = new_app(panel, admin, repo, name="loja", memory="256m", tags=["Colégio", "  loja  "], domain="loja.exemplo.com.br", deploy_window="seg-sex 08:00-18:00", git_token="ghp_segredo")
    db = panel.create_database(admin, "loja-db", "postgres")
    panel.link_database(admin, aid, db)
    panel.set_env(admin, aid, [{"key": "JWT", "value": "s3gredo", "secret": True}, {"key": "LEITURA", "value": "postgres://u:p@tb-db-loja-db:5432/x", "secret": True}])
    panel.set_volumes(admin, aid, [{"name": "fotos", "path": "/app/fotos"}])
    panel.test_save(admin, aid, {"name": "Início", "source": "ready", "kind": "page", "config": {"pages": [{"path": "/"}]}, "moment": "after"})
    panel.test_save(admin, aid, {"name": "Unidade", "source": "git", "repo_url": "https://github.com/acme/testes.git", "token": "ghp_teste", "image": "node:22", "command": "npm test"})
    return aid


def test_copy_has_the_same_settings_and_its_own_life(panel, admin, app):
    r = panel.duplicate_app(admin, app, {"name": "loja-2"})
    a, c = panel.get_app(app), panel.get_app(r["id"])
    assert {k: c[k] for k in COPIED} == {k: a[k] for k in COPIED} and c["repo_url"] == a["repo_url"] and c["git_token"] == "ghp_segredo"
    assert c["domain"] in ("", None) and c["webhook_secret"] != a["webhook_secret"] and c["host_port"] != a["host_port"] and not c["current_deployment_id"]
    assert r["skipped"] == ["LEITURA"] and any("domínio" in n for n in r["notes"]) and r["deployment"] is None
    assert panel.db.q("SELECT key,value,secret FROM envs WHERE app_id=?", (r["id"],)) == [{"key": "JWT", "value": "s3gredo", "secret": 1}]
    assert panel.volumes(r["id"])[0]["path"] == "/app/fotos" and not panel._linked_databases(r["id"])
    tests = panel.db.q("SELECT name,moment,token FROM app_tests WHERE app_id=? ORDER BY id", (r["id"],))
    assert [(t["name"], t["moment"], t["token"]) for t in tests] == [("Início", "after", ""), ("Unidade", "before", "ghp_teste")]
    raw = panel.db.conn.execute("SELECT group_concat(value) FROM envs").fetchone()[0] + panel.db.conn.execute("SELECT group_concat(token) FROM app_tests").fetchone()[0]
    assert "s3gredo" not in raw and "ghp_teste" not in raw                                                      # continua cifrado no banco
    panel.update_app(admin, r["id"], {"memory": "1g"})
    assert panel.get_app(app)["memory"] == "256m"


def test_copy_with_new_databases_publishes(panel, admin, app):
    r = panel.duplicate_app(admin, app, {"name": "loja-2", "databases": True, "deploy": True, "tests": False})
    assert panel.wait_idle(30) and panel.deployment_view(r["deployment"])["status"] == "success"
    assert [(d["name"], d["env_name"]) for d in panel._linked_databases(r["id"])] == [("loja-2-db", "DATABASE_URL")] and not panel.db.q("SELECT 1 FROM app_tests WHERE app_id=?", (r["id"],))


def test_token_never_goes_to_another_git_server(panel, admin, repo):
    aid = new_app(panel, admin, repo, name="site", repo_url="https://github.com/acme/site.git", git_token="ghp_segredo")
    same = panel.duplicate_app(admin, aid, {"name": "site-2", "repo_url": "https://github.com/acme/outro.git"})
    other = panel.duplicate_app(admin, aid, {"name": "site-3", "repo_url": "https://gitlab.com/acme/site.git", "branch": "v2"})
    assert panel.get_app(same["id"])["git_token"] == "ghp_segredo" and not panel.get_app(other["id"])["git_token"]
    assert panel.get_app(other["id"])["branch"] == "v2" and any("token" in n for n in other["notes"])


def test_refusals_leave_nothing_behind(panel, admin, repo, app, monkeypatch):
    before = panel.db.one("SELECT COUNT(*) n FROM apps")["n"]
    for name, words in (("loja", "já existe"), ("X", "nome")):
        with pytest.raises(PanelError, match=words):
            panel.duplicate_app(admin, app, {"name": name})
    monkeypatch.setattr(panel, "_duplicate_tests", lambda *a: 1 / 0)
    with pytest.raises(ZeroDivisionError):
        panel.duplicate_app(admin, app, {"name": "loja-2"})
    assert panel.db.one("SELECT COUNT(*) n FROM apps")["n"] == before and not panel.db.q("SELECT 1 FROM envs WHERE app_id NOT IN (SELECT id FROM apps)")
    deploy(panel, app)
    tid = panel.test_env_create(admin, app, {"deploy": False})["id"]
    with pytest.raises(PanelError, match="original"):
        panel.duplicate_app(admin, tid, {"name": "loja-3"})
    with pytest.raises(PanelError):
        panel.duplicate_app({"username": "leitor", "role": "viewer"}, app, {"name": "loja-4"})


def test_plan_suggests_a_free_name(panel, admin, app):
    p = panel.duplicate_plan(app)
    assert (p["name"], p["tests"], p["envs"], p["databases"], p["volumes"], p["domain"]) == ("loja-copia", 2, 2, ["loja-db"], 1, "loja.exemplo.com.br")
    panel.duplicate_app(admin, app, {"name": "loja-copia"})
    assert panel.duplicate_plan(app)["name"] == "loja-copia2"


def test_tags_are_shared_and_keep_the_first_spelling(panel, admin, repo, app):
    assert panel.app_view(panel.get_app(app), admin)["tags"] == ["Colégio", "loja"]
    other = new_app(panel, admin, repo, name="site", tags=["colégio", "Colégio", "2027"])
    assert panel.app_view(panel.get_app(other), admin)["tags"] == ["2027", "Colégio"] and panel.known_tags() == ["2027", "Colégio", "loja"]
    tid = panel.test_env_create(admin, app, {"deploy": False})["id"]
    assert panel.app_view(panel.get_app(tid), admin)["tags"] == ["Colégio", "loja"]                                   # o teste acompanha a produção
    panel.update_app(admin, app, {"tags": []})
    assert panel.known_tags() == ["2027", "Colégio"]
    for bad in (["a,b"], ["x" * 31], "loja", [str(i) for i in range(9)], ["<b>"]):
        with pytest.raises(PanelError):
            panel.update_app(admin, app, {"tags": bad})


def test_tags_travel_in_the_export(panel, admin, app):
    data = panel.export_app(admin, app)
    r = panel.import_app(admin, data, name="loja-importada")
    assert panel.app_view(panel.get_app(r["id"]), admin)["tags"] == ["Colégio", "loja"]
