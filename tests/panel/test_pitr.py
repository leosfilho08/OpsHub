"""Voltar o PostgreSQL a um minuto exato: ligar, guardar, escolher o momento e trocar os dados (Docker simulado)."""
import time
from datetime import datetime
from pathlib import Path

import pytest

from helpers import wait_until
from panel import pitr
from panel.service import PanelError

DAY = 86400
BOX = "tb-db-loja"


def settle(p):
    wait_until(lambda: not any(j["running"] for j in p._pitr_jobs.values()), "o trabalho terminar")


def database(p, admin, name="loja", engine="postgres", **kw):
    return p.create_database(admin, name, engine, **kw)


@pytest.fixture
def kept(panel, admin, engine):
    """Um banco com histórico desde ontem e três mudanças hoje."""
    panel.pitr_poll = 0.01
    did, now = database(panel, admin), time.time()
    panel.pitr_set(admin, did, {"days": 7})
    settle(panel)
    engine.shared["pitr"]["tb-minuto-loja"] = {"bases": [int(now - DAY)], "changes": [(now - DAY, "vazio")]}
    for minutes, data in ((30, "pedido 1"), (20, "pedidos 1 e 2"), (10, "apagou tudo")):
        engine.write_db(BOX, data, now - minutes * 60)
    panel.kept_id, panel.kept_now = did, now
    return panel


def moment(p, minutes):
    return datetime.fromtimestamp(p.kept_now - minutes * 60, p._tz()).isoformat(timespec="seconds")


# ------------------------------------------------------------------ ligar e desligar
def test_turning_on_recreates_the_container_with_the_same_data_and_limits(panel, admin, engine):
    did = database(panel, admin)
    engine.db_data[BOX] = "meus dados"
    engine.container_update(BOX, "2048m", 1.5, "always")
    before = dict(engine.dbs[BOX])
    view = panel.pitr_set(admin, did, {"days": 7})
    settle(panel)
    after = engine.dbs[BOX]
    assert after["volume"] == before["volume"] and after["env"] == before["env"] and after["port"] == before["port"] and engine.db_data[BOX] == "meus dados"
    assert "archive_mode=on" in after["cmd"] and after["extra"] == [("tb-minuto-loja", "/opsteira-historico")]
    assert engine.container_limits(BOX) == {"memory_mb": 2048, "cpus": 1.5, "restart": "always"}
    assert ("stop", BOX) in engine.history, "o banco precisa fechar com calma antes de o container sair"
    assert view["days"] == 7 and panel.pitr_view(admin, did)["since"]
    assert next(d for d in panel.databases(admin) if d["id"] == did)["pitr_days"] == 7
    panel.database_action(admin, did, "stop")
    engine.stop(BOX)
    panel.database_action(admin, did, "start")                                # container sumiu: volta com o histórico ligado
    assert engine.dbs[BOX]["extra"]


def test_turning_off_erases_the_history(kept, admin, engine):
    assert kept.pitr_set(admin, kept.kept_id, {"days": 0})["days"] == 0
    assert "tb-minuto-loja" not in engine.volumes and "tb-db-loja" in engine.volumes
    assert not engine.dbs[BOX]["extra"] and engine.dbs[BOX]["cmd"] is None


def test_a_database_that_refuses_the_option_comes_back_as_it_was(panel, admin, engine):
    did = database(panel, admin)
    engine.shared["refuse_command"] = "archive_mode=on"
    with pytest.raises(PanelError, match="voltou como estava: o PostgreSQL recusou"):
        panel.pitr_set(admin, did, {"days": 7})
    assert engine.dbs[BOX]["cmd"] is None and engine.status(BOX) == "running" and panel._db(did)["pitr_days"] == 0
    assert "tb-minuto-loja" not in engine.volumes


