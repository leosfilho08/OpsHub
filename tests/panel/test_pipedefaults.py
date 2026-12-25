"""Pipeline padrão: quem segue muda junto, quem não segue fica como está."""
import json

import pytest

from panel.errors import PanelError
from panel.pipedefaults import GROUPS

from helpers import deploy, new_app

GH = {"repo_url": "https://github.com/acme/loja.git"}


def legacy(panel, aid):
    """Aplicação cadastrada antes de existir o padrão."""
    panel.db.x("UPDATE apps SET pipeline_follow='' WHERE id=?", (aid,))


def link(panel, aid):
    return panel.pipeline_link(panel.get_app(aid))


def test_new_app_follows_everything_and_changes_with_the_default(panel, admin, repo):
    aid = new_app(panel, admin, repo)
    assert link(panel, aid)["follow"] == list(GROUPS)
    before = panel.get_app(aid)
    assert (before["auto_deploy"], before["trivy"], before["trivy_block"], before["memory"], before["cpus"], before["strategy"]) == (1, 1, 0, "512m", "1", "rolling")
    out = panel.pipeline_defaults_set(admin, {"backup_before_deploy": True, "memory": "1g"})
    assert out == {"changed": ["backup_before_deploy", "memory"], "apps": 1}
    a = panel.get_app(aid)
    assert a["backup_before_deploy"] == 1 and a["memory"] == "1g"
    assert panel.db.one("SELECT detail FROM audit WHERE action='pipeline.padrao_alterado'")["detail"] == "aplicações: demo-app"


def test_app_from_before_the_feature_never_changes_by_itself(panel, admin, repo):
    aid = new_app(panel, admin, repo)
    legacy(panel, aid)
    panel.pipeline_defaults_set(admin, {"require_approval": True, "custom_stages": [{"name": "lint", "image": "node:22", "command": "npm run lint"}]})
    a = panel.get_app(aid)
    assert not a["require_approval"] and json.loads(a["custom_stages"] or "[]") == []
    row = panel.pipeline_defaults_view()["apps"][0]
    assert row["follow"] == [] and row["different"] == ["custom_stages", "require_approval"]


def test_changing_a_setting_in_the_app_detaches_only_it(panel, admin, repo):
    aid = new_app(panel, admin, repo)
    panel.update_app(admin, aid, {"trivy_block": True, "trivy": True, "branch": "main"})
    assert "trivy_block" not in link(panel, aid)["follow"] and "trivy" in link(panel, aid)["follow"]
    panel.pipeline_defaults_set(admin, {"trivy": False})
    assert panel.get_app(aid)["trivy"] == 0 and panel.get_app(aid)["trivy_block"] == 1
    panel.update_app(admin, aid, {"trivy_block": True, "pipeline_follow": {"trivy_block": True}})        # volta ao padrão: vale o do painel, não o que a tela mandou
    assert panel.get_app(aid)["trivy_block"] == 0 and link(panel, aid)["follow"] == list(GROUPS)


def test_value_equal_to_the_default_can_be_kept_apart(panel, admin, repo):
    aid = new_app(panel, admin, repo)
    panel.update_app(admin, aid, {"pipeline_follow": {"memory": False}})
    panel.pipeline_defaults_set(admin, {"memory": "2g"})
    assert panel.get_app(aid)["memory"] == "512m"


def test_values_sent_at_creation_become_own_only_when_different(panel, admin, repo):
    aid = new_app(panel, admin, repo, auto_deploy=False, trivy=True, memory="1g")
    assert set(GROUPS) - set(link(panel, aid)["follow"]) == {"auto_deploy", "memory"}
    a = panel.get_app(aid)
    assert a["auto_deploy"] == 0 and a["memory"] == "1g"


def test_preview_says_what_changes_without_saving(panel, admin, repo):
    aid = new_app(panel, admin, repo)
    legacy(panel, new_app(panel, admin, repo, name="antiga"))
    r = panel.pipeline_defaults_preview(admin, {"require_approval": True})
    assert r == {"changed": ["require_approval"], "apps": [{"id": aid, "name": "demo-app", "changes": [{"key": "require_approval", "from": False, "to": True}], "needs_token": False}]}
    assert panel.pipeline_defaults()["require_approval"] is False and not panel.get_app(aid)["require_approval"]


def test_ci_is_only_required_where_there_is_github_or_gitlab(panel, admin, repo):
    local, gh = new_app(panel, admin, repo), new_app(panel, admin, repo, name="loja", **GH)
    r = panel.pipeline_defaults_preview(admin, {"require_ci": True})
    assert [(x["name"], x["needs_token"]) for x in r["apps"]] == [("loja", True)]
    panel.pipeline_defaults_set(admin, {"require_ci": True})
    assert panel.get_app(local)["require_ci"] == 0 and panel.get_app(gh)["require_ci"] == 1
    assert link(panel, local)["from_code"] == []
    panel.update_app(admin, local, GH)                       # ganhou um repositório com CI: passa a valer
    assert panel.get_app(local)["require_ci"] == 1


