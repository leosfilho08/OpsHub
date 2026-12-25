"""Horário para publicar: fora dele a versão espera na fila, e a mais nova sai quando abre."""
import hashlib
import hmac
import json
from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from panel import publishwindow
from panel.errors import PanelError

from helpers import deploy, new_app

RECIFE = ZoneInfo("America/Recife")
FRIDAY_NIGHT, SATURDAY = datetime(2026, 12, 25, 20, 40, tzinfo=RECIFE), datetime(2026, 12, 26, 10, 0, tzinfo=RECIFE)
HOURS = "seg-sex 08:00-18:00; sab 09:00-12:00"


@pytest.fixture
def at(panel, monkeypatch):
    """Escolhe que horas são para o painel."""
    panel.set_timezone({"username": "admin", "role": "admin"}, "America/Recife")

    def go(moment):
        real = publishwindow.state
        monkeypatch.setattr("panel.deployqueue.publishwindow.state", lambda text, now, real=getattr(real, "real", real): real(text, moment))
        publishwindow.state.real = getattr(real, "real", real)
    return go


@pytest.fixture
def app(panel, admin, repo, at):
    aid = new_app(panel, admin, repo, auto_deploy=True)
    deploy(panel, aid)
    panel.update_app(admin, aid, {"deploy_window": HOURS})
    at(FRIDAY_NIGHT)
    return aid


@pytest.fixture
def dev():
    return {"id": 2, "username": "bia", "role": "dev", "client_id": None}


def queue(panel):
    return panel.db.q("SELECT * FROM deploy_queue")


# ---------------------------------------------------------------- o texto do horário
@pytest.mark.parametrize("text, same", [
    ("Seg - Sex 8:00-18:00; sáb 09:00-12:00", HOURS), ("sex-seg 00:00-24:00", "seg,sex-dom 00:00-24:00"), ("qua,seg 10:00 às 12:30", "seg,qua 10:00-12:30"), ("", ""), ("\n", ""),
])
def test_text_is_always_written_the_same_way(text, same):
    assert publishwindow.normalize(text) == same == publishwindow.normalize(same)


@pytest.mark.parametrize("text, words", [
    ("seg 8-18", "não entendi"), ("xyz 08:00-10:00", "dia desconhecido"), ("seg 25:00-26:00", "hora inválida"), ("seg 08:60-10:00", "hora inválida"), ("seg 08:00-08:00", "iguais"),
    ("; ".join(["seg 08:00-09:00"] * 8), "no máximo"),
])
def test_text_errors_say_what_is_wrong(text, words):
    with pytest.raises(ValueError, match=words):
        publishwindow.parse(text)


@pytest.mark.parametrize("text, now, opens, closes", [
    (HOURS, FRIDAY_NIGHT, "26 09:00", None), (HOURS, SATURDAY, None, "26 12:00"), ("sex 22:00-02:00", FRIDAY_NIGHT, "25 22:00", None),
    ("sex 22:00-02:00", datetime(2026, 12, 26, 1, 0, tzinfo=RECIFE), None, "26 02:00"),               # atravessa a meia-noite
    ("sex 08:00-24:00; sab 00:00-06:00", FRIDAY_NIGHT, None, "26 06:00"),                               # dois horários seguidos são um só
    ("seg-dom 00:00-24:00", FRIDAY_NIGHT, None, None), ("sex 08:00-20:40", FRIDAY_NIGHT, "01 08:00", None),
])
def test_when_it_opens_and_closes(text, now, opens, closes):
    s = publishwindow.state(text, now)
    show = lambda ts: datetime.fromtimestamp(ts, RECIFE).strftime("%d %H:%M") if ts else None  # noqa: E731
    assert (s["open"], show(s["opens_at"]), show(s["closes_at"])) == (opens is None, opens, closes)


# ---------------------------------------------------------------- publicação automática
def test_new_commit_waits_for_the_hour_and_the_newest_one_goes(panel, admin, repo, app, at):
    before = panel.get_app(app)["current_deployment_id"]
    panel.poll_once()
    repo.commit("de madrugada")
    panel.poll_once()
    newest = repo.commit("de madrugada, corrigido")
    panel.poll_once()
    assert [(r["trigger"], r["sha"]) for r in queue(panel)] == [("poll", newest)] and panel.wait_idle(5) and panel.get_app(app)["current_deployment_id"] == before
    panel.queue_tick()                                # ainda fechado: nada sai
    assert len(queue(panel)) == 1
    view = panel.app_view(panel.get_app(app), admin)["publish_window"]
    assert view["waiting"]["sha"] == newest and not view["open"] and view["can_skip"]
    at(SATURDAY)
    panel.queue_tick()
    assert panel.wait_idle(30) and not queue(panel)
    d = panel.deployments(app)[0]
    assert (d["status"], d["commit_sha"], d["trigger"]) == ("success", newest, "poll")


def test_webhook_answers_that_the_version_is_waiting(panel, admin, repo, app):
    a = panel.get_app(app)
    body = json.dumps({"ref": "refs/heads/main", "after": "a" * 40, "head_commit": {"message": "Muda o preço\n\ndetalhe"}}).encode()
    sign = "sha256=" + hmac.new(a["webhook_secret"].encode(), body, hashlib.sha256).hexdigest()
    r = panel.webhook(app, {"X-GitHub-Event": "push", "X-Hub-Signature-256": sign}, body)
    assert r["ok"] and "fila" in r["msg"] and [(q["sha"], q["msg"]) for q in queue(panel)] == [("a" * 40, "Muda o preço")]