def test_who_can_and_which_databases(panel, admin):
    redis, pg = database(panel, admin, "cache", "redis"), database(panel, admin)
    with pytest.raises(PanelError, match="só o PostgreSQL"):
        panel.pitr_set(admin, redis, {"days": 7})
    for days in (5, "7", None, True):
        with pytest.raises(PanelError, match="escolha 3, 7"):
            panel.pitr_set(admin, pg, {"days": days})
    panel.create_user(admin, "dev1", "Dev-Senha-12345", "dev", "")
    dev = panel.db.one("SELECT * FROM users WHERE username='dev1'")
    assert panel.pitr_view(dev, pg)["days"] == 0
    for call in (panel.pitr_set, panel.pitr_back):
        with pytest.raises(PanelError):
            call(dev, pg, {"days": 7})
    with pytest.raises(PanelError, match="desligada"):
        panel.pitr_back(admin, pg, {"at": "2026-12-26T10:00"})
    panel.database_action(admin, pg, "stop")
    with pytest.raises(PanelError, match="inicie o banco"):
        panel.pitr_set(admin, pg, {"days": 7})


def test_history_follows_the_disk_chosen_for_the_data(panel, admin, disk, engine):
    did = database(panel, admin, storage_id=disk["id"])
    panel.pitr_set(admin, did, {"days": 3})
    settle(panel)
    folder = Path(disk["path"]) / "opsteira" / "minuto-loja"
    assert folder.is_dir() and engine.dbs[BOX]["extra"][0][0] == str(folder)
    panel.delete_database(admin, did, delete_data=True)
    assert not folder.exists()


# ------------------------------------------------------------------ voltar
def test_only_the_backup_of_that_minute(kept, admin, engine):
    kept.pitr_back(admin, kept.kept_id, {"at": moment(kept, 15)})
    settle(kept)
    job = kept.pitr_view(admin, kept.kept_id)["job"]
    assert not job["error"] and "está pronto" in job["done"]
    row = kept.backups("database", kept.kept_id)[0]
    assert row["trigger"] == "pitr" and "como estava em" in row["note"] and "última mudança às" in row["note"]
    import gzip
    assert b"pedidos 1 e 2" in gzip.open(kept.cfg.backups_dir / row["file"]).read()
    assert engine.db_data[BOX] == "apagou tudo" and not engine.trials
    assert kept.backup_overview()["databases"][0]["last"] is None and kept._last_backup("database", kept.kept_id) is None, "um momento do passado não é o último backup"


def test_the_database_goes_back_and_can_be_undone(kept, admin, engine):
    with pytest.raises(PanelError, match="informe o nome"):
        kept.pitr_back(admin, kept.kept_id, {"at": moment(kept, 25), "restore": True})
    kept.pitr_back(admin, kept.kept_id, {"at": moment(kept, 25), "restore": True, "confirm": "loja"})
    settle(kept)
    assert "voltou para" in kept.pitr_view(admin, kept.kept_id)["job"]["done"]
    assert engine.db_data[BOX].strip() == "pedido 1"
    safety = next(b for b in kept.backups("database", kept.kept_id) if b["trigger"] == "pre-restore")
    kept.restore_backup(admin, safety["id"], "loja")
    assert engine.db_data[BOX].strip() == "apagou tudo"


def test_a_minute_after_the_last_change_is_the_last_state(kept, admin, engine):
    kept.pitr_back(admin, kept.kept_id, {"at": moment(kept, 1), "restore": True, "confirm": "loja"})
    settle(kept)
    assert not kept._pitr_jobs[kept.kept_id]["error"] and engine.db_data[BOX].strip() == "apagou tudo"


def test_moments_that_do_not_exist(kept, admin, engine):
    for at, why in ((moment(kept, 3 * 1440), "começa em"), (moment(kept, -5), "ainda não chegou"), ("ontem", "a data e a hora"), (None, "a data e a hora")):
        with pytest.raises(PanelError, match=why):
            kept.pitr_back(admin, kept.kept_id, {"at": at})
    engine.shared["cluster_bytes"] = 10 ** 16
    with pytest.raises(PanelError, match="falta espaço"):
        kept.pitr_back(admin, kept.kept_id, {"at": moment(kept, 15)})


