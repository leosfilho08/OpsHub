"""Backup dos serviços do catálogo: o que vai na cópia, agenda, espaço em disco, volta e máquina nova."""
import shutil
from pathlib import Path
from types import SimpleNamespace

import pytest
from helpers import catalog_service

from panel import servicebackup
from panel.backups import file_sha
from panel.errors import PanelError
from panel.hostedvault import ITEM_KEY

HOUR, GB = 3600, 1024 ** 3


def test_copy_schedule_choice_and_restore(panel, admin, engine, disk):
    sid, at = catalog_service(panel, disk)
    (at["/config"] / "biblioteca.db").write_text("meus filmes")
    (at["/media"] / "ferias.mp4").write_text("video")
    (at["/cache"] / "miniatura").write_text("refaz sozinho")
    view = panel.service_backup_view(admin, sid)
    assert [(f["path"], f["copy"], f["remade"]) for f in view["folders"]] == [("/config", True, False), ("/cache", False, True), ("/media", True, False)] and not view["chosen"]
    panel.backup_tick()                                              # ninguém pediu: é a agenda padrão
    first = panel.backups("service", sid)[0]
    assert (first["trigger"], first["status"], servicebackup.folders_in(panel.cfg.backups_dir / first["file"])) == ("schedule", "ok", ["/config", "/media"])
    panel.backup_tick()
    assert len(panel.backups("service", sid)) == 1                   # só no próximo horário

    panel.service_backup_policy(admin, sid, {"every_h": 12, "keep": 2, "skip": ["/media", "/inventada"]})
    row = next(s for s in panel.backup_overview()["services"] if s["id"] == sid)
    assert (row["every_h"], row["keep"], row["copied"], row["left_out"]) == (12, 2, ["/config", "/cache"], ["/media"])
    for bad, why in (({"every_h": "x", "keep": 1}, "inválidos"), ({"every_h": 999, "keep": 1}, "720"), ({"every_h": 1, "keep": 1, "skip": ["/config", "/cache", "/media"]}, "pelo menos uma pasta")):
        with pytest.raises(PanelError, match=why):
            panel.service_backup_policy(admin, sid, bad)
    copy = panel.backup_service_now(admin, sid)

    (at["/config"] / "biblioteca.db").write_text("ESTRAGADO")
    (at["/config"] / "lixo").write_text("x")
    (at["/media"] / "ferias.mp4").write_text("video novo")
    with pytest.raises(PanelError, match="confirmar"):
        panel.restore_backup(admin, copy["id"], "outro")
    res = panel.restore_backup(admin, copy["id"], "midia")
    assert (at["/config"] / "biblioteca.db").read_text() == "meus filmes" and not (at["/config"] / "lixo").exists()
    assert (at["/media"] / "ferias.mp4").read_text() == "video novo"  # não estava nesta cópia, então ninguém mexeu
    assert panel.engine.status("tb-svc-midia") == "running"
    panel.restore_backup(admin, res["safety_backup"], "midia")       # desfazer
    assert (at["/config"] / "biblioteca.db").read_text() == "ESTRAGADO"


def test_stopped_or_unscheduled_service_is_left_alone(panel, admin, engine, disk):
    sid, _ = catalog_service(panel, disk)
    panel.db.x("UPDATE services SET status='stopped' WHERE id=?", (sid,))
    panel.services_backup_tick(10 * HOUR)
    panel.db.x("UPDATE services SET status='running', backup_every_h=0 WHERE id=?", (sid,))
    panel.services_backup_tick(10 ** 9)
    assert not panel.backups("service", sid)
    empty = panel.db.x("INSERT INTO services(name,title,image,container,env,mounts,status) VALUES('relogio','Relógio','x','tb-svc-relogio','{}','[]','running')")
    assert [s["id"] for s in panel.backup_overview()["services"]] == [sid]
    with pytest.raises(PanelError, match="não guarda dados"):
        panel.backup_service_now(admin, empty)


def test_big_data_waits_for_a_choice_and_never_fills_the_disk(panel, admin, engine, disk, monkeypatch):
    sid, _ = catalog_service(panel, disk, dsts=("/config", "/media"))
    engine.shared["folder_size"] = 4 * GB
    monkeypatch.setattr(shutil, "disk_usage", lambda p: SimpleNamespace(free=100 * GB, total=200 * GB, used=100 * GB))
    panel.backup_tick()
    row = panel.backups("service", sid)[0]
    assert row["status"] == "failed" and "8 GB" in row["note"] and "quais pastas" in row["note"]
    assert not list(panel.cfg.backups_dir.glob("service-*"))
    panel.service_backup_policy(admin, sid, {"every_h": 24, "keep": 3, "skip": []})      # escolheu levar tudo: vale
    assert panel.backup_service_now(admin, sid)["status"] == "ok"
    monkeypatch.setattr(shutil, "disk_usage", lambda p: SimpleNamespace(free=6 * GB, total=200 * GB, used=194 * GB))
    with pytest.raises(PanelError, match="só 6.0 GB livres"):
        panel.backup_service_now(admin, sid)
    monkeypatch.setattr(engine, "folder_sizes", lambda mounts, timeout=120: {})
    with pytest.raises(PanelError, match="não consegui medir"):
        panel.backup_service_now(admin, sid)


def test_vault_and_installs_in_progress_are_refused(panel, admin, engine, disk):
    sid, _ = catalog_service(panel, disk)
    panel.db.x("INSERT INTO catalog_installs(kind,name,status,created_at) VALUES('install','midia','running',1)")
    with pytest.raises(PanelError, match="em andamento"):
        panel.backup_service_now(admin, sid)
    panel.services_backup_tick(10 ** 9)
    assert not panel.backups("service", sid)
    panel.db.x("UPDATE services SET item_key=? WHERE id=?", (ITEM_KEY, sid))
    with pytest.raises(PanelError, match="Cofres de segredos"):
        panel.service_backup_view(admin, sid)


def test_a_file_that_is_not_a_service_copy_changes_nothing(panel, admin, engine, disk):
    sid, at = catalog_service(panel, disk)
    (at["/config"] / "a").write_text("1")
    row = panel.backup_service_now(admin, sid)
    path = panel.cfg.backups_dir / row["file"]
    path.write_bytes(b"nada disso")
    panel.db.x("UPDATE backups SET sha256=? WHERE id=?", (file_sha(path), row["id"]))
    with pytest.raises(PanelError, match="não consegui ler"):
        panel.restore_backup(admin, row["id"], "midia")
    assert (at["/config"] / "a").read_text() == "1" and len(panel.backups("service", sid)) == 1


def test_new_machine_gets_the_folders_back(panel, admin, engine, disk):
    sid, at = catalog_service(panel, disk)
    (at["/config"] / "biblioteca.db").write_text("meus filmes")
    panel.backup_service_now(admin, sid)
    shutil.rmtree(Path(disk["path"]) / "opsteira")
    engine.stop("tb-svc-midia")
    assert [(i["kind"], i["action"]) for i in panel.rebuild_plan()] == [("service", "recriar e restaurar o último backup")]
    steps = panel.rebuild_run("admin")
    assert steps[0]["status"] == "ok" and (at["/config"] / "biblioteca.db").read_text() == "meus filmes" and at["/cache"].is_dir()
    assert engine.status("tb-svc-midia") == "running" and panel.rebuild_plan() == []
