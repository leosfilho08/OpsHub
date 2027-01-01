"""“Corrigir e publicar de novo”: a sugestão só aparece quando é certa, e aplicar passa pelas regras de sempre."""
import pytest

from helpers import deploy, new_app
from panel import autofix
from panel.service import PanelError
from test_firststeps import make

APP = {"package.json": '{"scripts":{"start":"node server.js"}}', "server.js": "app.get('/api/health');app.listen(process.env.PORT || 4000)"}


def fake_failure(panel, aid, matched, cause="", stage="candidate", trigger="manual"):
    """Uma publicação que falhou com este diagnóstico, já com a sugestão calculada."""
    import json
    did = panel.db.x("INSERT INTO deployments(app_id,trigger,status,started_at,finished_at,created_by,commit_sha) VALUES(?,?,'failed',1,2,'t','abc')", (aid, trigger))
    d = panel.db.one("SELECT * FROM deployments WHERE id=?", (did,))
    r = {"matched": matched, "cause": cause, "fix": [], "stage": stage}
    r["action"] = panel.suggest_fix(d, r, stage)
    panel.db.x("UPDATE deployments SET diagnosis=? WHERE id=?", (json.dumps(r), did))
    return did


@pytest.mark.parametrize("now,after", [("512m", "1g"), ("1g", "2g"), ("300m", "1g"), ("4g", ""), ("", ""), ("lixo", "")])
def test_memory_climbs_one_step_and_stops_at_the_top(now, after):
    assert autofix.more_memory(now) == after


@pytest.mark.parametrize("command,after", [("npm ci && node --test test/", "npm ci && node --test"), ("node --test --test-reporter=spec ./tests", "node --test --test-reporter=spec"), ("node --test", ""), ("npm test", "")])
def test_node_test_folder_is_dropped(command, after):
    assert autofix.node_test_command(command) == after


def test_memory_fix_is_offered_applied_and_published(panel, admin, repo):
    aid = new_app(panel, admin, repo)
    deploy(panel, aid)
    did = fake_failure(panel, aid, "oom")
    fix = panel.fix_for(admin, panel.deployment_view(did))
    assert (fix["field"], fix["before"], fix["after"]) == ("memory", "512m", "1g")
    out = panel.fix_apply(admin, did)
    assert panel.wait_idle(30) and panel.get_app(aid)["memory"] == "1g" and out["deployment"] > did
    assert panel.db.one("SELECT 1 FROM audit WHERE action='deploy.correcao_aplicada'")
    with pytest.raises(PanelError, match="não vale mais"):
        panel.fix_apply(admin, did)


def test_port_and_health_come_from_the_code(panel, admin, tmp_path):
    aid = new_app(panel, admin, make(tmp_path, APP), container_port=3000, health_path="/health")
    deploy(panel, aid)
    assert panel.fix_for(admin, panel.deployment_view(fake_failure(panel, aid, "wrong_port")))["after"] == 4000
    assert panel.fix_for(admin, panel.deployment_view(fake_failure(panel, aid, "health_404")))["after"] == "/api/health"


def test_not_offered_when_it_would_not_work(panel, admin, repo):
    aid = new_app(panel, admin, repo)
    deploy(panel, aid)
    dev = {"username": "d", "role": "dev", "client_id": None}
    did = fake_failure(panel, aid, "oom")
    assert panel.fix_for(dev, panel.deployment_view(did))
    assert panel.fix_for({**dev, "role": "viewer"}, panel.deployment_view(did)) is None
    assert panel.fix_for({**dev, "client_id": 1, "org_admin": 1}, panel.deployment_view(did)) is None       # memória é da equipe da plataforma
    panel.update_app(admin, aid, {"memory": "2g"})
    assert panel.fix_for(dev, panel.deployment_view(did)) is None               # o ajuste já mudou
    repo.commit("toml", **{"opsteira.toml": '[resources]\nmemory = "512m"\n'})
    assert fake_failure(panel, aid, "oom", stage="build") and panel.fix_for(dev, panel.deployment_view(fake_failure(panel, aid, "desconhecido"))) is None


def test_missing_branch_is_replaced_by_the_main_one(panel, admin, repo):
    aid = new_app(panel, admin, repo, branch="sumiu")
    d = deploy(panel, aid)
    assert d["status"] == "failed" and panel.fix_for(admin, d)["after"] == "main"
    panel.fix_apply(admin, d["id"])
    assert panel.wait_idle(30) and panel.app_view(panel.get_app(aid))["last_deployment"]["status"] == "success"
