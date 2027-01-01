"""Regras obrigatórias da Pipeline padrão: valem em toda aplicação que pode seguir o padrão, e ninguém muda sozinho."""
import pytest

from panel.errors import PanelError
from panel.pipedefaults import GROUPS, LABELS

from helpers import deploy, new_app


def link(panel, aid):
    return panel.pipeline_link(panel.get_app(aid))


@pytest.fixture
def dev(panel, admin):
    panel.create_user(admin, "dev1", "Dev-Teste-1234", "dev")
    return panel.db.one("SELECT * FROM users WHERE username='dev1'")


def free(panel, admin, repo, **kw):
    """Aplicação que não segue nada do padrão."""
    aid = new_app(panel, admin, repo, **kw)
    panel.db.x("UPDATE apps SET pipeline_follow='' WHERE id=?", (aid,))
    return aid


def test_a_lock_reaches_who_did_not_follow(panel, admin, repo):
    aid = free(panel, admin, repo, backup_before_deploy=False)
    r = panel.pipeline_defaults_preview(admin, {"backup_before_deploy": True, "locked": ["backup_before_deploy"]})
    assert [a["id"] for a in r["apps"]] == [aid] and r["apps"][0]["changes"][0]["key"] == "backup_before_deploy"
    assert panel.get_app(aid)["backup_before_deploy"] == 0                       # a prévia não grava nada
    panel.pipeline_defaults_set(admin, {"backup_before_deploy": True, "locked": ["backup_before_deploy"]})
    assert panel.get_app(aid)["backup_before_deploy"] == 1
    assert link(panel, aid)["locked"] == ["backup_before_deploy"] and link(panel, aid)["follow"] == ["backup_before_deploy"]


@pytest.mark.parametrize("who", ["admin", "dev"])
def test_nobody_changes_a_locked_setting_in_one_application(panel, admin, dev, repo, who):
    user = {"admin": admin, "dev": dev}[who]
    aid = new_app(panel, admin, repo)
    panel.pipeline_defaults_set(admin, {"trivy": True, "locked": ["trivy", "memory"]})
    for change in ({"trivy": False}, {"memory": "4g"}, {"pipeline_follow": {"trivy": False}}):
        with pytest.raises(PanelError, match="regra obrigatória") as e:
            panel.update_app(user, aid, change)
        assert e.value.status == 403
    panel.update_app(user, aid, {"trivy": True, "memory": "512m", "cpus": "2"})       # mandar o mesmo valor junto com outro ajuste é normal
    a = panel.get_app(aid)
    assert (a["trivy"], a["memory"], a["cpus"]) == (1, "512m", "2")


def test_new_application_is_born_with_the_rule(panel, admin, repo):
    panel.pipeline_defaults_set(admin, {"memory": "1g", "locked": ["memory"]})
    aid = new_app(panel, admin, repo, memory="256m", cpus="2")
    a = panel.get_app(aid)
    assert (a["memory"], a["cpus"]) == ("1g", "2") and "memory" in link(panel, aid)["follow"]


def test_the_file_in_the_repository_does_not_beat_the_rule(panel, admin, repo):
    aid = new_app(panel, admin, repo)
    panel.pipeline_defaults_set(admin, {"custom_stages": [{"name": "lint", "image": "node:22", "command": "npm run lint"}], "locked": ["memory", "custom_stages", "trivy"]})
    repo.commit("fugir", **{"opsteira.toml": '[resources]\nmemory = "4g"\ncpus = "2"\n[security]\ntrivy = false\n[[stage]]\nname = "nada"\nimage = "node:22"\ncommand = "true"\n'})
    d = deploy(panel, aid)
    a, names = panel.get_app(aid), [s["name"] for s in d["stages"]]
    assert (a["memory"], a["cpus"], a["trivy"]) == ("512m", "2", 1)
    assert "lint" in names and "nada" not in names
    log = next(s["log"] for s in d["stages"] if s["name"] == "source")
    assert "ignorado o que é regra obrigatória da Pipeline padrão: Etapas extras, Memória, Procurar vulnerabilidades" in log
    assert link(panel, aid)["from_code"] == ["cpus"]


