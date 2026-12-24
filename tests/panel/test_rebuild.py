"""Restaurar em máquina limpa: o painel volta de um backup e recria bancos, volumes e aplicações no Docker novo."""
import shutil

import pytest
from fake_engine import FakeEngine
from helpers import ADMIN_PW, deploy, new_app

from panel.config import Config
from panel.rebuild import restore_panel_file
from panel.service import Panel, PanelError
from panel.vault import Vault, VaultError

VOL = "tb-vol-demo-app-uploads"


@pytest.fixture
def old(panel, admin, repo, engine):
    """Máquina antiga: um Postgres e uma aplicação com volume, com backups feitos."""
    did = panel.create_database(admin, "loja", "postgres")
    engine.db_data["tb-db-loja"] = "CLIENTES"
    aid = new_app(panel, admin, repo)
    panel.link_database(admin, aid, did)
    panel.set_volumes(admin, aid, [{"name": "uploads", "path": "/app/uploads"}])
    assert deploy(panel, aid)["status"] == "success"
    engine.volumes[VOL] = "FOTOS"
    panel.backup_database(admin, did)
    panel.backup_volumes(admin, aid)
    return {"db": did, "app": aid}


@pytest.fixture
def move(panel, engine, tmp_path):
    """Leva a pasta de dados para um Docker vazio e abre o painel lá."""
    engines = []

    def go(name="nova", copy=True):
        dst = tmp_path / name
        if copy:
            panel.db.conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
            shutil.copytree(panel.cfg.data_dir, dst)
        for c in list(engine.containers):      # a máquina antiga foi desligada
            engine.stop(c)
        eng = FakeEngine()
        engines.append(eng)
        p = Panel(Config(data_dir=dst, allow_local_repos=True, port_base=panel.cfg.port_base, temp_port_base=panel.cfg.temp_port_base, background=False), eng)
        p.health_timeout, p.rebuild_db_timeout = 4, 2
        return p, eng
    yield go
    for e in engines:
        e.shutdown()


def login(p):
    return p.auth(p.login("admin", ADMIN_PW)[0])


def test_nothing_missing_on_the_same_machine(panel, admin, old):
    assert panel.rebuild_plan() == []
    panel.rebuild_alert()
    assert not panel.db.one("SELECT 1 FROM alerts WHERE key='backup.rebuild'")


def test_rebuild_on_a_clean_machine(old, move):
    p, eng = move()
    assert [(i["kind"], i["name"]) for i in p.rebuild_plan()] == [("database", "loja"), ("volume", "demo-app-uploads"), ("app", "demo-app")]
    p.rebuild_alert()
    assert p.db.one("SELECT 1 FROM alerts WHERE key='backup.rebuild' AND resolved_at IS NULL")
    steps = p.rebuild_run("admin")
    assert [s["status"] for s in steps] == ["ok"] * 3, steps
    assert eng.db_data["tb-db-loja"] == "CLIENTES" and eng.volumes[VOL] == "FOTOS"
    assert eng.dbs["tb-db-loja"]["env"]["POSTGRES_PASSWORD"] == p.db.one("SELECT db_password FROM databases")["db_password"]
    assert eng.status("tb-demo-app") == "running"
    assert p.rebuild_plan() == [] and p.rebuild_run("admin") == []      # repetir não mexe em nada
    assert not p.db.one("SELECT 1 FROM alerts WHERE key='backup.rebuild' AND resolved_at IS NULL")


def test_existing_data_is_never_overwritten(old, move):
    p, eng = move()
    eng.volumes[VOL], eng.volumes["tb-db-loja"] = "MAIS NOVO", "disco antigo"
    steps = {s["kind"]: s for s in p.rebuild_run("admin")}
    assert "volume" not in steps and eng.volumes[VOL] == "MAIS NOVO"
    assert "disco" in steps["database"]["detail"] and "tb-db-loja" not in eng.db_data


def test_deploy_before_rebuild_is_refused(old, move):
    p, eng = move()
    with pytest.raises(PanelError) as e:
        p.start_deploy("admin", old["app"])
    assert e.value.status == 409 and "Reconstruir" in str(e.value) and VOL not in eng.volumes


def test_scheduled_backup_ignores_what_does_not_exist_here(old, move):
    p, eng = move()
    for k in ("volumes_last_backup", "panel_last_backup"):
        p.db.set_setting(k, "0")
    p.db.x("UPDATE databases SET last_backup_at=0")
    n = len(p.db.q("SELECT 1 FROM backups WHERE kind<>'panel'"))
    p.backup_tick()
    assert len(p.db.q("SELECT 1 FROM backups WHERE kind<>'panel'")) == n and VOL not in eng.volumes


