"""Lado a lado (CI do repositório × pipeline da Opsteira): o interruptor 'esperar o CI' e os dados que a tela usa."""
import pytest
from helpers import new_app
from test_ciview import gh, run  # noqa: F401  (fixture gh vem de test_ciview)


def test_toggle_require_ci_persists_and_roundtrips(panel, admin, repo):
    aid = new_app(panel, admin, repo)
    assert not panel.get_app(aid)["require_ci"]
    panel.update_app(admin, aid, {"require_ci": True})
    assert panel.get_app(aid)["require_ci"]
    panel.update_app(admin, aid, {"require_ci": False})
    assert not panel.get_app(aid)["require_ci"]


def test_commit_filter_reports_only_running_runs_of_that_commit(panel, gh):
    gh.runs = [run(1, "in_progress", None, sha="1" * 40), run(2, sha="2" * 40), run(3, "queued", None, sha="2" * 40)]
    only2 = panel.ci_runs(gh.app_id, "2222222")
    assert {x["id"] for x in only2["runs"]} == {"2", "3"} and only2["running"] == 1
    assert panel.ci_runs(gh.app_id, "1111111")["running"] == 1


def test_local_repo_reports_unavailable_with_reason(panel, admin, repo):
    aid = new_app(panel, admin, repo)
    r = panel.ci_runs(aid, "abcdef1")
    assert r["available"] is False and r["reason"] and r["runs"] == []


def test_gate_route_requires_dev_and_unknown_app_is_refused(panel, admin):
    import pathlib
    import re
    src = pathlib.Path(__file__).resolve().parents[2].joinpath("panel", "routes", "apps.py").read_text()
    assert re.search(r'@route\("PATCH", "/api/apps/\{id\}", "dev"[,)]', src)      # leitor (viewer) não liga/desliga o portão
    from panel.service import PanelError
    with pytest.raises(PanelError):
        panel.update_app(admin, 99999, {"require_ci": True})