def test_a_rule_created_later_beats_the_code_already_in_use(panel, admin, repo):
    aid = new_app(panel, admin, repo)
    repo.commit("recursos", **{"opsteira.toml": '[resources]\nmemory = "256m"\n'})
    deploy(panel, aid)
    assert panel.get_app(aid)["memory"] == "256m"
    r = panel.pipeline_defaults_preview(admin, {"locked": ["memory"]})
    assert r["apps"][0]["changes"] == [{"key": "memory", "from": "256m", "to": "512m"}]
    panel.pipeline_defaults_set(admin, {"locked": ["memory"]})
    assert panel.get_app(aid)["memory"] == "512m"
    deploy(panel, aid)
    assert panel.get_app(aid)["memory"] == "512m"


def test_mandatory_tests_stop_who_has_none(panel, admin, repo):
    aid = new_app(panel, admin, repo)
    r = panel.pipeline_defaults_preview(admin, {"locked": ["tests"]})
    assert [(a["id"], a["needs_tests"]) for a in r["apps"]] == [(aid, True)]
    panel.pipeline_defaults_set(admin, {"locked": ["tests"]})
    d = deploy(panel, aid)
    test = next(s for s in d["stages"] if s["name"] == "test")
    assert d["status"] == "failed" and "os testes são obrigatórios" in test["log"]
    panel.update_app(admin, aid, {"test_image": "node:22", "test_command": "npm test"})         # ter os próprios continua permitido
    assert deploy(panel, aid)["status"] == "success"
    panel.update_app(admin, aid, {"test_image": "", "test_command": ""})
    panel.pipeline_defaults_set(admin, {"test_image": "node:22", "test_command": "npm run check", "locked": ["tests"]})
    d = deploy(panel, aid)
    assert d["status"] == "success" and next(s for s in d["stages"] if s["name"] == "test")["status"] == "success"


def test_unlocking_keeps_the_value_and_gives_the_choice_back(panel, admin, repo):
    aid = free(panel, admin, repo, backup_before_deploy=False)
    panel.pipeline_defaults_set(admin, {"backup_before_deploy": True, "locked": ["backup_before_deploy"]})
    panel.pipeline_defaults_set(admin, {"backup_before_deploy": True, "locked": []})
    assert panel.get_app(aid)["backup_before_deploy"] == 1 and link(panel, aid)["locked"] == []
    panel.update_app(admin, aid, {"backup_before_deploy": False})
    assert panel.get_app(aid)["backup_before_deploy"] == 0


def test_test_environment_obeys_the_rules_of_production(panel, admin, repo):
    aid = new_app(panel, admin, repo)
    panel.pipeline_defaults_set(admin, {"locked": ["tests", "trivy"]})
    env = panel.test_env_create(admin, aid, {})
    child = panel.get_app(env["id"])
    assert panel.locks_for(child) == ["tests", "trivy"] and panel.locks_for({**child, "environment": ""}) == []       # um preview de PR fica de fora


def test_unknown_or_impossible_rule_is_refused(panel, admin):
    assert set(LABELS) == set(GROUPS) - {"release"}
    for bad in (["release"], ["foguete"], "memory"):
        with pytest.raises(PanelError, match="regra obrigatória desconhecida"):
            panel.pipeline_defaults_set(admin, {"locked": bad})


def test_rules_in_the_code(panel, admin, repo):
    aid = new_app(panel, admin, repo)
    code = '[deploy]\napproval = true\n\n[rules]\nlocked = ["deploy.approval", "test"]\n'
    panel.pipeline_defaults_set(admin, {"code": code})
    assert panel.pipeline_defaults()["locked"] == ["tests", "require_approval"] and panel.get_app(aid)["require_approval"] == 1
    everything = {**panel.pipeline_defaults(), "locked": list(LABELS)}
    text = panel.pipeline_defaults_code({"values": everything})["code"]
    assert panel.pipeline_defaults_code({"code": text})["values"]["locked"] == list(LABELS)
    bad = panel.pipeline_defaults_code({"code": '[deploy]\nauto = true\n\n[rules]\nlocked = ["deploy.foguete"]\n'})
    assert not bad["ok"] and bad["problems"][0]["line"] == 5 and "deploy.approval" in bad["problems"][0]["text"]


def test_dev_does_not_create_rules(panel, admin, dev):
    with pytest.raises(PanelError):
        panel.pipeline_defaults_set(dev, {"locked": ["trivy"]})
    assert panel.pipeline_defaults()["locked"] == []
