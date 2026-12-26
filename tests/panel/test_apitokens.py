"""Tokens de API com validade e limite: cada um faz só o que foi escolhido, em qualquer rota."""
import time

import pytest

from helpers import ADMIN_PW, new_app
from test_clientaccess import http, req  # noqa: F401
from panel.apitokens import DEPLOY_ROUTES
from panel.errors import PanelError


@pytest.fixture
def me(panel):
    return panel.auth(panel.login("admin", ADMIN_PW)[0])


@pytest.fixture
def two(panel, admin, repo):
    return new_app(panel, admin, repo), new_app(panel, admin, repo, name="outra-app")


def test_deploy_token_only_reaches_its_application(http, panel, me, two):
    a, b = two
    tok = panel.create_api_token(me, "CI", 30, "deploy", a)
    assert [x["id"] for x in req(http, "GET", "/api/apps", tok=tok)[1]] == [a]
    status, r = req(http, "POST", f"/api/apps/{a}/deploy", {}, tok=tok)
    assert status == 200 and req(http, "GET", f"/api/deployments/{r['deployment']}", tok=tok)[0] == 200
    panel.wait_idle(40)
    other = panel.start_deploy("admin", b)
    panel.wait_idle(40)
    assert req(http, "POST", f"/api/apps/{b}/deploy", {}, tok=tok)[0] == 404 and req(http, "GET", f"/api/deployments/{other}", tok=tok)[0] == 404
    assert req(http, "POST", f"/api/apps/{a}/deploy", {"direct": True}, tok=tok)[0] == 403        # pular o teste é do administrador, não do token
    for method, path, body in (("GET", f"/api/apps/{a}/env", None), ("POST", f"/api/apps/{a}/restart", {}), ("POST", "/api/tokens", {}), ("GET", "/api/users", None), ("DELETE", f"/api/apps/{a}", None)):
        assert req(http, method, path, body, tok=tok)[0] == 403, path


def test_every_route_outside_the_list_is_closed_to_limited_tokens(panel, http, me, two):
    """Rota nova nasce fechada: confere a lista inteira de rotas, e não só as lembradas aqui."""
    deploy, read = ({**panel.auth(panel.create_api_token(me, "x", 7, *how))} for how in (("deploy", two[0]), ("read",)))
    routes = [(m.upper(), p) for p, found in panel.api_schema()["paths"].items() for m in found]
    assert len(routes) > 400
    for method, path in routes:
        if (method, path) not in DEPLOY_ROUTES:
            with pytest.raises(PanelError):
                panel.token_guard(deploy, method, path, "self", {})
        if method != "GET":
            with pytest.raises(PanelError):
                panel.token_guard(read, method, path, "self", {})


def test_read_token_sees_but_never_changes_or_reveals(http, panel, me, two):
    tok = panel.create_api_token(me, "painel da TV", 365, "read")
    assert len(req(http, "GET", "/api/apps", tok=tok)[1]) == 2 and req(http, "GET", "/api/users", tok=tok)[0] == 403       # nem o que só o administrador lê
    assert req(http, "POST", "/api/inbox/read", {"all": True}, tok=tok)[0] == 403 and req(http, "POST", f"/api/apps/{two[0]}/deploy", {}, tok=tok)[0] == 403


def test_validity_listing_and_removal(panel, admin, me, two):
    tok = panel.create_api_token(me, "CI", 7, "deploy", two[0])
    panel.create_api_token(me, "geral")
    first, second = panel.api_tokens(me)
    assert (first["label"], first["app_name"], first["last_seen"]) == ("CI", "demo-app", None) and abs(first["expires_at"] - time.time() - 7 * 86400) < 60
    assert second["scope"] == "" and "token_hash" not in first
    panel.auth(tok)
    assert panel.api_tokens(me)[0]["last_seen"]
    panel.sessions_revoke_others(me)
    assert len(panel.api_tokens(me)) == 2 and all(s["kind"] == "session" for s in panel.sessions(me))          # encerrar as sessões não quebra o CI
    panel.delete_app(admin, two[0])
    assert panel.auth(tok) is None and len(panel.api_tokens(me)) == 1
    for bad in ({"days": 0}, {"days": 9999}, {"scope": "root"}, {"scope": "deploy"}, {"scope": "deploy", "app_id": 999}):
        with pytest.raises(PanelError):
            panel.create_api_token(me, "x", **bad)
