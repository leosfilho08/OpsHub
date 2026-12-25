"""Usuário ligado a um cliente: vê e opera só as aplicações dele, por qualquer caminho da API."""
import json
import re
import threading
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

import pytest

from helpers import deploy, new_app
from panel.api import make_handler
from panel.service import PanelError

PW = "Cliente-Teste-123"


@pytest.fixture
def two(panel, admin, repo):
    """Dois clientes com uma aplicação publicada cada, uma aplicação da casa e um usuário dev de cada cliente."""
    out = {}
    for n in ("alfa", "beta"):
        cid = panel.client_create(admin, {"name": n.title()})["id"]
        aid = new_app(panel, admin, repo, name=f"site-{n}", client_id=cid)
        out[n] = {"cid": cid, "app": aid, "dep": deploy(panel, aid)["id"]}
        panel.create_user(admin, f"dev-{n}", PW, "dev", client_id=cid)
        out[n]["user"] = panel.auth(panel.login(f"dev-{n}", PW)[0])
    out["casa"] = new_app(panel, admin, repo, name="site-casa")
    return out


@pytest.fixture
def http(panel):
    srv = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(panel))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_address[1]}"
    srv.shutdown()
    srv.server_close()


def req(base, method, path, body=None, tok=""):
    r = urllib.request.Request(base + path, method=method, data=json.dumps(body).encode() if body is not None else None, headers={"Authorization": f"Bearer {tok}"})
    try:
        with urllib.request.urlopen(r, timeout=20) as x:
            return x.status, json.loads(x.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read())


def token(panel, name):
    return panel.login(name, PW)[0]


def test_lists_show_only_the_client_apps(panel, admin, two, http):
    t = token(panel, "dev-alfa")
    assert [a["name"] for a in req(http, "GET", "/api/apps", tok=t)[1]] == ["site-alfa"]
    ov = req(http, "GET", "/api/overview", tok=t)[1]
    assert [a["name"] for a in ov["apps"]] == ["site-alfa"] and ov["dora"]["deploys_30d"] == 1 and ov["databases"] == 0
    assert {d["app"] for d in ov["activity"]} == {"site-alfa"} and ov["last_backup"] is None
    assert ov["services"] is None and req(http, "GET", "/api/services/on-air", tok=t)[0] == 403      # o catálogo é da plataforma
    assert len(panel.visible_apps(admin)) == 3
    assert req(http, "GET", "/api/me", tok=t)[1]["client"] == "Alfa"


def test_every_app_route_refuses_another_client(panel, two, http):
    t, mine, other = token(panel, "dev-alfa"), two["alfa"], two["beta"]
    for path in ("", "/summary", "/deployments", "/env", "/logs", "/versions", "/metrics", "/history", "/usage", "/services", "/commits", "/ci"):
        assert req(http, "GET", f"/api/apps/{other['app']}{path}", tok=t)[0] == 404, path
        assert req(http, "GET", f"/api/apps/{two['casa']}{path}", tok=t)[0] == 404, path
    for path in ("/deploy", "/rollback", "/restart", "/commit-deploy", "/check", "/jobs/run", "/history-sync"):
        assert req(http, "POST", f"/api/apps/{other['app']}{path}", {}, tok=t)[0] == 404, path
    assert req(http, "PUT", f"/api/apps/{other['app']}/env", {"set": [{"key": "A", "value": "1"}]}, tok=t)[0] == 404
    for path in ("", "/history", "/diagnosis"):
        assert req(http, "GET", f"/api/deployments/{other['dep']}{path}", tok=t)[0] == 404
        assert req(http, "GET", f"/api/deployments/{mine['dep']}{path}", tok=t)[0] == 200
    assert req(http, "GET", f"/api/apps/{mine['app']}", tok=t)[0] == 200
    assert req(http, "PUT", f"/api/apps/{mine['app']}/env", {"set": [{"key": "A", "value": "1"}]}, tok=t)[0] == 200
    assert req(http, "POST", f"/api/apps/{mine['app']}/deploy", {}, tok=t)[0] == 200
    assert panel.wait_idle(30)


def test_every_route_without_mark_is_closed(panel, admin, two):
    """Percorre todas as rotas de verdade: o que não tem marca precisa responder 403 para quem é de um cliente."""
    from panel import routes as pkg
    seen, user = [], two["alfa"]["user"]

    def route(method, pattern, role=None, client=None):
        return lambda fn: seen.append((method, pattern, role, client)) or fn
    pkg.register_all(route, panel)
    closed = [r for r in seen if r[2] and not r[3]]
    assert len(closed) > 150
    for _, pattern, _, mark in closed:
        with pytest.raises(PanelError) as e:
            panel.client_guard(user, mark, {"id": str(two["alfa"]["app"])})
        assert e.value.status == 403, pattern
    for m, pattern, role, mark in seen:
        if mark in ("app", "deployment", "job"):
            assert "{id}" in pattern and role != "admin", (m, pattern)
        if mark == "self":
            assert re.match(r"/api/(me|tokens|onboarding|security/password-policy)", pattern), pattern
    assert all(panel.client_guard(admin, r[3], {}) is None for r in seen)


