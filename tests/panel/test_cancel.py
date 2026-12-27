"""Cancelar uma publicação em andamento: o que está rodando para na hora e a versão no ar continua."""
import subprocess
import sys
import threading
import time

import pytest

from helpers import deploy, new_app, wait_until
from panel import halt
from panel.errors import PanelError


def status(panel, did):
    d = panel.deployment_view(did)
    return d["status"], d["note"], {s["name"]: s["status"] for s in d["stages"]}


def test_a_running_command_dies_with_its_children_and_cleanup_still_works():
    stop, out = halt.Stop(), []

    def work():
        with halt.bound(stop):
            try:
                halt.run(["sh", "-c", "sleep 60 & sleep 60"], capture_output=True)
            except halt.Cancelled as e:
                out.append(str(e))
                out.append(halt.run(["echo", "limpeza"], capture_output=True, text=True).stdout)
    t = threading.Thread(target=work)
    t.start()
    wait_until(lambda: stop._proc, "o comando")
    start = time.time()
    stop.ask("ana")
    t.join(4)
    assert out == ["ana", "limpeza\n"] and time.time() - start < 3


def test_a_firm_step_finishes_and_waiting_is_cut():
    stop, seen = halt.Stop(), []

    def work():
        with halt.bound(stop):
            with stop.firm():
                seen.append(halt.run([sys.executable, "-c", "import time; time.sleep(.6); print('inteiro')"], capture_output=True, text=True).stdout)
            try:
                halt.sleep(60)
            except halt.Cancelled:
                seen.append("parou")
    t = threading.Thread(target=work)
    t.start()
    wait_until(lambda: stop._proc, "o comando")
    stop.ask("ana")
    t.join(8)
    assert seen == ["inteiro\n", "parou"]


def test_outside_a_deployment_it_is_plain_subprocess():
    with pytest.raises(subprocess.TimeoutExpired):
        halt.run(["sleep", "5"], timeout=0.1)
    with halt.bound(halt.Stop()), pytest.raises(subprocess.TimeoutExpired):
        halt.run(["sleep", "5"], timeout=0.1)


def test_cancel_during_the_build_keeps_what_is_live(panel, admin, repo, engine, monkeypatch):
    aid = new_app(panel, admin, repo)
    first = deploy(panel, aid)
    live = panel.get_app(aid)["current_deployment_id"]
    building = threading.Event()

    def build(*a, **k):
        building.set()
        halt.sleep(60)
        return True, ""
    monkeypatch.setattr(engine, "build", build)
    did = panel.start_deploy("admin", aid)
    assert building.wait(20)
    panel.deploy_cancel(admin, aid, did)
    assert panel.wait_idle(10)
    st, note, stages = status(panel, did)
    assert st == "cancelled" and note == "Cancelada por admin · a produção não foi alterada"
    assert stages["build"] == "cancelled" and stages["deploy"] == "skipped" and stages["test"] in ("success", "skipped")
    assert panel.get_app(aid)["current_deployment_id"] == live and first
    assert not panel._running and not panel._deploy_stops
    assert panel.db.one("SELECT 1 FROM audit WHERE action='deploy.cancelado'")
    assert not panel.db.one("SELECT 1 FROM audit WHERE action='deploy.falhou'")
    with pytest.raises(PanelError, match="já terminou"):
        panel.deploy_cancel(admin, aid, did)


def test_cancel_during_the_switch_brings_the_previous_version_back(panel, admin, repo, engine, monkeypatch):
    aid = new_app(panel, admin, repo)
    deploy(panel, aid)
    before = panel.get_app(aid)["current_deployment_id"]
    old = panel.deployment_view(before)["image"]
    did, real = [], engine.start

    def start(name, image, *a, **k):
        if did and image != old and not name.endswith("-cand"):
            panel.deploy_cancel(admin, aid, did[0])
        return real(name, image, *a, **k)
    monkeypatch.setattr(panel, "worker_grace", 0)
    monkeypatch.setattr(engine, "start", start)
    new = panel._spawn
    monkeypatch.setattr(panel, "_spawn", lambda d, *a, **k: (did.append(d), new(d, *a, **k))[1])
    panel.start_deploy("admin", aid)
    assert panel.wait_idle(30)
    st, note, stages = status(panel, did[0])
    assert st == "cancelled" and stages["deploy"] == "cancelled" and f"rollback automático para a publicação #{before} (1/1 réplicas ok)" in note
    assert panel.get_app(aid)["current_deployment_id"] == before


def test_cancel_while_in_line_or_waiting_for_approval(panel, admin, repo, monkeypatch):
    aid = new_app(panel, admin, repo, require_approval=True)
    panel.work.reader = lambda: (900, 4000)
    with panel.work.turn("outra", None):
        did = panel.start_deploy("admin", aid)
        wait_until(lambda: panel.deployment_view(did)["status"] == "queued" and panel.deployment_view(did)["note"], "a fila")
        panel.deploy_cancel(admin, aid, did)
        assert panel.wait_idle(10) and status(panel, did)[0] == "cancelled"
    did = panel.start_deploy("admin", aid)
    wait_until(lambda: panel.deployment_view(did)["approval"] == "pending", "a aprovação")
    panel.deploy_cancel(admin, aid, did)
    assert panel.wait_idle(10)
    assert status(panel, did)[0] == "cancelled" and panel.deployment_view(did)["approval"] == "expired"


def test_only_who_publishes_cancels_and_only_in_the_right_app(panel, admin, repo):
    aid = new_app(panel, admin, repo)
    did = deploy(panel, aid)
    did = did if isinstance(did, int) else panel.get_app(aid)["current_deployment_id"]
    with pytest.raises(PanelError, match="não encontrada|não encontrado"):
        panel.deploy_cancel(admin, aid, 9999)
    with pytest.raises(PanelError):
        panel.deploy_cancel({**admin, "role": "viewer"}, aid, did)
