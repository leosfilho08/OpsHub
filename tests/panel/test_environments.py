"""Ambientes de teste e produção: a versão nova passa pelo teste e a mesma imagem é promovida."""
import hashlib
import hmac
import json
import time

import pytest

from panel.errors import PanelError

from helpers import deploy, git, new_app


def prod(panel, admin, repo, **over):
    aid = new_app(panel, admin, repo, **over)
    deploy(panel, aid)
    return aid


def with_test(panel, admin, aid, **d):
    r = panel.test_env_create(admin, aid, d)
    assert panel.wait_idle(30)
    panel.sample_once()
    return r


def promote(panel, admin, aid, **kw):
    did = panel.start_promotion(admin, aid, **kw)
    assert panel.wait_idle(30)
    return panel.deployment_view(did)


def promote_and_approve(panel, admin, aid):
    did = panel.start_promotion(admin, aid)
    for _ in range(100):
        if panel.db.one("SELECT approval FROM deployments WHERE id=?", (did,))["approval"] == "pending":
            break
        time.sleep(0.1)
    panel.approve_deployment(admin, did, True)
    assert panel.wait_idle(30)
    return panel.deployment_view(did)


def image_of(panel, app_id):
    return panel.db.one("SELECT d.image FROM apps a JOIN deployments d ON d.id=a.current_deployment_id WHERE a.id=?", (app_id,))["image"]


def test_same_image_goes_from_test_to_production(panel, admin, repo, engine):
    aid = prod(panel, admin, repo)
    r = with_test(panel, admin, aid)
    old = image_of(panel, aid)
    sha = repo.commit("versão nova", novo="1")
    assert deploy(panel, r["id"])["status"] == "success"
    panel.sample_once()
    assert image_of(panel, aid) == old, "publicar no teste não mexe na produção"
    v = panel.environments_view(admin, aid)
    assert v["test"]["current"]["commit_sha"] == sha and v["production"]["current"]["commit_sha"] != sha
    assert v["plan"]["safe"] and [c["subject"] for c in v["plan"]["changes"]] == ["versão nova"]
    built = engine.shared["build_seq"]
    d = promote(panel, admin, aid)
    assert d["status"] == "success" and d["trigger"] == "promote" and d["commit_sha"] == sha
    assert [s["name"] for s in d["stages"]] == ["promote", "candidate", "deploy", "smoke"]
    assert engine.shared["build_seq"] == built, "promover não constrói de novo"
    assert engine.image_id(image_of(panel, aid)) == engine.image_id(image_of(panel, r["id"]))
    assert panel.verify_artifact(aid, image_of(panel, aid))[0] == "ok", "o atestado acompanha a imagem"
    plan = panel.promote_plan(aid)
    assert plan["version"]["id"] == plan["deployment"] and plan["production"]["commit_sha"]                # a confirmação mostra as duas versões
    assert plan["done"] and not plan["safe"]
    with pytest.raises(PanelError, match="já está nesta versão"):
        panel.start_promotion(admin, aid)


def test_production_only_takes_promoted_versions(panel, admin, repo):
    aid = prod(panel, admin, repo)
    with_test(panel, admin, aid)
    with pytest.raises(PanelError, match="primeiro no ambiente de teste"):
        panel.start_deploy("x", aid)
    assert panel.start_deploy("x", aid, "check")          # validar sem publicar continua liberado
    assert panel.wait_idle(30)
    did = panel.start_deploy("admin", aid, direct=True)
    assert panel.wait_idle(30) and panel.deployment_view(did)["status"] == "success"
    dev = {"username": "dev", "role": "dev", "id": 9}
    with pytest.raises(PanelError):
        panel.test_env_update(dev, aid, {"gate": False})
    panel.test_env_update(admin, aid, {"gate": False})
    assert panel.start_deploy("x", aid) and panel.wait_idle(30)


def push(panel, aid, branch="main"):
    a = panel.get_app(aid)
    body = json.dumps({"ref": f"refs/heads/{branch}"}).encode()
    sig = "sha256=" + hmac.new(a["webhook_secret"].encode(), body, hashlib.sha256).hexdigest()
    r = panel.webhook(aid, {"X-GitHub-Event": "push", "X-Hub-Signature-256": sig}, body)
    assert panel.wait_idle(30)
    return r