def test_sensitive_actions_on_the_own_app_stay_with_the_team(panel, two, http):
    t, aid = token(panel, "dev-alfa"), two["alfa"]["app"]
    assert req(http, "PATCH", f"/api/apps/{aid}", {"repo_url": "https://x/y.git"}, tok=t)[0] == 403
    assert req(http, "PUT", f"/api/apps/{aid}/volumes", {"volumes": []}, tok=t)[0] == 403
    assert req(http, "POST", f"/api/apps/{aid}/databases", {"database_id": 1}, tok=t)[0] == 403
    assert req(http, "POST", f"/api/apps/{aid}/env-groups/1", {}, tok=t)[0] == 403
    assert req(http, "POST", "/api/apps", {"name": "nova"}, tok=t)[0] == 403
    api_tok = req(http, "POST", "/api/tokens", {"label": "ci"}, tok=t)[1]["token"]
    assert [a["name"] for a in req(http, "GET", "/api/apps", tok=api_tok)[1]] == ["site-alfa"]          # o token de API herda o limite
    assert req(http, "GET", "/api/servers", tok=api_tok)[0] == 403


def test_inbox_only_from_own_apps(panel, admin, two):
    a, b = two["alfa"], two["beta"]
    panel.db.x("DELETE FROM inbox")
    for app in (a["app"], b["app"], None):
        panel.db.x("INSERT INTO inbox(ts,event,severity,title,app_id,min_role) VALUES(1,'x','warning',?,?,'viewer')", (f"aviso {app}", app))
    r = panel.inbox_list(a["user"])
    assert [i["app_id"] for i in r["items"]] == [a["app"]] and r["counts"]["unread"] == 1
    panel.inbox_mark(a["user"], {"all": True})
    assert panel.inbox_count(a["user"])["unread"] == 0 and panel.inbox_count(admin)["unread"] == 3
    other = panel.db.one("SELECT id FROM inbox WHERE app_id=?", (b["app"],))["id"]
    panel.inbox_mark(a["user"], {"ids": [other]})
    assert not panel.db.one("SELECT 1 FROM inbox_read WHERE user='dev-alfa' AND inbox_id=?", (other,))


def test_preview_follows_the_client_of_its_origin(panel, admin, repo, two):
    a, b = two["alfa"], two["beta"]
    pid = new_app(panel, admin, repo, name="site-alfa-pr1")
    panel.db.x("UPDATE apps SET preview_of=?, client_id=? WHERE id=?", (a["app"], a["cid"], pid))
    panel.client_update(admin, a["cid"], {"apps": []})
    panel.client_update(admin, b["cid"], {"apps": [a["app"], b["app"]]})
    assert panel.visible_apps(a["user"]) == []
    assert {x["name"] for x in panel.visible_apps(b["user"])} == {"site-alfa", "site-beta", "site-alfa-pr1"}


def test_user_rules_and_client_removal(panel, admin, two):
    cid = two["alfa"]["cid"]
    with pytest.raises(PanelError):
        panel.create_user(admin, "chefe", PW, "admin", client_id=cid)
    with pytest.raises(PanelError):
        panel.set_user(admin, "dev-alfa", role="admin")
    with pytest.raises(PanelError):
        panel.create_user(admin, "alguem", PW, "dev", client_id=9999)
    with pytest.raises(PanelError) as e:
        panel.client_delete(admin, cid)
    assert e.value.status == 409
    panel.set_user(admin, "dev-alfa", password=PW + "9")                                      # mexer em outra coisa não solta o limite
    assert panel.db.one("SELECT client_id FROM users WHERE username='dev-alfa'")["client_id"] == cid
    panel.set_user(admin, "dev-alfa", client_id=None)
    assert panel.client_delete(admin, cid) == {"ok": True}


def test_invited_person_is_born_inside_the_client(panel, admin, two):
    panel.invite_add(admin, {"email": "ana@cliente.com", "role": "viewer", "client_id": two["alfa"]["cid"]})
    u = panel._google_resolve({"sub": "g1", "email": "ana@cliente.com", "email_verified": True})
    assert u["client_id"] == two["alfa"]["cid"] and u["role"] == "viewer"


def test_client_code_cannot_reach_a_vault_nobody_released(panel, admin, two):
    app = panel.get_app(two["alfa"]["app"])
    assert not panel._vault_allows_app({"app_ids": "[]"}, app)
    assert panel._vault_allows_app({"app_ids": f"[{app['id']}]"}, app)
    assert panel._vault_allows_app({"app_ids": "[]"}, panel.get_app(two["casa"]))
    with pytest.raises(PanelError) as e:
        panel.set_env(two["alfa"]["user"], app["id"], [{"key": "S", "value": "cofre://x/item#campo"}])
    assert e.value.status == 403
