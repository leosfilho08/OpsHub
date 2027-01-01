"""Central de versões/rollback, deploy de um commit específico, validação sem publicar e código da pipeline."""
import pytest

from helpers import deploy, new_app
from panel.service import PanelError


def titles(plan, level):
    return [c["title"] for c in plan["checks"] if c["level"] == level]


def test_overview_lists_versions_and_commits(panel, admin, repo):
    aid = new_app(panel, admin, repo)
    v1 = deploy(panel, aid)
    c2 = repo.commit("v2")
    v2 = deploy(panel, aid)
    c3 = repo.commit("v3 ainda não publicado")
    panel.start_deploy("t", aid, "check")                   # sincroniza o clone e valida o c3 sem publicar
    assert panel.wait_idle(30)
    o = panel.rollback_overview(aid)
    ids = [v["id"] for v in o["versions"]]
    assert ids == [v2["id"], v1["id"]] and o["versions"][0]["current"] and not o["versions"][1]["current"]
    assert o["versions"][1]["safe"] is True and o["versions"][1]["image_present"]
    panel.history_sync(admin, aid)
    st = {c["sha"]: c for c in panel.history_list(aid, admin)["items"]}
    assert st[c2]["state"] == "current" and st[v1["commit_sha"]]["state"] == "deployed"
    assert st[c3]["state"] == "validated" and st[c3]["last_check"] == "checked"


def test_plan_checks_and_blocks(panel, admin, repo, engine):
    aid = new_app(panel, admin, repo)
    v1 = deploy(panel, aid)
    repo.commit("v2")
    v2 = deploy(panel, aid)
    p = panel.rollback_plan(aid, v1["id"])
    assert p["safe"] and "Imagem Docker disponível" in titles(p, "ok")
    assert any("sem testes" in t for t in titles(p, "warn"))              # app sem test_command
    assert panel.rollback_plan(aid, v2["id"])["safe"] is False             # já é a atual
    # porta mudou desde aquela versão → bloqueia
    panel.update_app(admin, aid, {"container_port": 4000})
    p = panel.rollback_plan(aid, v1["id"])
    assert not p["safe"] and any("porta" in t for t in titles(p, "fail"))
    with pytest.raises(PanelError) as e:
        panel.start_rollback(admin, aid, v1["id"])
    assert e.value.status == 409 and "porta" in e.value.args[0]
    # imagem removida → bloqueia
    panel.update_app(admin, aid, {"container_port": 3000})
    engine.remove_image(v1["image"])
    assert not panel.rollback_plan(aid, v1["id"])["safe"]


def test_plan_warns_removed_env_and_migrations(panel, admin, repo):
    aid = new_app(panel, admin, repo, release_command="echo migrar")
    panel.set_env(admin, aid, [{"key": "API_KEY", "value": "x"}])
    v1 = deploy(panel, aid)
    repo.commit("v2")
    deploy(panel, aid)
    panel.set_env(admin, aid, [], delete=["API_KEY"])
    p = panel.rollback_plan(aid, v1["id"])
    assert p["safe"]
    assert any("API_KEY" in t for t in titles(p, "warn"))
    assert any("migração" in t for t in titles(p, "warn"))


def test_rollback_with_db_backup_first(panel, admin, repo):
    aid = new_app(panel, admin, repo)
    panel.create_database(admin, "loja", "postgres")
    panel.link_database(admin, aid, 1, "DATABASE_URL")
    v1 = deploy(panel, aid)
    repo.commit("v2")
    deploy(panel, aid)
    p = panel.rollback_plan(aid, v1["id"])
    assert any("sem backup" in t for t in titles(p, "warn"))
    did = panel.start_rollback(admin, aid, v1["id"], backup_first=True)
    assert panel.wait_idle(30)
    assert panel.deployment_view(did)["status"] == "success"
    assert [b for b in panel.db.q("SELECT * FROM backups WHERE kind='database'") if b["status"] == "ok"]