def test_pushes_go_to_the_test_environment(panel, admin, repo):
    aid = prod(panel, admin, repo)
    tid = with_test(panel, admin, aid)["id"]
    r = push(panel, aid)
    assert panel.db.one("SELECT app_id FROM deployments WHERE id=?", (r["deployment"],))["app_id"] == tid
    # a consulta ao repositório também publica só no teste
    sha = repo.commit("outra", y="2")
    panel.poll_once()
    assert panel.wait_idle(30)
    assert panel.db.one("SELECT commit_sha FROM deployments ORDER BY id DESC LIMIT 1")["commit_sha"] == sha
    assert panel.db.one("SELECT app_id FROM deployments ORDER BY id DESC LIMIT 1")["app_id"] == tid
    assert panel.get_app(aid)["last_seen_sha"] != sha
    # desligar a publicação automática na produção vale para o teste
    panel.update_app(admin, aid, {"auto_deploy": False})
    repo.commit("mais uma", y="3")
    n = panel.db.one("SELECT COUNT(*) n FROM deployments")["n"]
    panel.poll_once()
    assert "desligada" in push(panel, aid)["msg"]
    assert panel.db.one("SELECT COUNT(*) n FROM deployments")["n"] == n


def test_each_branch_to_its_environment(panel, admin, repo):
    git(repo.path, "branch", "develop")
    aid = prod(panel, admin, repo)
    tid = with_test(panel, admin, aid, branch="develop")["id"]
    owner = lambda r: panel.db.one("SELECT app_id FROM deployments WHERE id=?", (r["deployment"],))["app_id"]  # noqa: E731
    assert owner(push(panel, aid, "develop")) == tid
    assert "ignorado" in push(panel, aid, "main")["msg"]
    panel.test_env_update(admin, aid, {"gate": False})
    assert owner(push(panel, aid, "main")) == aid
    assert owner(push(panel, aid, "develop")) == tid


def test_copy_never_points_to_production_data(panel, admin, repo):
    aid = prod(panel, admin, repo)
    panel.create_database(admin, "principal", "postgres")
    did = panel.db.one("SELECT id FROM databases WHERE name='principal'")["id"]
    panel.link_database(admin, aid, did)
    host = panel.db.one("SELECT container FROM databases WHERE id=?", (did,))["container"]
    panel.set_env(admin, aid, [{"key": "OUTRO_BANCO", "value": "postgres://u:p@x/y", "secret": True}, {"key": "DB_HOST", "value": host}, {"key": "API_KEY", "value": "abc", "secret": True}])
    panel.set_volumes(admin, aid, [{"name": "dados", "path": "/data"}])
    assert panel.environments_view(admin, aid)["suggested"]["db"] == "postgres"
    r = with_test(panel, admin, aid, db="postgres")
    env, real = panel.effective_env(r["id"]), panel.effective_env(aid)
    assert r["skipped"] == ["DB_HOST", "OUTRO_BANCO"] and env["API_KEY"] == "abc"
    assert env["DATABASE_URL"] != real["DATABASE_URL"] and host not in env["DATABASE_URL"]
    assert panel.volumes(r["id"])[0]["volume"] != panel.volumes(aid)[0]["volume"]
    v = panel.environments_view(admin, aid)
    assert v["vars"] == {"only_production": ["DB_HOST", "OUTRO_BANCO"], "only_test": []}
    panel.set_env(admin, r["id"], [{"key": "NOVA", "value": "1"}])
    assert any("NOVA" in c["title"] and c["level"] == "warn" for c in panel.promote_plan(aid)["checks"])
    # remover leva o banco de teste e deixa o da produção
    panel.test_env_remove(admin, aid)
    assert [d["name"] for d in panel.db.q("SELECT name FROM databases")] == ["principal"]
    assert not panel.test_env(aid) and panel.start_deploy("x", aid) and panel.wait_idle(30)


def test_test_environment_always_follows_production_pipeline(panel, admin, repo):
    aid = new_app(panel, admin, repo, require_approval=True, backup_before_deploy=True)
    tid = panel.test_env_create(admin, aid, {"memory": "256m", "deploy": False})["id"]
    panel.update_app(admin, aid, {"test_image": "node:22-alpine", "test_command": "npm test", "custom_stages": [{"name": "lint", "image": "node:22-alpine", "command": "npm run lint"}]})
    d = deploy(panel, tid)
    names = [s["name"] for s in d["stages"]]
    assert d["status"] == "success" and "lint" in names and "approval" not in names and "backup" not in names
    assert next(s for s in d["stages"] if s["name"] == "test")["status"] == "success"
    assert panel.get_app(tid)["memory"] == "256m"
    with pytest.raises(PanelError, match="mude lá"):
        panel.update_app(admin, tid, {"test_command": "outra coisa"})
    with pytest.raises(PanelError, match="mude lá"):
        panel.pipeline_code_set(admin, tid, "")
    panel.update_app(admin, tid, {"domain": "teste.exemplo.com.br"})
    assert panel.get_app(tid)["domain"] == "teste.exemplo.com.br"


