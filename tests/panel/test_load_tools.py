"""As ferramentas de tests/load continuam funcionando, e o painel explica o disco cheio."""
import errno
import sqlite3

import pytest

from test_api_http import login
from test_session_cookie import call, srv  # noqa: F401  (srv é uma fixture)
from tests.load import consumption, queries, screens
from tests.load.process import PanelProcess
from tests.load.seed import PASSWORD, seed


@pytest.fixture
def seeded(tmp_path, monkeypatch):
    monkeypatch.setenv("PANEL_ADMIN_PASSWORD", PASSWORD)
    return tmp_path / "dados", seed(tmp_path / "dados", 2, 5)


def test_every_screen_answers_and_the_scan_is_found(seeded):
    folder, tokens = seeded
    rows = queries.study(folder, tokens[0])
    assert {r["status"] for r in rows} == {200} and all(r["queries"] for r in rows)
    c = sqlite3.connect(folder / "panel.db")
    assert queries.scans(c, ["SELECT * FROM samples WHERE cpu>1", "SELECT * FROM samples WHERE app_id=1", "UPDATE apps SET cpus=1"]) == [("samples", "SELECT * FROM samples WHERE cpu>1")]
    c.close()


def test_screens_are_measured_against_a_real_process(seeded, monkeypatch):
    monkeypatch.setattr(screens, "EVERY", 1)
    folder, tokens = seeded
    with PanelProcess(folder, PANEL_BACKGROUND="0") as p:
        r = screens.measure(p, tokens, 10, seconds=3, warmup=0)
        p.kill()
        dead = screens.measure(p.start(), ["errado"], 5, seconds=2, warmup=0)
    assert r["requests"] >= 20 and not r["errors"] and r["memory_mb"] > 10
    assert dead["errors"] == dead["requests"] > 0


def test_consumption_covers_every_routine(seeded):
    names = [r[0] for r in consumption.routines(seeded[0])]
    assert {"sample_once", "checks_tick", "backup_tick", "queue_tick"} <= set(names) and len(names) >= 20
    assert [m for _, m in consumption.memory(seeded[0])][0] > 1


@pytest.mark.parametrize("error", [sqlite3.OperationalError("database or disk is full"), OSError(errno.ENOSPC, "No space left on device")])
def test_full_disk_is_explained(srv, panel, monkeypatch, error):  # noqa: F811
    head = login(srv)

    def full(*a, **k):
        raise error
    monkeypatch.setattr(panel, "alerts", full)
    s, r, _ = call(srv, "/api/alerts", headers=head)
    assert s == 507 and "disco do servidor está cheio" in r["error"]