def test_typed_time_uses_the_clock_of_the_panel(kept, admin):
    kept.set_timezone(admin, "America/Sao_Paulo")
    assert kept._pitr_moment("2026-12-26T10:00:00") == datetime.fromisoformat("2026-12-26T13:00:00+00:00").timestamp()


def test_failure_leaves_the_database_alone_and_says_why(kept, admin, engine):
    engine.shared["fail_replay"] = True
    kept.pitr_back(admin, kept.kept_id, {"at": moment(kept, 15), "restore": True, "confirm": "loja"})
    settle(kept)
    assert kept._pitr_jobs[kept.kept_id]["error"] == "o banco de ensaio parou: invalid checkpoint record"
    assert engine.db_data[BOX] == "apagou tudo" and not engine.trials and not kept.backups("database", kept.kept_id)


def test_one_job_at_a_time(kept, admin):
    kept._pitr_jobs[kept.kept_id] = {"running": True}
    for call, body in ((kept.pitr_back, {"at": moment(kept, 15)}), (kept.pitr_set, {"days": 3})):
        with pytest.raises(PanelError, match="em andamento"):
            call(admin, kept.kept_id, body)
    with pytest.raises(PanelError, match="espere terminar"):
        kept.delete_database(admin, kept.kept_id)
    kept.restore_test_tick()
    assert not kept._restore_cleaned, "a limpeza dos bancos de ensaio espera a volta terminar"


# ------------------------------------------------------------------ rotina
def test_full_copies_are_renewed_and_old_ones_leave(kept, engine, admin):
    history = engine.shared["pitr"]["tb-minuto-loja"]
    kept.pitr_tick()
    assert not kept._pitr_jobs[kept.kept_id]["running"] and len(history["bases"]) == 1, "7 dias: uma cópia completa a cada 2"
    now = int(time.time())
    history["bases"] = [now - d * DAY for d in (12, 10, 8, 6, 4, 2)]
    kept.pitr_tick()
    settle(kept)
    assert [round((now - b) / DAY) for b in sorted(history["bases"])] == [8, 6, 4, 2, 0], "a de 8 dias ainda é a base de quem volta 7"
    kept.pitr_set(admin, kept.kept_id, {"days": 3})
    assert [round((now - b) / DAY) for b in sorted(history["bases"])] == [4, 2, 0]


def test_warns_when_the_history_stops(kept, engine):
    now = int(time.time())
    engine.shared["pitr_health"] = (now - 60, now - 5)
    kept.pitr_tick()
    assert not kept.alerts()["active"], "um tropeço de minutos ainda não é problema"
    kept.db.x("UPDATE databases SET created_at=0")
    engine.shared["pitr_health"] = (now - 3600, now - 5)
    kept.pitr_tick()
    active = kept.alerts()["active"]
    assert [a["title"] for a in active] == ["O histórico de loja parou de ser guardado"] and active[0]["severity"] == "critical"
    engine.shared["pitr_health"] = (now, now - 5)
    kept.pitr_tick()
    assert not kept.alerts()["active"]


def test_full_copy_that_fails_warns_and_waits_an_hour(kept, engine, admin):
    engine.shared["pitr"]["tb-minuto-loja"]["bases"], engine.shared["fail_base"] = [], True
    kept.pitr_tick()
    settle(kept)
    job = kept._pitr_jobs[kept.kept_id]
    assert "no space left" in job["error"] and kept.alerts()["active"]
    engine.shared["fail_base"] = False
    kept.pitr_tick()
    assert kept._pitr_jobs[kept.kept_id] is job
    job["at"] -= pitr.RETRY + 1
    kept.pitr_tick()
    settle(kept)
    assert not kept.alerts()["active"] and kept.pitr_view(admin, kept.kept_id)["since"]


def test_removing_the_database_closes_its_warnings(kept, admin):
    kept.set_alert(f"pitr.wal:{kept.kept_id}", True, "critical", "x", "y")
    kept.delete_database(admin, kept.kept_id)
    assert not kept.alerts()["active"] and kept.kept_id not in kept._pitr_jobs
