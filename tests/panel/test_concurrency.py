"""Duas pessoas ao mesmo tempo: uma resposta por aprovação, e nenhuma tela antiga grava por cima do que outra pessoa mudou."""
import hashlib
import hmac
import json
import threading

import pytest

from panel import security
from panel.errors import PanelError

from helpers import ADMIN_PW, deploy, new_app, wait_until

DEV = {"id": 2, "username": "bia", "role": "dev", "client_id": None}


def conflict(call):
    with pytest.raises(PanelError) as e:
        call()
    assert e.value.status == 409 and e.value.extra == {"conflict": True}


def test_only_one_answer_to_an_approval(panel, admin, repo, monkeypatch):
    aid = new_app(panel, admin, repo)
    deploy(panel, aid)
    panel.update_app(admin, aid, {"require_approval": True})
    repo.commit("precisa de aprovação")
    did = panel.start_deploy("teste", aid)
    wait_until(lambda: panel.db.one("SELECT approval FROM deployments WHERE id=?", (did,))["approval"] == "pending")
    both, one, got = threading.Barrier(2), panel.db.one, []

    def read(sql, args=()):
        row = one(sql, args)
        if sql == "SELECT * FROM deployments WHERE id=?" and threading.current_thread().name.startswith("resposta"):
            both.wait(5)          # as duas pessoas leem “pendente” antes de qualquer uma gravar
        return row

    def answer(yes):
        try:
            panel.approve_deployment(admin, did, yes)
            got.append(yes)
        except PanelError as e:
            got.append(e.status)
    monkeypatch.setattr(panel.db, "one", read)
    threads = [threading.Thread(target=answer, args=(yes,), name=f"resposta-{yes}") for yes in (True, False)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(10)
    assert panel.wait_idle(30)
    assert got.count(409) == 1
    said = panel.db.q("SELECT action FROM audit WHERE target=? AND action IN ('deploy.aprovado','deploy.rejeitado')", (f"#{did}",))
    end = panel.db.one("SELECT status,approval FROM deployments WHERE id=?", (did,))
    assert len(said) == 1 and (end["approval"], end["status"]) in (("approved", "success"), ("rejected", "failed"))


def test_old_pipeline_screen_does_not_turn_the_approval_off(panel, admin, repo):
    aid = new_app(panel, admin, repo)
    screen = panel.app_view(panel.get_app(aid), DEV)
    panel.update_app(admin, aid, {"require_approval": True})
    conflict(lambda: panel.update_app(DEV, aid, {"require_approval": False, "health_path": "/ok", "seen": screen["pipeline_rev"]}))
    assert panel.get_app(aid)["require_approval"] == 1 and panel.get_app(aid)["health_path"] == "/health"
    fresh = panel.app_view(panel.get_app(aid), DEV)["pipeline_rev"]
    panel.update_app(DEV, aid, {"health_path": "/ok", "seen": fresh})
    assert panel.get_app(aid)["health_path"] == "/ok"


def test_publishing_does_not_look_like_a_change(panel, admin, repo):
    aid = new_app(panel, admin, repo)
    seen = panel.app_view(panel.get_app(aid), DEV)["pipeline_rev"]
    deploy(panel, aid)
    panel.update_app(DEV, aid, {"health_path": "/ok", "seen": seen})


def test_pipeline_code_and_default(panel, admin, repo):
    aid = new_app(panel, admin, repo)
    seen = panel.pipeline_code_get(aid)["rev"]
    panel.pipeline_code_set(admin, aid, "[app]\nport = 3000\n", seen)
    conflict(lambda: panel.pipeline_code_set(DEV, aid, "[app]\nport = 4000\n", seen))
    values, at = panel.pipeline_defaults(), panel.pipeline_defaults_view()["updated_at"]
    panel.pipeline_defaults_set(admin, {**values, "seen": at})
    conflict(lambda: panel.pipeline_defaults_set(admin, {**values, "seen": at}))


def env(panel, admin, aid):
    return {r["key"]: r for r in panel.get_env(admin, aid)}


def test_variables(panel, admin, repo):
    aid = new_app(panel, admin, repo)
    panel.set_env(admin, aid, [{"key": k, "value": "1", "secret": False} for k in "AB"])
    screen = env(panel, admin, aid)

    def save(key, value):
        panel.set_env(admin, aid, [{"key": key, "value": value, "secret": False}], seen={key: screen.get(key, {}).get("at")})
    save("A", "ana")
    save("B", "bia")                              # variáveis diferentes não se atrapalham
    assert {k: r["value"] for k, r in env(panel, admin, aid).items()} == {"A": "ana", "B": "bia"}
    conflict(lambda: save("A", "bia"))            # a mesma, sim
    conflict(lambda: panel.set_env(admin, aid, [], ["A"], {"A": screen["A"]["at"]}))
    panel.set_env(admin, aid, [], ["A"])
    conflict(lambda: save("A", "volta"))          # apagada por outra pessoa não volta sozinha
    panel.set_env(admin, aid, [], ["A"], {"A": screen["A"]["at"]})          # apagar o que já foi apagado não é conflito
    screen = env(panel, admin, aid)
    save("C", "1")
    conflict(lambda: save("C", "2"))              # duas pessoas criando o mesmo nome
    assert list(env(panel, admin, aid)) == ["B", "C"]


def test_playbook(panel, admin):
    rid = panel.ansible_local_add(admin, "meus")["id"]

    def book(name):
        return f"- hosts: all\n  tasks:\n    - name: {name}\n      ansible.builtin.ping:\n"

    def save(text, seen):
        panel.ansible_file_save(admin, rid, {"path": "a.yml", "was": "a.yml", "content": text, "seen": seen})
    panel.ansible_file_save(admin, rid, {"path": "a.yml", "content": book("base")})
    seen = panel.ansible_file(admin, rid, "a.yml")["rev"]
    save(book("ana"), seen)
    conflict(lambda: save(book("bia"), seen))
    conflict(lambda: panel.ansible_file_delete(admin, rid, "a.yml", seen))
    assert panel.ansible_file(admin, rid, "a.yml")["content"] == book("ana")
    seen = panel.ansible_file(admin, rid, "a.yml")["rev"]
    panel.ansible_file_delete(admin, rid, "a.yml", seen)
    conflict(lambda: save(book("ana"), seen))     # removido por outra pessoa não ressurge


# ---------------------------------------------------------------- reinício, publicação e fila
@pytest.fixture
def slow_restart(panel, admin, repo, engine, monkeypatch):
    """Uma aplicação no ar e um reinício parado no meio: (id, seguir, o reinício)."""
    aid = new_app(panel, admin, repo, auto_deploy=True)
    deploy(panel, aid)
    inside, go, start = threading.Event(), threading.Event(), type(engine).start

    def slow(self, *a, **k):
        if threading.current_thread().name == "reinicio":
            inside.set()
            go.wait(20)
        return start(self, *a, **k)
    monkeypatch.setattr(type(engine), "start", slow)
    t = threading.Thread(target=panel.restart_app, args=(admin, aid), name="reinicio")

    def begin():
        t.start()
        assert inside.wait(10)

    def finish():
        go.set()
        t.join(20)
    yield aid, begin, finish
    go.set()


def queued(panel):
    return panel.db.q("SELECT trigger,sha FROM deploy_queue")


def test_nothing_publishes_during_a_restart_and_commits_wait(panel, admin, repo, slow_restart):
    aid, begin, finish = slow_restart
    begin()
    with pytest.raises(PanelError, match="reiniciando"):
        panel.start_deploy("teste", aid)
    sha = repo.commit("chegou durante o reinício")
    assert panel.auto_deploy("github", aid, "webhook", sha, "novo") is None
    panel.queue_tick()                                   # ocupada: continua na fila, sem virar falha
    assert queued(panel) == [{"trigger": "webhook", "sha": sha}]
    finish()
    panel.queue_tick()
    assert panel.wait_idle(30) and not queued(panel)
    assert panel.deployment_view(panel.get_app(aid)["current_deployment_id"])["commit_sha"] == sha


def test_approval_during_a_restart_waits_for_it(panel, admin, repo, slow_restart):
    aid, begin, finish = slow_restart
    panel.update_app(admin, aid, {"require_approval": True})
    repo.commit("precisa de aprovação")
    did = panel.start_deploy("teste", aid)
    wait_until(lambda: panel.db.one("SELECT approval FROM deployments WHERE id=?", (did,))["approval"] == "pending")
    begin()
    panel.approve_deployment(admin, did)
    wait_until(lambda: "esperando o reinício" in panel.db.one("SELECT log FROM stages WHERE deployment_id=? AND name='approval'", (did,))["log"], seconds=20)
    finish()
    assert panel.wait_idle(30) and panel.deployment_view(did)["status"] == "success"


@pytest.mark.parametrize("busy", ["_running", "_restarting"])
def test_taken_at_the_same_instant_stays_in_the_queue(panel, admin, repo, monkeypatch, busy):
    aid = new_app(panel, admin, repo)
    deploy(panel, aid)
    sha = repo.commit("na fila")
    panel._enqueue(panel.get_app(aid), trigger="poll", actor="github", sha=sha)
    start = panel._start_queued

    def taken(row):
        getattr(panel, busy).add(aid)                    # entre a conferência da fila e o começo
        try:
            return start(row)
        finally:
            getattr(panel, busy).discard(aid)
    monkeypatch.setattr(panel, "_start_queued", taken)
    panel.queue_tick()
    assert queued(panel) == [{"trigger": "poll", "sha": sha}]


@pytest.mark.parametrize("chosen", [True, False])
def test_publish_now_keeps_the_commit_that_arrived_meanwhile(panel, admin, repo, monkeypatch, chosen):
    aid = new_app(panel, admin, repo)
    deploy(panel, aid)
    sha = repo.commit("escolhido")
    panel._enqueue(panel.get_app(aid), trigger="manual", actor="ana", sha=sha if chosen else "")
    start, later = panel._start_queued, []

    def meanwhile(row):
        did = start(row)
        later.append(repo.commit("chegou no meio"))
        panel.auto_deploy("github", aid, "webhook", later[0], "novo")
        return did
    monkeypatch.setattr(panel, "_start_queued", meanwhile)
    panel.queue_now(admin, aid)
    assert queued(panel) == [{"trigger": "webhook", "sha": later[0]}]
    assert panel.wait_idle(30)


def test_old_passwords_still_work_and_get_the_new_format(panel):
    salt = bytes(16)
    old = f"pbkdf2${salt.hex()}${hashlib.pbkdf2_hmac('sha256', ADMIN_PW.encode(), salt, 200_000).hex()}"
    panel.db.x("UPDATE users SET pass_hash=? WHERE username='admin'", (old,))
    with pytest.raises(PanelError):
        panel.login("admin", "errada-mesmo-1")
    assert panel.db.one("SELECT pass_hash FROM users WHERE username='admin'")["pass_hash"] == old
    panel.login("admin", ADMIN_PW)
    new = panel.db.one("SELECT pass_hash FROM users WHERE username='admin'")["pass_hash"]
    assert new.startswith("pbkdf2$600000$") and security.verify_password(ADMIN_PW, new) and not security.needs_rehash(new)
    panel.login("admin", ADMIN_PW)


def test_mesmo_commit_nao_publica_duas_vezes(panel, admin, repo):
    aid = new_app(panel, admin, repo, auto_deploy=True)
    deploy(panel, aid)
    panel.poll_once()
    sha = repo.commit("novo")
    body = json.dumps({"ref": "refs/heads/main", "after": sha}).encode()
    sig = "sha256=" + hmac.new(panel.get_app(aid)["webhook_secret"].encode(), body, hashlib.sha256).hexdigest()
    send = lambda: panel.webhook(aid, {"X-GitHub-Event": "push", "X-Hub-Signature-256": sig}, body)
    send()
    panel.poll_once()                       # sem esperar o webhook baixar o código
    assert send()["msg"].startswith("este commit já tinha chegado")
    for _ in range(3):
        assert panel.wait_idle(30)
        panel.queue_tick()
    assert [d["commit_sha"] for d in panel.db.q("SELECT commit_sha FROM deployments WHERE app_id=? AND trigger<>'manual'", (aid,))] == [sha]


def test_commit_na_fila_que_ja_saiu_nao_publica_de_novo(panel, admin, repo):
    aid = new_app(panel, admin, repo, auto_deploy=True)
    deploy(panel, aid)
    sha = panel.db.one("SELECT commit_sha FROM deployments WHERE app_id=?", (aid,))["commit_sha"]
    panel._enqueue(panel.get_app(aid), trigger="webhook", actor="github", seen=sha)
    panel.queue_tick()
    assert panel.wait_idle(30) and panel.queued_at(aid) is None
    assert len(panel.db.q("SELECT 1 FROM deployments WHERE app_id=?", (aid,))) == 1
