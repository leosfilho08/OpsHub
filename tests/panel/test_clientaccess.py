"""Usuário ligado a um cliente: vê e opera só as aplicações dele, por qualquer caminho da API."""
import json
import re
import threading
import urllib.error
import urllib.request

import pytest

from helpers import deploy, new_app
from panel.api import serve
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
    srv = serve(panel, "127.0.0.1", 0)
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

    def route(method, pattern, role=None, client=None, upload=False):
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
            assert re.match(r"/api/(me|tokens|onboarding|security/password-policy|about$)", pattern), pattern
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


def test_organization_follows_the_test_results_without_seeing_how_they_are_made(panel, admin, two, http, engine):
    mine, other = two["alfa"]["app"], two["beta"]["app"]
    base = {"source": "app", "image": "python:3.12-slim", "command": "pytest --token interno", "moment": "manual"}
    tid = panel.test_save(admin, mine, {"name": "Unidade", **base})
    panel.test_save(admin, mine, {"name": "Rascunho", **base, "enabled": False})
    theirs = panel.test_save(admin, other, {"name": "Da outra", **base})
    run, foreign = panel.start_test("admin", mine, tid), panel.start_test("admin", other, theirs)
    assert panel.wait_idle(30)
    panel.create_user(admin, "ver-alfa", PW, "viewer", client_id=two["alfa"]["cid"])
    dev, viewer = token(panel, "dev-alfa"), token(panel, "ver-alfa")

    code, seen = req(http, "GET", f"/api/apps/{mine}/tests", tok=viewer)
    assert code == 200 and [t["name"] for t in seen["tests"]] == ["Unidade"]                     # o desligado é assunto da equipe
    assert seen["tests"][0]["last"]["id"] == run and seen["tests"][0]["last"]["status"] == "passed"
    assert "interno" not in json.dumps(seen) and not {"command", "repo_url", "env_keys", "image"} & set(seen["tests"][0]) and "variables" not in seen
    path = f"/api/apps/{mine}/test-runs/{run}"
    assert req(http, "GET", path, tok=viewer)[1]["log"] is None and "pytest" in req(http, "GET", path, tok=dev)[1]["log"]   # como no log da aplicação
    assert req(http, "GET", f"/api/apps/{other}/tests", tok=dev)[0] == 404
    assert req(http, "GET", f"/api/apps/{mine}/test-runs/{foreign}", tok=dev)[0] == 404          # nem trocando o número do resultado
    for method, path, body in (("POST", "tests", base), ("PUT", f"tests/{tid}", {"enabled": False}), ("DELETE", f"tests/{tid}", None), ("POST", "tests/run", {}),
                               ("POST", f"tests/{tid}/run", {}), ("POST", f"test-runs/{run}/cancel", {}), ("POST", "tests/found", {})):
        assert req(http, method, f"/api/apps/{mine}/{path}", body, tok=dev)[0] == 403, path


def test_the_image_of_an_application_stays_in_its_organization(panel, two, http):
    t, png = token(panel, "dev-alfa"), "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYPhfDwAChwGA60e6kgAAAABJRU5ErkJggg=="
    mine, other = f"/api/apps/{two['alfa']['app']}/logo", f"/api/apps/{two['beta']['app']}/logo"
    assert req(http, "PUT", mine, {"data": png}, t)[0] == 200
    assert req(http, "PUT", other, {"data": png}, t)[0] in (403, 404) and req(http, "DELETE", other, tok=t)[0] in (403, 404) and req(http, "GET", other, tok=t)[0] in (403, 404)
