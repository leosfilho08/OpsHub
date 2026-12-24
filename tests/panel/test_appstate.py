"""Estado de uma aplicação em uma palavra só (o que a visão geral, a lista e a página da aplicação mostram)."""
import threading

import pytest

from helpers import deploy, new_app
from panel.appstate import app_state
from panel.service import PanelError

BASE = dict(kind="web", current=True, running=False, awaiting_approval=False, last_status="success", healthy=True)


@pytest.mark.parametrize("change,expected", [
    ({}, "live"),
    ({"healthy": False}, "down"),
    ({"healthy": None}, "checking"),
    ({"kind": "cron", "healthy": False}, "scheduled"),                       # cron não tem container permanente
    ({"running": True}, "running"),
    ({"running": True, "awaiting_approval": True}, "waiting"),               # pausado não é "rodando"
    ({"current": False, "last_status": "failed"}, "failed"),
    ({"current": False, "last_status": None}, "new"),
    ({"last_status": "failed"}, "live"),                                      # a versão anterior continua atendendo
])
def test_state(change, expected):
    assert app_state(**{**BASE, **change}) == expected


def test_paused_for_approval_is_waiting_and_does_not_hold_the_panel(panel, admin, repo):
    aid = new_app(panel, admin, repo)
    deploy(panel, aid)
    panel.update_app(admin, aid, {"require_approval": True})
    repo.commit("precisa de aprovação")
    did = panel.start_deploy("teste", aid)
    assert panel.wait_idle(30, paused_ok=True)                                # não espera a decisão humana
    d = panel.db.one("SELECT approval FROM deployments WHERE id=?", (did,))
    assert d["approval"] == "pending"
    assert panel.app_view(panel.get_app(aid))["state"] == "waiting"
    panel.restart_app(admin, aid)                                             # pausado não mexe nos containers: reiniciar pode


def test_two_restarts_at_once_do_not_fight_for_the_same_port(panel, admin, repo, engine, monkeypatch):
    aid = new_app(panel, admin, repo)
    deploy(panel, aid)
    inside, go, start = threading.Event(), threading.Event(), type(engine).start

    def slow(self, *a, **k):
        inside.set()
        go.wait(10)
        return start(self, *a, **k)
    monkeypatch.setattr(type(engine), "start", slow)
    t = threading.Thread(target=panel.restart_app, args=(admin, aid))
    t.start()
    assert inside.wait(10)
    with pytest.raises(PanelError, match="em andamento"):
        panel.restart_app(admin, aid)
    go.set()
    t.join(10)
    panel.restart_app(admin, aid)                                             # terminou: a vez é liberada


def test_logs_cover_every_replica_and_cron_shows_the_last_run(panel, admin, repo):
    aid = new_app(panel, admin, repo, replicas=2)
    deploy(panel, aid)
    text = panel.app_logs(aid)
    assert "logs de tb-demo-app\n" in text and "tb-demo-app-" in text and text.count("=====") == 4
    cid = new_app(panel, admin, repo, name="tarefa", kind="cron", schedule="0 3 * * *", run_command="echo oi")
    assert "ainda não rodou" in panel.app_logs(cid)
    deploy(panel, cid)
    panel.run_job(cid, "manual", "teste", wait=True)
    assert "ainda não rodou" not in panel.app_logs(cid)


def test_simultaneous_deploys_never_get_the_same_temporary_port(panel):
    with panel.temp_port() as a, panel.temp_port() as b:
        assert a != b
    with panel.temp_port() as c:
        assert c == a                                                         # devolvida depois do uso
