"""Avisos de uso por aplicação: memória, processador e resposta lenta."""
import pytest
from helpers import deploy, new_app

from panel.errors import PanelError


@pytest.fixture
def app(panel, admin, repo):
    aid = new_app(panel, admin, repo, replicas=2, memory="500m", cpus="2")
    deploy(panel, aid)
    return aid


def feed(panel, aid, mem=100.0, cpu=10.0, ms=50, minutes=5, now=10_000.0, worst=None):
    """Cinco minutos de coletas, uma a cada 30 segundos, e a avaliação no fim."""
    a = panel.get_app(aid)
    act = panel.placements(a, persist=False)[0]
    panel.db.x("DELETE FROM samples")
    panel.db.x("DELETE FROM ctr_samples")
    for i in range(int(minutes * 2)):
        ts = now - i * 30
        panel.db.x("INSERT INTO samples(ts,app_id,cpu,mem_mb,healthy,latency_ms) VALUES(?,?,?,?,1,?)", (ts, aid, cpu, mem, ms))
        for n, pl in enumerate(act):
            m = worst if worst and n else mem
            panel.db.x("INSERT INTO ctr_samples(ts,kind,ref_id,name,server,cpu,mem_mb,up) VALUES(?,'app',?,?,'local',?,?,1)", (ts, aid, pl["name"], cpu, m))
    panel.usage_alerts(a, act, now)
    return {x["key"].split(":")[0].rsplit(".")[-1]: x for x in panel.alerts()["active"]}


def test_each_limit_warns_after_five_minutes_and_closes_alone(panel, app):
    assert not feed(panel, app)
    assert not feed(panel, app, mem=480, cpu=195, ms=1500, minutes=2)          # um pico não avisa
    got = feed(panel, app, mem=480, cpu=195, ms=1500)
    assert set(got) == {"mem", "cpu", "ms"}
    assert "480 MB de 500 MB (96%)" in got["mem"]["detail"] and "98% do processador" in got["cpu"]["detail"] and "1500 ms" in got["ms"]["detail"]
    assert got["mem"]["title"] == "demo-app: memória perto do limite"
    assert set(feed(panel, app, mem=451, cpu=10, ms=10)) == {"mem"}            # ainda acima: continua aberto
    assert not feed(panel, app)


def test_one_full_copy_is_enough(panel, app):
    got = feed(panel, app, mem=50, worst=490)
    assert set(got) == {"mem"} and got["mem"]["detail"].startswith("tb-demo-app-r1 usa 490 MB")


def test_limits_general_own_and_off(panel, admin, app):
    panel.set_thresholds(admin, {"alert_app_mem": 50, "alert_app_ms": 0})
    assert set(feed(panel, app, mem=260, ms=1500)) == {"mem"}
    panel.set_app_alert_limits(admin, app, {"mem": 0, "ms": "200", "cpu": ""})
    assert panel.app_usage(app)["alerts"] == {"own": {"mem": 0, "ms": 200}, "general": {"mem": 50, "cpu": 90, "ms": 0}}
    assert set(feed(panel, app, mem=499, ms=250)) == {"ms"}
    panel.set_app_alert_limits(admin, app, {})
    assert set(feed(panel, app, mem=260, ms=250)) == {"mem"}
    for bad in ({"mem": "x"}, {"mem": 5}, {"ms": 5000}):
        with pytest.raises(PanelError):
            panel.set_app_alert_limits(admin, app, bad)
    with pytest.raises(PanelError):
        panel.set_thresholds(admin, {"alert_app_ms": 20, "alert_app_mem": 80})
    assert panel.thresholds()["alert_app_mem"] == 50                            # um valor errado não grava os outros


def test_real_collection_feeds_the_warnings_and_removing_the_app_closes_them(panel, admin, app, monkeypatch):
    monkeypatch.setattr(panel.engine, "stats", lambda: {n: (1.0, 490.0) for n in panel.engine.containers})
    clock = [1_000_000.0]
    monkeypatch.setattr("panel.background.time.time", lambda: clock[0])
    for _ in range(8):
        clock[0] += 40
        panel.sample_once()
    assert [x["key"] for x in panel.alerts()["active"] if x["key"] != "host.disk"] == [f"app.usage.mem:{app}"]
    panel.delete_app(admin, app)
    assert not [x for x in panel.alerts()["active"] if x["key"] != "host.disk"]