def test_deploy_specific_commit_runs_full_pipeline(panel, admin, repo):
    aid = new_app(panel, admin, repo, test_image="node:22", test_command="npm test")
    deploy(panel, aid)
    c2 = repo.commit("v2")
    repo.commit("v3")
    did = panel.start_commit(admin, aid, c2[:10])["deployment"]
    assert panel.wait_idle(30)
    d = panel.deployment_view(did)
    assert d["status"] == "success" and d["commit_sha"] == c2
    assert {s["name"]: s["status"] for s in d["stages"]}["test"] == "success"     # testes e segurança rodaram de verdade
    assert panel.get_app(aid)["current_deployment_id"] == did
    with pytest.raises(PanelError):
        panel.start_commit(admin, aid, "zzzz")
    with pytest.raises(PanelError):
        panel.start_commit(admin, aid, "0123456")                            # inexistente
    with pytest.raises(PanelError):
        panel.start_commit(admin | {"role": "viewer"}, aid, c2)


def test_check_only_never_touches_production(panel, admin, repo, engine):
    aid = new_app(panel, admin, repo, test_image="node:22", test_command="npm test")
    v1 = deploy(panel, aid)
    repo.commit("v2")
    runs = len(engine.history)
    did = panel.start_deploy("t", aid, "check")
    assert panel.wait_idle(30)
    d = panel.deployment_view(did)
    st = {s["name"]: s["status"] for s in d["stages"]}
    assert d["status"] == "checked" and st["test"] == "success" and st["security"] == "success" and "deploy" not in st
    assert panel.get_app(aid)["current_deployment_id"] == v1["id"]
    assert not [h for h in engine.history[runs:] if h[0] in ("start", "stop")]
    # check não vira "versão" para rollback
    assert all(v["id"] != did for v in panel.rollback_overview(aid)["versions"])


def test_check_failure_reports_failed_status(panel, admin, repo):
    aid = new_app(panel, admin, repo, test_image="node:22", test_command="exit 1")
    did = panel.start_deploy("t", aid, "check")
    assert panel.wait_idle(30)
    assert panel.deployment_view(did)["status"] == "check_failed"


PIPE = '''[app]
port = 3000

[test]
image = "node:22"
command = "npm test"

[[stage]]
name = "lint"
image = "node:22"
command = "npm run lint"
'''


def test_pipeline_code_validation(panel, admin):
    ok = panel.pipeline_code_check(PIPE)
    assert ok["ok"] and "lint" in ok["stages"] and ok["stages"].index("lint") > ok["stages"].index("test")
    bad = panel.pipeline_code_check("[secao]\nx=1\n[test]\nfoo = 1")
    assert not bad["ok"] and len(bad["errors"]) >= 2
    assert not panel.pipeline_code_check("isto não é toml ===")["ok"]
    assert not panel.pipeline_code_check("#" * 30000)["ok"]


def test_pipeline_code_applied_when_repo_has_no_file(panel, admin, repo, engine):
    aid = new_app(panel, admin, repo)
    panel.pipeline_code_set(admin, aid, PIPE)
    assert panel.pipeline_code_get(aid)["code"] == PIPE
    d = deploy(panel, aid)
    st = {s["name"]: s["status"] for s in d["stages"]}
    assert d["status"] == "success" and st["test"] == "success" and st["lint"] == "success"
    assert panel.get_app(aid)["test_command"] == "npm test"
    with pytest.raises(PanelError):
        panel.pipeline_code_set(admin, aid, "[nada]\n")
    with pytest.raises(PanelError):
        panel.pipeline_code_set(admin | {"role": "viewer"}, aid, PIPE)


def test_repo_file_wins_over_panel_code(panel, admin, repo):
    aid = new_app(panel, admin, repo)
    panel.pipeline_code_set(admin, aid, PIPE)
    repo.commit("config", **{"opsteira.toml": '[test]\nimage = "python:3"\ncommand = "pytest"\n'})
    d = deploy(panel, aid)
    assert d["status"] == "success"
    assert panel.get_app(aid)["test_command"] == "pytest"
    assert panel.pipeline_code_get(aid)["repo_overrides"] is True


def test_snapshot_recorded(panel, admin, repo):
    aid = new_app(panel, admin, repo)
    panel.set_env(admin, aid, [{"key": "FOO", "value": "1"}])
    d = deploy(panel, aid)
    import json
    snap = json.loads(panel.db.one("SELECT snapshot FROM deployments WHERE id=?", (d["id"],))["snapshot"])
    assert snap["container_port"] == 3000 and "FOO" in snap["env_keys"]
