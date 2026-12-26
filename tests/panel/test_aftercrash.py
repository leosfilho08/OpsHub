"""O painel caiu no meio de uma publicação: ao abrir, ela vira falha com o motivo e a versão anterior volta (panel/aftercrash.py)."""
import time

import pytest

from helpers import deploy, new_app
from panel.service import Panel


@pytest.fixture
def reopen(panel, engine):
    """O painel como ele volta depois da queda: outro processo, o mesmo banco e os mesmos containers."""
    def go():
        p = Panel(panel.cfg, engine)
        p.health_timeout, p.settle_seconds = 4, 0
        p.recover_deploys(p.finish_interrupted())
        return p
    return go


def interrupted(panel, aid, stage, status="running", approval=""):
    """Uma publicação que estava na etapa `stage` quando o painel caiu."""
    a = panel.get_app(aid)
    did = panel._new_deployment(a, "manual", "ana", panel._stages_for(a), sha="b" * 40)
    ord_ = panel.db.one("SELECT ord FROM stages WHERE deployment_id=? AND name=?", (did, stage))["ord"]
    panel.db.x("UPDATE stages SET status='success' WHERE deployment_id=? AND ord<?", (did, ord_))
    panel.db.x("UPDATE stages SET status='running' WHERE deployment_id=? AND ord=?", (did, ord_))
    panel.db.x("UPDATE deployments SET status=?, approval=?, started_at=? WHERE id=?", (status, approval, time.time() - 60, did))
    return did


def test_before_touching_production_nothing_is_recreated(panel, admin, repo, engine, reopen):
    aid = new_app(panel, admin, repo)
    good = deploy(panel, aid)
    did, before = interrupted(panel, aid, "build"), dict(engine.containers)
    p = reopen()
    d = p.deployment_view(did)
    assert d["status"] == "failed" and "o painel parou no meio" in d["note"] and "a produção não foi alterada" in d["note"] and d["finished_at"]
    assert {s["name"]: s["status"] for s in d["stages"]}["build"] == "failed" and not {"running", "pending"} & {s["status"] for s in d["stages"]}
    assert engine.containers == before and p.get_app(aid)["current_deployment_id"] == good["id"]
    assert not p._running and deploy(p, aid)["status"] == "success"


def test_replaced_or_missing_copies_go_back_and_the_others_stay(panel, admin, repo, engine, reopen, monkeypatch):
    aid = new_app(panel, admin, repo, replicas=3)
    good = deploy(panel, aid)
    names = [pl["name"] for pl in panel.placements(panel.get_app(aid))[0]]
    did = interrupted(panel, aid, "deploy")
    image = panel.db.one("SELECT image FROM deployments WHERE id=?", (good["id"],))["image"]
    engine.stop(names[0])                                         # caiu entre tirar a antiga e subir a nova
    engine.containers[names[1]]["image"] = "tb/demo-app:nova"     # já tinha sido trocada
    started, start = [], engine.start
    monkeypatch.setattr(engine, "start", lambda name, *a, **k: (started.append(name), start(name, *a, **k))[1])
    d = reopen().deployment_view(did)
    assert started == names[:2] and all(engine.inspect_runtime(n)["image"] == image for n in names)
    assert d["status"] == "failed" and f"rollback automático para a publicação #{good['id']} (2/2 réplicas ok)" in d["note"]


def test_leftover_candidate_is_removed_and_a_waiting_approval_expires(panel, admin, repo, engine, reopen):
    aid = new_app(panel, admin, repo, require_approval=True)
    slug = panel.get_app(aid)["slug"]
    did = interrupted(panel, aid, "approval", "waiting", "pending")
    engine.start(f"tb-{slug}-cand", "x", {}, 0, 0)
    p = reopen()
    assert engine.status(f"tb-{slug}-cand") == "absent"
    assert p.deployment_view(did)["approval"] == "expired"
    with pytest.raises(p.Error, match="não está aguardando"):
        p.approve_deployment(admin, did)


def test_waits_for_docker_and_nobody_publishes_meanwhile(panel, admin, repo, engine, monkeypatch):
    aid = new_app(panel, admin, repo)
    did = interrupted(panel, aid, "build")
    p = Panel(panel.cfg, engine)
    monkeypatch.setattr("panel.aftercrash.DOCKER_RETRY", 0.01)
    answers = iter([(False, "desligado"), (True, "29")])
    monkeypatch.setattr(engine, "available", lambda: next(answers, (True, "29")))
    rows = p.finish_interrupted()
    with pytest.raises(p.Error, match="em andamento"):
        p.start_deploy("ana", aid)
    p.recover_deploys(rows)
    assert p.deployment_view(did)["status"] == "failed" and not p._running


def test_a_problem_in_one_application_does_not_hold_the_others(panel, admin, repo, engine, monkeypatch):
    ids = [new_app(panel, admin, repo, name=n) for n in ("loja", "blog")]
    dids = [interrupted(panel, i, "build") for i in ids]
    p = Panel(panel.cfg, engine)
    real = p._recover_deploy
    monkeypatch.setattr(p, "_recover_deploy", lambda did: real(did) if did != dids[0] else 1 / 0)
    p.recover_deploys(p.finish_interrupted())
    assert "confira se a aplicação está no ar" in p.deployment_view(dids[0])["note"] and p.deployment_view(dids[1])["status"] == "failed" and not p._running


def test_other_records_are_closed_and_a_terminal_command_closes_nothing(panel, admin, repo, engine, reopen):
    aid = new_app(panel, admin, repo)
    old = time.time() - 60
    did = interrupted(panel, aid, "build")
    panel.db.x("INSERT INTO cron_runs(app_id,trigger,status,started_at) VALUES(?,'schedule','running',?)", (aid, old))
    panel.db.x("INSERT INTO infra_runs(workspace_id,action,status,started_at) VALUES(1,'plan','running',?)", (old,))
    panel.db.x("INSERT INTO backups(kind,file,status,created_at) VALUES('panel','x.gz','running',?)", (old,))
    Panel(panel.cfg, engine)                                     # `python -m panel doctor` com o painel no ar
    assert panel.deployment_view(did)["status"] == "running"
    p = reopen()
    assert [p.db.one(f"SELECT status FROM {t}")["status"] for t in ("cron_runs", "infra_runs", "backups")] == ["failed"] * 3
