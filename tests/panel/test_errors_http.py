"""Defeito do painel responde 500 com uma referência e fica no registro; engano de quem pediu responde 400 e diz o que corrigir."""
import re

import pytest

from helpers import ADMIN_PW, new_app
from panel.errors import PanelError, Sent, whole
from test_clientaccess import http, req  # noqa: F401  (http é fixture)


@pytest.fixture
def tok(panel):
    return panel.login("admin", ADMIN_PW)[0]


def log_of(panel):
    path = panel.cfg.logs_dir / "panel.log"
    return path.read_text() if path.exists() else ""


@pytest.mark.parametrize("bug", [lambda: {}["coluna_interna"], lambda: int("coluna_interna"), lambda: len(5) or "coluna_interna"])
def test_a_defect_is_not_blamed_on_the_user(panel, http, tok, bug, monkeypatch):  # noqa: F811
    monkeypatch.setattr(panel, "overview", lambda *a, **k: bug())
    status, said = req(http, "GET", "/api/overview", tok=tok)
    ref = re.search(r"ref (\w{8})", said["error"])
    assert status == 500 and ref and "coluna_interna" not in said["error"]
    log = log_of(panel)
    assert f"ref={ref[1]} GET /api/overview usuario=admin" in log and "Traceback" in log and "bug()" in log


def test_a_wrong_address_or_filter_is_still_the_request(panel, http, tok):  # noqa: F811
    for path in ("/api/apps/abc", "/api/monitoring?hours=muito"):
        status, said = req(http, "GET", path, tok=tok)
        assert status == 400 and said["error"].startswith("requisição inválida"), path
    assert "ref=" not in log_of(panel)


def test_a_field_that_did_not_come_is_named(panel, http, tok, monkeypatch):  # noqa: F811
    monkeypatch.setattr(panel, "client_create", lambda actor, d: d["nome"])
    assert req(http, "POST", "/api/clients", {}, tok=tok) == (400, {"error": "falta o campo nome", "field": "nome"})
    monkeypatch.setattr(panel, "client_create", lambda actor, d: d["dono"]["email"])
    assert req(http, "POST", "/api/clients", {"dono": {}}, tok=tok)[1]["field"] == "email"
    assert "ref=" not in log_of(panel)


def test_a_wrong_number_says_which_field(panel, admin, repo, http, tok):  # noqa: F811
    app_id = new_app(panel, admin, repo)
    status, said = req(http, "PATCH", f"/api/apps/{app_id}", {"client_id": "abc"}, tok=tok)
    assert (status, said["field"]) == (400, "client_id") and "organização" in said["error"]


def test_whole():
    assert whole("7", "x") == 7 and Sent(a=1)["a"] == 1 and Sent().get("a") is None
    for bad in (None, "", "abc", [], float("inf")):
        with pytest.raises(PanelError, match="porta: informe um número"):
            whole(bad, "porta")
