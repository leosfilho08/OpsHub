"""Duas pessoas ao mesmo tempo: uma resposta por aprovação, e nenhuma tela antiga grava por cima do que outra pessoa mudou."""
import threading

import pytest

from panel.errors import PanelError

from helpers import deploy, new_app, wait_until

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
