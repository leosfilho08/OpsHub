"""Visão geral: a situação de cada número e a publicação mostrada etapa por etapa."""
from helpers import deploy, new_app


def test_the_timeline_shows_what_matters_most_and_the_numbers_say_how_things_are(panel, admin, repo, engine):
    assert panel.overview(admin)["focus"] is None and panel.overview(admin)["host"] is None
    good, bad = new_app(panel, admin, repo), new_app(panel, admin, repo, name="outra")
    deploy(panel, good)
    first = panel.overview(admin)["focus"]
    assert first["app_id"] == good and first["live_sha"] == first["commit_sha"] and first["stages"][0]["label"] == "Código" and all(s["finished_at"] for s in first["stages"] if s["status"] == "success")
    broken = panel.db.x("INSERT INTO deployments(app_id,status,trigger,started_at,finished_at) VALUES(?,'failed','manual',strftime('%s','now'),strftime('%s','now'))", (bad,))
    deploy(panel, good)                 # mais nova que a falha, mas a falha é que pede atenção
    panel.sample_once()
    ov = panel.overview(admin)
    assert ov["focus"]["id"] == broken and ov["focus"]["app"] == "outra" and ov["focus"]["live_sha"] is None
    assert {k: ov["host"][k]["limit"] for k in ("cpu", "mem", "disk")} == {"cpu": 90, "mem": 90, "disk": 85} and all(0 <= ov["host"][k]["pct"] <= 100 for k in ("cpu", "mem", "disk"))
    assert ov["dora"]["deploys_30d"] == 3 and 0 <= ov["dora"]["warnings_30d"] <= ov["dora"]["success_30d"] == 2


def test_databases_say_how_many_run_and_how_many_have_a_late_backup(panel, admin, engine):
    first, second = panel.create_database(admin, "loja", "postgres"), panel.create_database(admin, "blog", "postgres")
    assert panel.overview(admin)["databases_state"] == {"up": 0, "down": 0, "late": 0}, "sem leitura ainda não está parado"
    panel.sample_once()
    panel.db.x("INSERT INTO ctr_samples(kind,ref_id,ts,up) VALUES('db',?,9999999999,0)", (first,))
    panel.db.x("UPDATE databases SET last_backup_at=1 WHERE id=?", (second,))
    assert panel.overview(admin)["databases_state"] == {"up": 1, "down": 1, "late": 1}


def test_an_organization_sees_neither_the_server_nor_the_databases_of_the_platform(panel, admin, repo, engine):
    deploy(panel, new_app(panel, admin, repo))
    panel.sample_once()
    ov = panel.overview({**admin, "role": "viewer", "client_id": 999})
    assert ov["host"] is None and ov["databases_state"] is None and ov["focus"] is None and ov["apps"] == []