def test_corrupted_backup_fails_cleanly_and_holds_the_app(old, move):
    p, eng = move()
    f = p.db.one("SELECT file FROM backups WHERE kind='volume'")["file"]
    (p.cfg.backups_dir / f).write_bytes(b"estragado")
    steps = {s["kind"]: s for s in p.rebuild_run("admin")}
    assert steps["volume"]["status"] == "failed" and "corrompido" in steps["volume"]["detail"]
    assert steps["app"]["status"] == "manual" and "uploads" in steps["app"]["detail"]
    assert VOL not in eng.volumes and "tb-demo-app" not in eng.containers


def test_failed_restore_can_be_repeated(old, move, monkeypatch):
    p, eng = move()
    good = eng.restore_from_file
    monkeypatch.setattr(eng, "restore_from_file", lambda *a, **k: (False, "sem espaço"))
    steps = {s["kind"]: s for s in p.rebuild_run("admin")}
    assert steps["database"]["status"] == "failed" and steps["app"]["status"] == "manual"
    assert eng.status("tb-db-loja") == "absent" and "tb-db-loja" not in eng.volumes      # nada de banco vazio com cara de pronto
    monkeypatch.setattr(eng, "restore_from_file", good)
    assert [s["status"] for s in p.rebuild_run("admin")] == ["ok", "ok"] and eng.db_data["tb-db-loja"] == "CLIENTES"


def test_wrong_master_key_is_explained(old, move):
    p, _ = move()
    p.db.conn.close()
    (p.cfg.data_dir / "master.key").write_text(Vault.generate_key() + "\n")
    with pytest.raises(VaultError, match="chave mestra"):
        move(copy=False)


def test_panel_file_backup_and_newer_files_in_the_folder(panel, admin, old, move, engine, tmp_path):
    row = panel.backup_panel_now(admin)
    engine.db_data["tb-db-loja"] = "CLIENTES NOVOS"
    newer = panel.backup_database(admin, old["db"])["file"]      # feito depois da cópia do painel: não está na lista dela
    dst = tmp_path / "nova"
    shutil.copytree(panel.cfg.backups_dir, dst / "backups")
    shutil.copy(panel.cfg.data_dir / "master.key", dst / "master.key")
    cfg = Config(data_dir=dst)
    assert restore_panel_file(cfg, dst / "backups" / row["file"]) is None
    p, eng = move(copy=False)
    login(p)
    assert all(s["status"] == "ok" for s in p.rebuild_run("admin"))
    assert eng.db_data["tb-db-loja"] == "CLIENTES NOVOS" and p.db.one("SELECT trigger FROM backups WHERE file=?", (newer,))
    assert p.db.one("SELECT status FROM backups WHERE file=?", (row["file"],))["status"] == "ok"      # a própria cópia do painel não fica "em andamento"


def test_restore_panel_file_refuses_garbage(tmp_path):
    cfg = Config(data_dir=tmp_path / "d")
    bad = tmp_path / "x.sqlite.gz"
    bad.write_bytes(b"nada")
    for f in (bad, tmp_path / "nao-existe"):
        with pytest.raises(ValueError):
            restore_panel_file(cfg, f)
    assert not cfg.db_path.exists() and not cfg.db_path.with_suffix(".restore").exists()


def test_volume_schedule_and_retention(panel, admin, old):
    panel.set_volume_backup_policy(admin, 12, 2)
    for _ in range(4):
        panel.db.set_setting("volumes_last_backup", "0")
        panel.backup_tick()
    assert len(panel.db.q("SELECT 1 FROM backups WHERE kind='volume' AND status='ok'")) == 2
    panel.set_volume_backup_policy(admin, 0, 2)
    panel.db.set_setting("volumes_last_backup", "0")
    panel.backup_volumes_tick(10 ** 10)
    assert len(panel.db.q("SELECT 1 FROM backups WHERE kind='volume' AND status='ok'")) == 2
    with pytest.raises(PanelError):
        panel.set_volume_backup_policy(admin, "x", 2)


def test_rebuild_only_for_admin(panel, admin):
    panel.create_user(admin, "dev1", ADMIN_PW + "x", "dev")
    dev = panel.auth(panel.login("dev1", ADMIN_PW + "x")[0])
    for call in (panel.rebuild_status, panel.rebuild_start):
        with pytest.raises(PanelError):
            call(dev)
    assert panel.rebuild_status(admin)["missing"] == []


def test_rebuild_from_the_screen_runs_in_background(old, move):
    p, eng = move()
    adm = login(p)
    assert [i["action"] for i in p.rebuild_status(adm)["missing"]][:2] == ["recriar e restaurar o último backup"] * 2
    assert p.rebuild_start(adm) == {"ok": True}
    next(t for t in p.threads if t.name == "rebuild").join(30)
    st = p.rebuild_status(adm)
    assert not st["running"] and st["missing"] == [] and [s["status"] for s in st["steps"]] == ["ok"] * 3