def test_strategy_only_applies_to_web_and_keeps_the_app_probe_path(panel, admin, repo):
    web, worker = new_app(panel, admin, repo, rollout={"probe_path": "/api/status"}), new_app(panel, admin, repo, name="fila", kind="worker")
    panel.pipeline_defaults_set(admin, {"strategy": "canary", "rollout": {"steps": [20], "step_seconds": 5, "probe_path": "/nao-vale"}})
    a = panel.get_app(web)
    ro = json.loads(a["rollout"])
    assert a["strategy"] == "canary" and ro["steps"] == [20] and ro["probe_path"] == "/api/status"
    assert panel.get_app(worker)["strategy"] == "rolling"
    panel.update_app(admin, web, {"strategy": "canary", "rollout": {**ro, "probe_path": "/x"}})          # o caminho testado é da aplicação
    assert "strategy" in link(panel, web)["follow"] and json.loads(panel.get_app(web)["rollout"])["probe_path"] == "/x"
    panel.update_app(admin, web, {"strategy": "canary", "rollout": {**ro, "steps": [30]}})
    assert "strategy" not in link(panel, web)["follow"]


def test_follow_all_can_be_previewed_and_applied(panel, admin, repo):
    aid = new_app(panel, admin, repo, memory="1g")
    legacy(panel, aid)
    dry = panel.pipeline_follow_all(admin, [aid], dry_run=True)
    assert dry["apps"][0]["changes"] == [{"key": "memory", "from": "1g", "to": "512m"}] and link(panel, aid)["follow"] == []
    panel.pipeline_follow_all(admin, [aid])
    assert panel.get_app(aid)["memory"] == "512m" and link(panel, aid)["follow"] == list(GROUPS)


def test_default_stages_and_approval_run_in_a_real_pipeline(panel, admin, repo):
    aid = new_app(panel, admin, repo)
    panel.pipeline_defaults_set(admin, {"custom_stages": [{"name": "lint", "image": "node:22", "command": "npm run lint"}], "backup_before_deploy": True})
    d = deploy(panel, aid)
    names = [s["name"] for s in d["stages"]]
    assert d["status"] == "success" and names.index("test") < names.index("lint") < names.index("build") and "backup" in names


def test_toml_wins_and_the_default_comes_back_when_it_leaves(panel, admin, repo):
    aid = new_app(panel, admin, repo)
    repo.commit("recursos", **{"terabits.toml": '[resources]\nmemory = "256m"\n'})
    deploy(panel, aid)
    assert panel.get_app(aid)["memory"] == "256m" and link(panel, aid)["from_code"] == ["memory"]
    assert panel.pipeline_defaults_preview(admin, {"memory": "1g"})["apps"] == []        # o arquivo vale mais: nada muda aqui
    panel.pipeline_defaults_set(admin, {"memory": "1g"})
    assert panel.get_app(aid)["memory"] == "256m"
    repo.commit("sem arquivo", **{"terabits.toml": None})
    deploy(panel, aid)
    assert panel.get_app(aid)["memory"] == "1g" and link(panel, aid)["from_code"] == []


def test_previews_and_catalog_apps_stay_out(panel, admin, repo):
    pid = new_app(panel, admin, repo, pipeline_follow=False)
    panel.db.x("UPDATE apps SET store_item='loja/x' WHERE id=?", (pid,))
    panel.pipeline_defaults_set(admin, {"require_approval": True})
    assert not panel.get_app(pid)["require_approval"] and panel.pipeline_defaults_view()["apps"] == []
    for call in (lambda: panel.pipeline_follow_all(admin, [pid]), lambda: panel.update_app(admin, pid, {"pipeline_follow": {"trivy": True}})):
        with pytest.raises(PanelError):
            call()


@pytest.mark.parametrize("bad", [{"branch": "x"}, {"memory": "muita"}, {"strategy": "sorte"}, {"custom_stages": [{"name": "build", "image": "a", "command": "b"}]}, []])
def test_invalid_defaults_are_refused(panel, admin, bad):
    with pytest.raises(PanelError):
        panel.pipeline_defaults_set(admin, bad)


def test_only_admin_changes_the_default(panel, admin, repo):
    aid = new_app(panel, admin, repo)
    panel.create_user(admin, "dev1", "Dev-Teste-1234", "dev")
    dev = panel.auth(panel.login("dev1", "Dev-Teste-1234")[0])
    for call in (lambda: panel.pipeline_defaults_set(dev, {"trivy": False}), lambda: panel.pipeline_defaults_preview(dev, {}), lambda: panel.pipeline_follow_all(dev, [aid])):
        with pytest.raises(PanelError):
            call()
    panel.update_app(dev, aid, {"trivy": False})             # na própria aplicação continua podendo
    assert "trivy" not in link(panel, aid)["follow"]
