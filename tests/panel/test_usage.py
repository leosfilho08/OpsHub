"""Consumo × limites por aplicação, recomendações e cache de build em registry próprio."""
import time

import pytest

from helpers import new_app
from panel.service import PanelError
from panel.usage import mem_mb


def feed(panel, app, hours, cpu, mem, per_hour=240, peak_mem=None):
    now = time.time()
    for i in range(hours):
        h = int((now - i * 3600) // 3600)
        panel.db.x("INSERT OR REPLACE INTO usage_hourly(hour,app_id,n,up_n,cpu_sum,mem_sum) VALUES(?,?,?,?,?,?)", (h, app, per_hour, per_hour, cpu * per_hour, mem * per_hour))
    panel.db.x("INSERT INTO samples(ts,app_id,cpu,mem_mb,healthy,latency_ms,up,total) VALUES(?,?,?,?,1,10,1,1)", (now - 60, app, cpu, peak_mem or mem))


def test_mem_parsing():
    assert mem_mb("512m") == 512 and mem_mb("2g") == 2048 and mem_mb("1024k") == 1 and mem_mb("lixo") is None


def test_no_data_yet(panel, admin, repo):
    app = new_app(panel, admin, repo)
    u = panel.app_usage(app)
    assert not u["has_data"] and u["tips"][0]["level"] == "info"


def test_memory_near_limit_warns(panel, admin, repo):
    app = new_app(panel, admin, repo)
    feed(panel, app, 48, cpu=20, mem=400, peak_mem=490)
    u = panel.app_usage(app, 7)
    assert u["has_data"] and u["cpu"]["avg_pct"] == 20 and u["memory"]["peak_mb"] == 490
    assert any(t["level"] == "warn" and "memória" in t["text"] for t in u["tips"])
    assert panel.usage_overview()["apps"][0]["warn"] is True


def test_oversized_limit_gets_a_saving_tip_and_ok_case(panel, admin, repo):
    app = new_app(panel, admin, repo)
    panel.db.x("UPDATE apps SET memory='2g', cpus='2' WHERE id=?", (app,))
    feed(panel, app, 100, cpu=3, mem=60)
    tips = panel.app_usage(app, 7)["tips"]
    assert any("reduzir" in t["text"] for t in tips)
    panel.db.x("UPDATE apps SET memory='128m' WHERE id=?", (app,))
    assert panel.app_usage(app, 7)["tips"][0]["level"] in ("ok", "info", "warn")


def test_per_container_limits_with_replicas(panel, admin, repo):
    app = new_app(panel, admin, repo)
    panel.db.x("UPDATE apps SET replicas=2, memory='512m' WHERE id=?", (app,))
    feed(panel, app, 24, cpu=10, mem=500, peak_mem=600)      # soma das 2 réplicas: 300 MB cada, abaixo do limite
    assert not any(t["level"] == "warn" for t in panel.app_usage(app, 1)["tips"])


def test_cost_uses_client_prices(panel, admin, repo):
    app = new_app(panel, admin, repo)
    cid = panel.db.x("INSERT INTO clients(name,slug,status_token,price_cpu_h,price_gb_h,created_at) VALUES('C','c-cliente','t',2.0,1.0,?)", (time.time(),))
    panel.db.x("UPDATE apps SET client_id=? WHERE id=?", (cid, app))
    feed(panel, app, 10, cpu=100, mem=1024)
    c = panel.app_usage(app, 1)["cost"]
    assert c["cpu"] == 20.0 and c["memory"] == 10.0


def test_days_are_clamped_and_unknown_app(panel, admin, repo):
    app = new_app(panel, admin, repo)
    assert panel.app_usage(app, 99999)["days"] == 90
    assert panel.app_usage(app, 0)["days"] == 7
    with pytest.raises(PanelError):
        panel.app_usage(9999)


# ------------------------------------------------------------------ cache de build
def test_build_cache_setting_validation_and_admin_only(panel, admin):
    assert panel.build_cache_set(admin, {"ref": "127.0.0.1:5000/cache"})["ref"] == "127.0.0.1:5000/cache"
    for bad in ("https://x/y", "x y", "a/../b", "-x:5000/c", "x:5000/C$", ";rm -rf"):
        with pytest.raises(PanelError):
            panel.build_cache_set(admin, {"ref": bad})
    panel.create_user(admin, "dev1", "Dev-Senha-12345", "dev", "")
    dev = panel.db.one("SELECT * FROM users WHERE username='dev1'")
    with pytest.raises(PanelError):
        panel.build_cache_set(dev, {"ref": "x:5000/c"})
    assert panel.build_cache_set(admin, {"ref": ""})["ref"] == ""


def test_pipeline_uses_and_publishes_cache(panel, admin, repo, engine):
    app = new_app(panel, admin, repo)
    panel.build_cache_set(admin, {"ref": "127.0.0.1:5000/cache"})
    did = panel.start_deploy("test", app, "manual")
    panel.wait_idle(60)
    assert panel.db.one("SELECT status FROM deployments WHERE id=?", (did,))["status"] == "success"
    assert ("cache_from", "127.0.0.1:5000/cache/demo-app:buildcache") in engine.history
    assert ("cache_push", "127.0.0.1:5000/cache/demo-app:buildcache") in engine.history


def test_cache_push_failure_does_not_fail_deploy(panel, admin, repo, engine):
    app = new_app(panel, admin, repo)
    panel.build_cache_set(admin, {"ref": "127.0.0.1:5000/cache"})
    engine.shared["cache_push_fail"] = True
    did = panel.start_deploy("test", app, "manual")
    panel.wait_idle(60)
    assert panel.db.one("SELECT status FROM deployments WHERE id=?", (did,))["status"] == "success"
    log = " ".join(s["log"] or "" for s in panel.db.q("SELECT log FROM stages WHERE deployment_id=?", (did,)))
    assert "não foi possível publicar o cache" in log


def test_no_cache_when_disabled(panel, admin, repo, engine):
    app = new_app(panel, admin, repo)
    panel.start_deploy("test", app, "manual")
    panel.wait_idle(60)
    assert not [h for h in engine.history if h[0] in ("cache_from", "cache_push")]
