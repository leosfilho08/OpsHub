"""A fila de publicações por memória livre, a saúde em paralelo, o limite do release e o histórico menor."""
import threading
import time

from helpers import deploy, new_app
from panel import background, workqueue
from panel.service import Panel
from panel.workqueue import Postponed, WorkQueue


def until(check, seconds=10):
    end = time.time() + seconds
    while time.time() < end:
        if check():
            return True
        time.sleep(0.02)
    return False


def test_only_what_fits_runs_together_and_in_order(monkeypatch):
    monkeypatch.setattr(workqueue, "LOOK_SECONDS", 0.02)
    memory, done, order, told = [(3000, 4000)], threading.Event(), [], []
    q = WorkQueue(1024, threading.Event(), lambda: memory[0])

    def work(i):
        with q.turn(i, lambda why: told.append((i, why))):
            order.append(i)
            done.wait(10)
    ts = []
    for i in range(4):
        ts.append(threading.Thread(target=work, args=(i,)))
        ts[-1].start()
        assert until(lambda n=i: n in order or n in q._line)
    assert until(lambda: len(told) == 2) and order == [0, 1]          # 3000 - 512 de sobra: dois de 1024
    assert "memória livre" in told[0][1]
    memory[0] = (9000, 10000)
    assert until(lambda: len(order) == 4) and order == [0, 1, 2, 3]
    done.set()
    [t.join(10) for t in ts]
    assert not q._line and not q._working


def test_the_first_always_goes_and_zero_or_unknown_memory_turns_it_off():
    stop, none = threading.Event(), lambda why: (_ for _ in ()).throw(AssertionError(why))
    q = WorkQueue(1024, stop, lambda: (10, 1000))
    with q.turn(1, none):
        pass
    for q in (WorkQueue(0, stop, lambda: (10, 1000)), WorkQueue(1024, stop, lambda: None)):
        with q.turn(1, none), q.turn(2, none):
            pass


def test_a_deploy_waits_shows_why_and_then_publishes(panel, admin, repo, monkeypatch):
    monkeypatch.setattr(workqueue, "LOOK_SECONDS", 0.05)
    aid = new_app(panel, admin, repo)
    panel.work.reader = lambda: (900, 4000)
    with panel.work.turn("outra", None):
        did = panel.start_deploy("admin", aid)
        assert until(lambda: panel.deployment_view(did)["note"])
        d = panel.deployment_view(did)
        assert d["status"] == "queued" and d["note"].startswith("Na fila para testar e construir: há 0.9 GB") and {s["name"]: s["status"] for s in d["stages"]}["build"] == "pending"
    assert panel.wait_idle(30)
    d = panel.deployment_view(did)
    assert d["status"] == "success" and not d["note"]


def test_who_waited_when_the_panel_closed_starts_over(panel, admin, repo, engine, monkeypatch):
    monkeypatch.setattr(workqueue, "LOOK_SECONDS", 0.05)
    aid = new_app(panel, admin, repo)
    panel.work.reader = lambda: (900, 4000)
    with panel.work.turn("outra", None):
        did = panel.start_deploy("admin", aid)
        assert until(lambda: panel.deployment_view(did)["note"])
        panel.stop_flag.set()
        assert panel.wait_idle(10) and panel.deployment_view(did)["status"] == "queued"
    p = Panel(panel.cfg, engine)
    p.health_timeout, p.settle_seconds = 4, 0
    p.recover_deploys(p.finish_interrupted())
    assert p.wait_idle(30)
    d = p.deployment_view(did)
    assert d["status"] == "success" and not d["note"] and len(p.deployments(aid)) == 1


def test_closing_leaves_the_line(monkeypatch):
    stop = threading.Event()
    stop.set()
    q = WorkQueue(1024, stop, lambda: (10, 1000))
    with q.turn(1, None):
        try:
            with q.turn(2, lambda why: None):
                raise AssertionError("não podia começar")
        except Postponed:
            pass
    assert not q._line and not q._working


def test_hung_apps_do_not_hold_the_others(panel, admin, repo, monkeypatch):
    ids = [new_app(panel, admin, repo, name=f"app{i}") for i in range(4)]
    for i in ids:
        deploy(panel, i)
    monkeypatch.setattr(panel, "_probe", lambda a, pl: (time.sleep(0.5), (0, 500.0))[1] if a["id"] != ids[0] else (200, 5.0))
    panel.db.x("DELETE FROM samples")
    t0 = time.time()
    panel.sample_once()
    assert time.time() - t0 < 1.4
    assert {r["app_id"]: r["up"] for r in panel.db.q("SELECT app_id, up FROM samples")} == {i: int(i == ids[0]) for i in ids}


def test_release_and_scheduled_commands_have_a_memory_limit(panel, admin, repo, engine):
    aid = new_app(panel, admin, repo, release_command="echo migrar")
    deploy(panel, aid)
    assert engine.shared["release_memory"] == "2g"
    assert [panel.once_memory({"memory": m}) for m in ("512m", "4g", "3000m", "")] == ["2g", "4g", "3000m", "2g"]


def test_old_container_samples_leave_and_the_file_shrinks(panel, monkeypatch):
    monkeypatch.setattr(background, "DELETE_ROWS", 500)
    now = time.time()
    panel.db.many("INSERT INTO ctr_samples(ts,kind,ref_id,name,server,cpu,mem_mb,up) VALUES(?,'app',1,'x','local',1,1,1)", [(now - 2 * 86400,)] * 1700 + [(now - 60,)] * 3)
    panel._housekeeping(now)
    assert panel.db.one("SELECT COUNT(*) n FROM ctr_samples")["n"] == 3
    assert not panel.db.shrink()                                        # pouco espaço livre: não compensa
    monkeypatch.setattr("panel.db.SHRINK_FROM", 0)
    panel.db.x("CREATE TABLE peso(x)")
    panel.db.many("INSERT INTO peso VALUES(zeroblob(?))", [(100_000,)] * 60)
    panel.db.x("DROP TABLE peso")
    before = panel.db.one("SELECT page_count n FROM pragma_page_count()")["n"]
    assert panel.db.shrink() and panel.db.one("SELECT page_count n FROM pragma_page_count()")["n"] < before / 2


def test_monitoring_and_backups_ask_the_same_with_one_or_many_apps(panel, admin, repo):
    def count():
        seen = []
        panel._history = None
        panel.db.conn.set_trace_callback(seen.append)
        out = panel.monitoring_overview()
        panel.backup_overview()
        panel.db.conn.set_trace_callback(None)
        return len(seen), out
    now, few = time.time(), []
    for i in range(6):
        aid = new_app(panel, admin, repo, name=f"app{i}")
        panel.db.many("INSERT INTO samples(ts,app_id,cpu,mem_mb,healthy,latency_ms,up,total) VALUES(?,?,?,1,?,1,1,1)", [(now - 15 * k, aid, i, k % 2) for k in range(500 if i else 5)])
        few.append(count())
    assert few[0][0] == few[-1][0]
    apps = {a["name"]: a for a in few[-1][1]["apps"]}
    assert len(apps["app0"]["series"]) == 5 and 5 < len(apps["app3"]["series"]) <= 41
    assert apps["app3"]["cpu"] == 3 and apps["app3"]["uptime_24h"] == 50 and apps["app3"]["series"] == sorted(apps["app3"]["series"], key=lambda r: r["ts"])
