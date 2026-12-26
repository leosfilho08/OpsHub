"""Variáveis salvas que ainda não valem, quem mudou o quê, e a aplicação parada de propósito."""
import pytest
from datetime import datetime

from panel.errors import PanelError

from helpers import deploy, new_app

CLIENT = {"username": "ana", "role": "dev", "id": 9, "client_id": 3}


def waiting(panel, admin, aid):
    return panel.app_view(panel.get_app(aid), admin)["env_waiting"]


def test_saved_variable_waits_until_the_application_restarts(panel, admin, repo):
    aid = new_app(panel, admin, repo)
    panel.set_env(admin, aid, [{"key": "COR", "value": "azul"}])
    assert waiting(panel, admin, aid) == [], "ainda não publicada: a primeira publicação já leva tudo"
    deploy(panel, aid)
    assert waiting(panel, admin, aid) == []
    panel.set_env(admin, aid, [{"key": "COR", "value": "verde"}, {"key": "NOVA", "value": "1"}])
    assert waiting(panel, admin, aid) == ["COR", "NOVA"]
    panel.set_env(admin, aid, [{"key": "COR", "value": "azul"}], ["NOVA"])
    assert waiting(panel, admin, aid) == [], "voltar ao valor de antes não pede reinício"
    db = panel.create_database(admin, "loja-db", "postgres")
    panel.link_database(admin, aid, db)
    assert waiting(panel, admin, aid) == ["DATABASE_URL"], "o que vem de um banco também conta"
    panel.restart_app(admin, aid)
    assert waiting(panel, admin, aid) == []


def test_group_change_waits_and_a_new_version_applies_it(panel, admin, repo):
    aid = new_app(panel, admin, repo)
    gid = panel.create_env_group(admin, "comuns")
    panel.set_group_vars(admin, gid, [{"key": "FUSO", "value": "UTC"}])
    panel.attach_env_group(admin, aid, gid)
    deploy(panel, aid)
    panel.set_group_vars(admin, gid, [{"key": "FUSO", "value": "America/Sao_Paulo"}])
    assert waiting(panel, admin, aid) == ["FUSO"]
    deploy(panel, aid)
    assert waiting(panel, admin, aid) == []


def test_stored_marks_never_show_a_value(panel, admin, repo):
    aid = new_app(panel, admin, repo)
    panel.set_env(admin, aid, [{"key": "SENHA", "value": "muito-secreta"}])
    deploy(panel, aid)
    raw = panel.db.conn.execute("SELECT env_applied FROM apps WHERE id=?", (aid,)).fetchone()[0]
    assert raw.startswith("enc:") and "muito-secreta" not in panel.get_app(aid)["env_applied"]


def test_history_says_who_changed_what_without_values(panel, admin, repo):
    aid = new_app(panel, admin, repo)
    panel.set_env(admin, aid, [{"key": "A", "value": "valor-um"}, {"key": "B", "value": "2"}])
    panel.set_env(admin, aid, [{"key": "A", "value": "valor-um"}, {"key": "B", "value": "3"}], ["C"])
    panel.set_env(admin, aid, [{"key": "B", "value": "3"}], ["A"])
    panel.set_env(admin, aid, [{"key": "B", "value": "3"}])                      # salvar sem mudar nada não vira registro
    rows = panel.env_history(admin, aid)
    assert [r["detail"] for r in rows] == ["removeu A", "mudou B", "criou A, B"] and {r["user"] for r in rows} == {admin["username"]}
    assert "valor-um" not in str(rows)
    assert {r["user"] for r in panel.env_history(CLIENT, aid)} == {"equipe da plataforma"}


def test_stopped_application_raises_no_alarm_and_comes_back(panel, admin, repo, engine):
    aid = new_app(panel, admin, repo)
    with pytest.raises(PanelError, match="publicada"):
        panel.stop_app(admin, aid)
    deploy(panel, aid)
    panel.sample_once()
    name = panel.placements(panel.get_app(aid), persist=False)[0][0]["name"]
    panel.stop_app(admin, aid)
    assert engine.status(name) == "exited" and panel.app_view(panel.get_app(aid), admin)["state"] == "stopped"
    before = panel.db.one("SELECT COUNT(*) n FROM samples WHERE app_id=?", (aid,))["n"]
    for _ in range(3):
        panel.sample_once()
    assert panel.db.one("SELECT COUNT(*) n FROM samples WHERE app_id=?", (aid,))["n"] == before, "o tempo parada não conta como queda"
    assert panel.db.q("SELECT key FROM alerts WHERE resolved_at IS NULL AND key LIKE 'app.%'") == []
    assert panel.app_summary(admin, aid)["health"]["state"] == "off"
    assert panel.auto_deploy("github", aid, "webhook", "a" * 40) is None, "um commit não religa sozinho"
    with pytest.raises(PanelError, match="já está parada"):
        panel.stop_app(admin, aid)
    panel.set_env(admin, aid, [{"key": "COR", "value": "azul"}])
    panel.start_app(admin, aid)
    assert engine.status(name) == "running" and panel.app_view(panel.get_app(aid), admin)["state"] != "stopped" and waiting(panel, admin, aid) == []


def test_publishing_turns_a_stopped_application_on(panel, admin, repo):
    aid = new_app(panel, admin, repo)
    deploy(panel, aid)
    panel.stop_app(admin, aid)
    assert deploy(panel, aid)["status"] == "success" and panel.get_app(aid)["stopped_at"] is None


def test_stopped_schedule_does_not_run(panel, admin, repo):
    aid = new_app(panel, admin, repo, kind="cron", schedule="* * * * *", run_command="true")
    deploy(panel, aid)
    panel.stop_app(admin, aid)
    noon = datetime(2026, 12, 26, 12, 0)
    assert panel.cron_tick(noon) == []
    panel.start_app(admin, aid)
    assert len(panel.cron_tick(noon)) == 1