def test_commit_that_arrives_during_a_deploy_is_not_lost(panel, admin, repo):
    aid = new_app(panel, admin, repo, auto_deploy=True)
    deploy(panel, aid)
    panel.poll_once()
    panel._claim(aid)                                 # outro pipeline em andamento
    sha = repo.commit("chegou no meio")
    panel.poll_once()
    panel.queue_tick()
    assert [q["sha"] for q in queue(panel)] == [sha]
    panel.release(aid)
    panel.queue_tick()
    assert panel.wait_idle(30) and panel.deployments(aid)[0]["commit_sha"] == sha and not queue(panel)


# ---------------------------------------------------------------- publicação pedida por uma pessoa
def test_person_chooses_between_the_queue_and_now(panel, admin, repo, app):
    with pytest.raises(PanelError, match="fora do horário") as e:
        panel.request_deploy(admin, app)
    assert e.value.status == 409 and e.value.extra["window"]["opens"] == "sab 26/12 às 09:00"
    assert panel.request_deploy(admin, app, queue=True)["queued"] and len(queue(panel)) == 1
    did = panel.queue_now(admin, app)["deployment"]
    assert panel.wait_idle(30) and panel.deployment_view(did)["status"] == "success" and not queue(panel)
    assert panel.db.one("SELECT 1 FROM audit WHERE action='deploy.fora_do_horario'")
    panel.request_deploy(admin, app, queue=True)
    panel.queue_cancel(admin, app)
    with pytest.raises(PanelError, match="fila"):
        panel.queue_cancel(admin, app)


def test_mandatory_hours_only_an_administrator_skips(panel, admin, dev, repo, app):
    panel.pipeline_defaults_set(admin, {"deploy_window": HOURS, "locked": ["deploy_window"]})
    with pytest.raises(PanelError, match="só um administrador"):
        panel.request_deploy(dev, app, now=True)
    assert panel.request_deploy(dev, app, queue=True)["queued"]
    with pytest.raises(PanelError, match="só um administrador"):
        panel.queue_now(dev, app)
    assert panel.request_deploy(admin, app, now=True)["deployment"] and panel.wait_idle(30) and not queue(panel)       # a mais nova já saiu: a fila esvazia


def test_chosen_commit_waits_and_keeps_its_place(panel, admin, repo, app, at):
    old = panel.deployments(app)[0]["commit_sha"]
    repo.commit("mais novo")
    assert panel.start_commit(admin, app, old, queue=True)["queued"]
    at(SATURDAY)
    panel.queue_tick()
    assert panel.wait_idle(30) and panel.deployments(app)[0]["commit_sha"] == old


def test_what_never_waits(panel, admin, repo, app):
    version = panel.deployments(app)[0]["id"]
    assert panel.request_deploy(admin, app, now=True) and panel.wait_idle(30)
    assert panel.start_rollback(admin, app, version) and panel.wait_idle(30)
    panel.restart_app(admin, app)
    first = new_app(panel, admin, repo, name="nova", deploy_window=HOURS)
    assert panel.request_deploy(admin, first)["deployment"] and panel.wait_idle(30)                    # primeira publicação
    assert panel.start_commit(admin, app, panel.deployments(app)[0]["commit_sha"], validate_only=True)["deployment"] and panel.wait_idle(30)


def test_promotion_waits_and_refuses_another_version(panel, admin, repo, app, at):
    tid = panel.test_env_create(admin, app, {})["id"]
    assert panel.wait_idle(30)
    panel.sample_once()
    assert panel.window_state(panel.get_app(tid)) is None                                                 # o teste publica a qualquer hora
    assert panel.request_promotion(admin, app, queue=True)["queued"]
    repo.commit("versão que ninguém pediu para promover")
    deploy(panel, tid)
    at(SATURDAY)
    panel.queue_tick()
    assert not queue(panel) and "mudou" in panel.db.one("SELECT detail FROM audit WHERE action='deploy.fila_falhou'")["detail"]
    panel.sample_once()
    at(FRIDAY_NIGHT)
    panel.request_promotion(admin, app, queue=True)
    at(SATURDAY)
    panel.queue_tick()
    assert panel.wait_idle(30) and panel.deployments(app)[0]["trigger"] == "promote" and panel.deployments(app)[0]["status"] == "success"


def test_hours_as_code_and_time_zone(panel, admin, dev):
    r = panel.pipeline_defaults_code({"code": '[deploy]\nwindow = "Seg-Sex 8:00-18:00"\n'})
    assert r["ok"] and r["values"]["deploy_window"] == "seg-sex 08:00-18:00"
    bad = panel.pipeline_defaults_code({"code": '[deploy]\nauto = true\nwindow = "quando der"\n'})
    assert bad["problems"][0]["line"] == 3 and "não entendi" in bad["problems"][0]["text"]
    assert panel.set_timezone(admin, "America/Manaus")["name"] == "America/Manaus" and str(panel._tz()) == "America/Manaus"
    for wrong in ("Marte/Base", "../../etc/passwd"):
        with pytest.raises(PanelError, match="fuso"):
            panel.set_timezone(admin, wrong)
    with pytest.raises(PanelError):
        panel.set_timezone(dev, "UTC")
    assert panel.set_timezone(admin, "")["timezone"] == ""