def test_promotion_keeps_production_gates_and_repository_config(panel, admin, repo):
    aid = new_app(panel, admin, repo)
    repo.commit("config", **{"opsteira.toml": '[app]\nhealth_path = "/health"\n[release]\ncommand = "npm run migrate"\n[deploy]\napproval = true\nbackup = true\n[resources]\nmemory = "1g"\n'})
    r = with_test(panel, admin, aid, memory="256m")
    t = panel.get_app(r["id"])
    assert panel.db.one("SELECT status FROM deployments WHERE id=?", (r["deployment"],))["status"] == "success" and t["memory"] == "256m"
    d = promote_and_approve(panel, admin, aid)
    assert [s["name"] for s in d["stages"]] == ["promote", "approval", "backup", "release", "candidate", "deploy", "smoke"] and d["status"] == "success"
    a = panel.get_app(aid)
    assert a["memory"] == "1g" and a["release_command"] == "npm run migrate"
    # a primeira versão da produção veio do teste, e dá para voltar a ela depois
    repo.commit("dois", z="1")
    deploy(panel, r["id"])
    panel.sample_once()
    assert promote_and_approve(panel, admin, aid)["status"] == "success"
    versions = panel.rollback_overview(aid)["versions"]
    assert [v["safe"] for v in versions] == [None, True] and versions[0]["security"] in ("success", "warning")
    panel.start_rollback(admin, aid)
    assert panel.wait_idle(30)
    assert panel.environments_view(admin, aid)["plan"]["done"] is False, "voltou de versão: a do teste pode ser promovida outra vez"


def test_plan_blocks_what_would_break_production(panel, admin, repo, engine):
    aid = prod(panel, admin, repo)
    tid = panel.test_env_create(admin, aid, {"deploy": False})["id"]
    plan = panel.promote_plan(aid)
    assert not plan["safe"] and "Nada foi publicado" in plan["checks"][0]["title"]
    deploy(panel, tid)
    panel.db.x("INSERT INTO samples(ts,app_id,cpu,mem_mb,healthy,latency_ms,up,total) VALUES(9999999999,?,0,0,0,0,0,1)", (tid,))
    assert any(c["level"] == "fail" and "não está respondendo" in c["title"] for c in panel.promote_plan(aid)["checks"])
    panel.db.x("DELETE FROM samples")
    panel.sample_once()
    engine.remove_image(image_of(panel, tid))
    assert any(c["level"] == "fail" and "imagem testada" in c["title"] for c in panel.promote_plan(aid)["checks"])


def test_failed_promotion_leaves_production_untouched(panel, admin, repo, engine):
    aid = prod(panel, admin, repo)
    tid = with_test(panel, admin, aid)["id"]
    repo.commit("nova", w="1")
    deploy(panel, tid)
    panel.sample_once()
    before = image_of(panel, aid)
    engine.images[image_of(panel, tid)]["broken"] = True
    d = promote(panel, admin, aid)
    assert d["status"] == "failed" and "a produção não foi alterada" in d["note"] and image_of(panel, aid) == before


def test_who_can_have_one_and_cleanup(panel, admin, repo, engine):
    cron = new_app(panel, admin, repo, name="tarefa", kind="cron", schedule="0 3 * * *", run_command="node x.js")
    with pytest.raises(PanelError, match="duas vezes"):
        panel.test_env_create(admin, cron, {})
    aid = prod(panel, admin, repo)
    tid = with_test(panel, admin, aid, db="postgres")["id"]
    with pytest.raises(PanelError, match="já tem"):
        panel.test_env_create(admin, aid, {})
    with pytest.raises(PanelError, match="não pode ter"):
        panel.test_env_create(admin, tid, {})
    assert panel.environments_view(admin, tid)["app_id"] == aid, "a cópia mostra os ambientes da aplicação dela"
    assert panel.app_view(panel.get_app(aid), admin)["test_env"] == {"id": tid, "gate": True, "waiting": True}
    assert panel.previews_list(aid) == []
    with pytest.raises(PanelError):
        panel.previews_remove(admin, tid)
    panel.delete_app(admin, aid)
    assert panel.db.q("SELECT name FROM apps") == [{"name": "tarefa"}] and panel.db.q("SELECT id FROM databases") == []


def test_failed_creation_leaves_nothing_behind(panel, admin, repo, monkeypatch):
    aid = prod(panel, admin, repo)
    monkeypatch.setattr(panel, "create_database", lambda *a, **k: (_ for _ in ()).throw(PanelError("sem espaço")))
    with pytest.raises(PanelError, match="sem espaço"):
        panel.test_env_create(admin, aid, {"db": "postgres"})
    assert len(panel.db.q("SELECT id FROM apps")) == 1 and panel.start_deploy("x", aid) and panel.wait_idle(30)
