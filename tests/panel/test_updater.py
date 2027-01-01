"""Atualização do painel pela interface, com um repositório git de verdade (origem + clone) em pasta temporária."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

from helpers import ADMIN_PW
from panel import bootguard, trial
from panel.service import PanelError

CODE = Path(__file__).resolve().parents[2]


def sh(cwd, *a):
    return subprocess.run(["git", "-c", "user.email=t@t", "-c", "user.name=t", *a], cwd=cwd, check=True, capture_output=True, text=True).stdout.strip()


@pytest.fixture
def clone(tmp_path, panel):
    origin, work, dev = tmp_path / "origin.git", tmp_path / "install", tmp_path / "dev"
    sh(tmp_path, "init", "--bare", "-b", "main", str(origin))
    sh(tmp_path, "clone", str(origin), str(dev))
    (dev / "panel").mkdir()
    (dev / "panel" / "ok.py").write_text("X = 1\n")
    sh(dev, "add", "."); sh(dev, "commit", "-m", "versão 1"); sh(dev, "push", "origin", "HEAD:main")
    sh(tmp_path, "clone", "-b", "main", str(origin), str(work))
    panel.db.set_setting("update_channel", "every")         # as versões numeradas têm os próprios testes, em test_releases.py
    panel.update_root = work
    panel.restarts = []
    panel.restart_fn = lambda: panel.restarts.append(1)
    panel._schedule_restart = lambda: panel.restart_fn()
    panel.dev = dev
    panel.work = work
    return panel


def publish(p, text="X = 2\n", msg="versão 2"):
    (p.dev / "panel" / "ok.py").write_text(text)
    sh(p.dev, "commit", "-am", msg); sh(p.dev, "push", "origin", "HEAD:main")


def pw(extra=None):
    return {"password": ADMIN_PW, **(extra or {})}


def test_status_and_check_see_new_commits(clone, admin):
    st = clone.update_status(admin)
    assert st["supported"] and st["branch"] == "main" and st["dirty"] is False and len(st["sha"]) == 40
    assert clone.update_check(admin)["behind"] == 0
    publish(clone)
    r = clone.update_check(admin)
    assert r["behind"] == 1 and "versão 2" in r["changes"][0]


def test_apply_backs_up_updates_and_restarts(clone, admin):
    publish(clone)
    before = sh(clone.work, "rev-parse", "HEAD")
    r = clone.update_apply(admin, pw())
    assert r["updated"] and r["restarting"] and (clone.work / "panel" / "ok.py").read_text() == "X = 2\n"
    assert clone.restarts == [1]
    assert clone.db.setting("update_prev_sha") == before
    assert clone.db.q("SELECT 1 FROM backups WHERE kind='panel'")
    assert clone.db.one("SELECT 1 FROM audit WHERE action='painel.atualizado'")


def test_apply_without_news_does_nothing(clone, admin):
    r = clone.update_apply(admin, pw())
    assert r["updated"] is False and not clone.restarts


def test_apply_requires_password_and_is_throttled(clone, admin):
    publish(clone)
    for _ in range(5):
        with pytest.raises(PanelError) as e:
            clone.update_apply(admin, {"password": "errada"})
        assert e.value.status == 403
    with pytest.raises(PanelError) as e:
        clone.update_apply(admin, pw())
    assert e.value.status == 429
    assert sh(clone.work, "rev-parse", "HEAD") != sh(clone.dev, "rev-parse", "HEAD")


def test_dirty_tree_and_running_pipeline_block_update(clone, admin):
    publish(clone)
    (clone.work / "panel" / "ok.py").write_text("alterado localmente\n")
    with pytest.raises(PanelError, match="alterações locais"):
        clone.update_apply(admin, pw())
    sh(clone.work, "checkout", "--", ".")
    clone._running.add(99)
    with pytest.raises(PanelError, match="pipelines rodando"):
        clone.update_apply(admin, pw())
    clone._running.discard(99)


def test_non_fast_forward_is_refused_and_nothing_changes(clone, admin):
    (clone.work / "panel" / "local.py").write_text("L = 1\n")
    sh(clone.work, "add", "."); sh(clone.work, "commit", "-m", "commit local")
    publish(clone)
    head = sh(clone.work, "rev-parse", "HEAD")
    with pytest.raises(PanelError, match="avanço simples"):
        clone.update_apply(admin, pw())
    assert sh(clone.work, "rev-parse", "HEAD") == head and not clone.restarts


def test_broken_new_code_is_reverted_automatically(clone, admin):
    publish(clone, "def (:\n", "quebrado")
    # o compileall real roda em ROOT do projeto; aqui simulamos uma checagem que falha
    clone.compile_fn = lambda: (False, "SyntaxError")
    before = sh(clone.work, "rev-parse", "HEAD")
    with pytest.raises(PanelError, match="a versão atual continua no ar"):
        clone.update_apply(admin, pw())
    assert sh(clone.work, "rev-parse", "HEAD") == before and not clone.restarts
    assert clone.db.one("SELECT 1 FROM audit WHERE action='painel.atualizacao_revertida'")


def test_rollback_returns_to_previous_commit(clone, admin):
    publish(clone)
    before = sh(clone.work, "rev-parse", "HEAD")
    clone.update_apply(admin, pw())
    clone.restarts.clear()
    r = clone.update_rollback(admin, pw())
    assert sh(clone.work, "rev-parse", "HEAD") == before and r["restarting"] and clone.restarts == [1]
    with pytest.raises(PanelError, match="não há versão anterior"):
        clone.update_rollback(admin, pw())


def test_admin_only_and_unsupported_install(clone, admin, tmp_path):
    clone.create_user(admin, "dev1", "Dev-Senha-12345", "dev", "")
    dev = clone.db.one("SELECT * FROM users WHERE username='dev1'")
    for fn in (clone.update_status, clone.update_check):
        with pytest.raises(PanelError):
            fn(dev)
    clone.update_root = tmp_path
    st = clone.update_status(admin)
    assert st["supported"] is False and "clone do git" in st["reason"]


def test_remote_url_hides_credentials(clone, admin):
    sh(clone.work, "remote", "set-url", "origin", "https://usuario:segredo@example.com/x/y.git")
    assert "segredo" not in clone.update_status(admin)["remote"]


def test_outbound_urls_are_http_only_and_sql_identifiers_validated():
    from panel import security
    from panel.db import ident
    assert security.http_only("https://api.github.com/x")
    for bad in ("file:///etc/passwd", "ftp://x/y", "javascript:alert(1)", "https://a b"):
        with pytest.raises(ValueError):
            security.http_only(bad)
    assert ident("host_port") == "host_port"
    for bad in ("x=1; DROP TABLE apps", "Name", "a-b", "", "1x"):
        with pytest.raises(ValueError):
            ident(bad)


# ------------------------------------------------------------------ ensaio da versão nova
def test_rehearsal_opens_a_copy_and_leaves_nothing_behind(panel, admin):
    panel.db.set_setting("notify_webhook", "https://hooks.slack.com/services/x")
    assert trial.rehearse(CODE, panel.cfg.data_dir) == (True, "")
    assert not (panel.cfg.data_dir / "ensaio").exists() and panel.db.setting("notify_webhook").endswith("/x")


def test_rehearsal_copy_cannot_send_messages(panel, admin, tmp_path):
    from panel.db import DB
    for key in trial.MUTED:
        panel.db.set_setting(key, "valor")
    trial.copy_data(panel.cfg.data_dir, tmp_path / "copia")
    copied = DB(tmp_path / "copia" / "panel.db")
    assert [copied.setting(k) for k in trial.MUTED] == [""] * len(trial.MUTED)
    assert copied.one("SELECT 1 FROM users WHERE username='admin'")


def test_rehearsal_tells_why_the_new_version_does_not_open(panel, tmp_path):
    shutil.copytree(CODE / "panel", tmp_path / "novo" / "panel", ignore=shutil.ignore_patterns("data", "__pycache__", "static"))
    service = tmp_path / "novo" / "panel" / "service.py"
    service.write_text(service.read_text().replace("        self.cfg = cfg or Config()\n", "        raise RuntimeError('coluna que não existe')\n", 1))
    ok, why = trial.rehearse(tmp_path / "novo", panel.cfg.data_dir)
    assert not ok and why == "RuntimeError: coluna que não existe"


def test_version_that_fails_the_rehearsal_is_not_installed(clone, admin):
    (clone.dev / "panel" / "bootguard.py").write_text("# marca as versões que conhecem o ensaio\n")
    sh(clone.dev, "add", "."); sh(clone.dev, "commit", "-m", "com ensaio"); sh(clone.dev, "push", "origin", "HEAD:main")
    clone.rehearse_fn = lambda root, data: (False, "RuntimeError: x")
    before = sh(clone.work, "rev-parse", "HEAD")
    with pytest.raises(PanelError, match="não abriu no ensaio, e a versão atual continua no ar: RuntimeError"):
        clone.update_apply(admin, pw())
    assert sh(clone.work, "rev-parse", "HEAD") == before and not clone.restarts and not (clone.cfg.data_dir / bootguard.PENDING).exists()


# ------------------------------------------------------------------ vigia depois do reinício
@pytest.fixture
def updated(clone, admin, monkeypatch):
    """O painel já trocou de código e vai reiniciar."""
    publish(clone)
    clone.before = sh(clone.work, "rev-parse", "HEAD")
    clone.update_apply(admin, pw())
    clone.reopened = []
    monkeypatch.setattr(bootguard, "ROOT", clone.work)
    monkeypatch.setenv("PANEL_DATA", str(clone.cfg.data_dir))
    monkeypatch.setattr(bootguard.os, "execv", lambda *a: clone.reopened.append(a))
    yield clone


def crash(times):
    for _ in range(times):
        guard = bootguard.begin()
        guard.timer.cancel()
        guard.failed(RuntimeError("defeito ao abrir"))


def test_version_that_never_opens_goes_back_and_warns(updated, admin):
    crash(bootguard.MAX_TRIES)
    assert sh(updated.work, "rev-parse", "HEAD") != updated.before
    bootguard.begin()
    assert sh(updated.work, "rev-parse", "HEAD") == updated.before and len(updated.reopened) == 1
    updated.update_undone()
    undone = updated.update_status(admin)["undone"]
    assert undone["from"] == updated.before[:7] and undone["why"] == "RuntimeError: defeito ao abrir"
    assert updated.db.one("SELECT 1 FROM inbox WHERE title='A atualização da Opsteira foi desfeita' AND severity='critical'")
    assert bootguard.begin().note is None and updated.db.setting("update_prev_sha") == ""       # e não fica tentando de novo


def test_version_that_stays_up_ends_the_watch(updated, monkeypatch):
    crash(1)
    guard = bootguard.begin()
    guard.serving()
    assert (updated.cfg.data_dir / bootguard.PENDING).exists()
    monkeypatch.setattr(bootguard, "STEADY_SECONDS", 0)
    guard.serving()
    assert not (updated.cfg.data_dir / bootguard.PENDING).exists() and guard.timer.finished.is_set()


def test_watch_ignores_a_note_from_another_version(updated):
    note = updated.cfg.data_dir / bootguard.PENDING
    note.write_text(json.dumps({"from": updated.before, "to": "f" * 40, "tries": 9}))
    assert bootguard.begin().note is None and not note.exists() and not updated.reopened


def test_failed_backup_stops_the_update(clone, admin, monkeypatch):
    publish(clone)
    monkeypatch.setattr(clone, "backup_panel", lambda *a: {"id": 1, "status": "failed", "note": "disco cheio"})
    with pytest.raises(PanelError, match="disco cheio"):
        clone.update_apply(admin, pw())
    assert not clone.restarts
