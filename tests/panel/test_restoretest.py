"""Teste de restauração: banco de ensaio, leitura completa dos arquivos, cópia de fora, agenda e avisos."""
import gzip
import shutil

import pytest
from helpers import catalog_service, wait_until

from panel.backups import file_sha
from panel.errors import PanelError

DAY = 86400


def settle(panel):
    wait_until(lambda: not panel._restoring, "o teste")


def results(panel):
    return {r["ref_name"]: (r["ok"], r["detail"]) for r in panel.db.q("SELECT * FROM restore_tests ORDER BY id")}


def database(panel, admin, name="loja", content="CLIENTES"):
    did = panel.create_database(admin, name, "postgres")
    panel.engine.db_data[f"tb-db-{name}"] = content
    panel.backup_database(admin, did)
    return did


@pytest.fixture
def tables(panel, monkeypatch):
    """Quantas tabelas o banco de mentira diz ter: uma por palavra do conteúdo."""
    real = panel.engine.exec

    def fake(container, cmd, **k):
        if "information_schema" in " ".join(cmd):
            return True, str(len(panel.engine.db_data.get(container, "").split())) + "\n"
        return real(container, cmd, **k)
    monkeypatch.setattr(panel.engine, "exec", fake)


def test_every_kind_of_backup_is_opened(panel, admin, engine, disk, tables):
    database(panel, admin, content="CLIENTES PEDIDOS")
    sid, at = catalog_service(panel, disk)
    (at["/config"] / "biblioteca.db").write_text("x" * 2048)
    panel.backup_service_now(admin, sid)
    panel.db.set_setting("tg_token", "segredo")
    panel.backup_panel()
    panel.restore_test_now(admin, {})
    settle(panel)
    got = results(panel)
    assert got["loja"] == (1, "restaurou com 2 tabelas") and got["midia"][1].startswith("abriu inteiro: 1 arquivo,") and got["painel"] == (1, "abriu com 1 usuário e 0 aplicações")
    trial = next(h for h in engine.history if h[0] == "trial")
    assert trial[1] == "tb-ensaio-loja" and not engine.trials and engine.db_data == {"tb-db-loja": "CLIENTES PEDIDOS"}     # o ensaio some e o banco de verdade não mudou
    assert not list(panel.cfg.data_dir.glob("ensaio-*"))
    view = panel.backup_overview()["restore"]
    assert view["total"] == len(view["items"]) == 3 and all(t["ok"] for t in view["items"]) and not panel.alerts()["active"]


def test_bad_backup_warns_until_a_good_one_passes(panel, admin, engine, tables):
    did = database(panel, admin)
    row = panel.backups("database", did)[0]
    path = panel.cfg.backups_dir / row["file"]
    path.write_bytes(path.read_bytes()[:-9])
    panel.restore_test(panel.db.one("SELECT * FROM backups WHERE id=?", (row["id"],)))
    alert = panel.alerts()["active"][0]
    assert alert["severity"] == "critical" and "loja" in alert["title"] and "corrompido" in alert["detail"]

    engine.db_data["tb-db-loja"] = ""                                 # o backup saiu vazio, mas o banco tem dados
    empty = panel.backup_database(admin, did)
    engine.db_data["tb-db-loja"] = "A B C"
    assert panel.restore_test(empty) == (False, "o backup restaurou vazio, e o banco tem 3 tabelas")
    engine.shared["fail_trial"] = True
    assert "não ligou: no space left" in panel.restore_test(empty)[1]
    engine.shared["fail_trial"] = False
    assert panel.restore_test(panel.backup_database(admin, did))[0] and not panel.alerts()["active"]


def test_cut_or_unreadable_files_do_not_pass(panel, admin, tmp_path):
    sample = tmp_path / "x"
    sample.write_bytes(gzip.compress(b"isto nao e um tar" * 99))
    for kind, name in (("panel", "painel"), ("volume", "app-dados")):
        shutil.copy(sample, panel.cfg.backups_dir / f"{kind}.bin")
        ok, detail = panel.restore_test({"kind": kind, "ref_id": 1, "ref_name": name, "file": f"{kind}.bin", "sha256": file_sha(sample), "offsite_at": None})
        assert not ok and detail


def test_schedule_waits_a_day_then_once_a_month_one_at_a_time(panel, admin, engine, tables):
    database(panel, admin)
    database(panel, admin, "blog")
    panel.restore_test_tick()
    settle(panel)
    assert not results(panel)                                         # acabou de criar: ainda não
    panel.db.x("UPDATE backups SET created_at=created_at-?", (2 * DAY,))
    panel._running.add(1)
    panel.restore_test_tick()
    assert not panel._restoring                                       # há uma publicação em andamento
    panel._running.clear()
    for n in (1, 2, 2):
        panel.restore_test_tick()
        settle(panel)
        assert len(results(panel)) == n
    panel.db.x("UPDATE restore_tests SET at=at-?", (8 * DAY,))
    panel.restore_test_tick()
    settle(panel)
    assert len(panel.db.q("SELECT id FROM restore_tests")) == 2
    panel.restore_test_policy(admin, 7)
    panel.restore_test_tick()
    settle(panel)
    assert len(panel.db.q("SELECT id FROM restore_tests")) == 3
    panel.restore_test_policy(admin, 0)
    panel.db.x("UPDATE restore_tests SET at=at-?", (99 * DAY,))
    panel.restore_test_tick()
    assert not panel._restoring and panel.backup_overview()["restore"]["every_d"] == 0
    with pytest.raises(PanelError, match="toda semana"):
        panel.restore_test_policy(admin, 3)


def test_removed_item_takes_its_warning_along(panel, admin, engine, tables):
    did = database(panel, admin)
    panel.set_alert("backup.restore_test:database:loja", True, "critical", "x", "y")
    panel.delete_database(admin, did, delete_data=True)
    panel.restore_test_tick()
    settle(panel)
    assert not panel.alerts()["active"]
    with pytest.raises(PanelError, match="ainda não há backup"):
        panel.restore_test_now(admin, {"kind": "database", "ref_id": did})


def test_copy_from_outside_is_the_one_tested(panel, admin, tmp_path, tables):
    out = tmp_path / "fora"
    out.mkdir()
    did = database(panel, admin)
    panel.offsite_save(admin, {"kind": "folder", "path": str(out), "passphrase": "senha-da-copia-da-turma"})
    wait_until(lambda: panel.backups("database", did)[0]["offsite_at"], "a cópia")
    row = panel.backups("database", did)[0]
    (panel.cfg.backups_dir / row["file"]).unlink()                     # nem precisa mais do arquivo daqui
    panel.restore_test_now(admin, {"kind": "database", "ref_id": did})
    settle(panel)
    last = panel.last_restore_test("database", did, "loja")
    assert last["ok"] and last["outside"]
    remote = next(out.rglob("database-*"))
    remote.write_bytes(remote.read_bytes()[:-1])
    ok, detail = panel.restore_test(row)
    assert not ok and detail


def test_leftovers_of_a_stopped_panel_are_cleaned(panel, engine):
    left = panel.cfg.data_dir / "ensaio-abc"
    left.mkdir()
    (left / "f").write_text("x")
    engine.trials.add("")
    panel.restore_test_tick()
    assert not left.exists() and not engine.trials


def test_only_the_last_twelve_results_stay(panel, admin, tables):
    did = database(panel, admin)
    b = panel.db.one("SELECT * FROM backups WHERE ref_id=?", (did,))
    for _ in range(14):
        panel.restore_test(b)
    assert len(panel.db.q("SELECT id FROM restore_tests")) == 12
