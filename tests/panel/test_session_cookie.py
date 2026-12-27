"""Sessão do navegador em cookie HttpOnly + proteção CSRF; Bearer continua funcionando para API/CLI. Política de senha configurável."""
import json
import threading
import urllib.error
import urllib.request

import pytest

from helpers import ADMIN_PW
from panel import api, security
from panel.service import PanelError


@pytest.fixture
def srv(panel):
    s = api.serve(panel, "127.0.0.1", 0)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{s.server_address[1]}"
    s.shutdown()


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None


def call(base, path, method="GET", body=None, headers=None):
    h = {"Content-Type": "application/json", **(headers or {})}
    r = urllib.request.Request(base + path, method=method, data=json.dumps(body).encode() if body is not None else None, headers=h)
    try:
        resp = urllib.request.urlopen(r)
        return resp.status, json.loads(resp.read() or b"{}"), resp.headers
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"{}"), e.headers


def web_login(base):
    s, d, h = call(base, "/api/login", "POST", {"username": "admin", "password": ADMIN_PW}, {"X-TB-Client": "web"})
    assert s == 200
    return d, h


def cookie_of(h):
    c = h["Set-Cookie"]
    return c.split(";")[0], c


def test_web_login_sets_httponly_cookie_and_hides_token(srv):
    d, h = web_login(srv)
    assert "token" not in d and d["csrf"] and d["user"]["username"] == "admin"
    pair, full = cookie_of(h)
    assert pair.startswith("tb_session=") and "HttpOnly" in full and "SameSite=Strict" in full and "Path=/" in full and "Max-Age" not in full
    assert "Secure" not in full                       # http puro: sem Secure (com HTTPS atrás de proxy confiável ele aparece)


def test_api_clients_still_get_the_token(srv):
    s, d, h = call(srv, "/api/login", "POST", {"username": "admin", "password": ADMIN_PW})
    assert s == 200 and d["token"] and "Set-Cookie" not in h
    assert call(srv, "/api/me", headers={"Authorization": "Bearer " + d["token"]})[0] == 200


def test_cookie_authenticates_reads_and_me_returns_csrf(srv):
    d, h = web_login(srv)
    pair, _ = cookie_of(h)
    s, me, _ = call(srv, "/api/me", headers={"Cookie": pair})
    assert s == 200 and me["username"] == "admin" and me["csrf"] == d["csrf"]
    assert call(srv, "/api/settings", headers={"Cookie": pair})[0] == 200


def test_cookie_writes_need_csrf_header(srv):
    d, h = web_login(srv)
    pair, _ = cookie_of(h)
    s, r, _ = call(srv, "/api/build-cache", "POST", {"ref": ""}, {"Cookie": pair})
    assert s == 403 and "CSRF" in r["error"]
    s, r, _ = call(srv, "/api/build-cache", "POST", {"ref": ""}, {"Cookie": pair, "X-TB-CSRF": "errado"})
    assert s == 403
    s, r, _ = call(srv, "/api/build-cache", "POST", {"ref": ""}, {"Cookie": pair, "X-TB-CSRF": d["csrf"]})
    assert s == 200


def test_cross_site_request_with_valid_csrf_is_still_refused(srv):
    d, h = web_login(srv)
    pair, _ = cookie_of(h)
    base = {"Cookie": pair, "X-TB-CSRF": d["csrf"]}
    assert call(srv, "/api/build-cache", "POST", {"ref": ""}, {**base, "Sec-Fetch-Site": "cross-site"})[0] == 403
    assert call(srv, "/api/build-cache", "POST", {"ref": ""}, {**base, "Origin": "https://evil.example"})[0] == 403
    assert call(srv, "/api/build-cache", "POST", {"ref": ""}, {**base, "Sec-Fetch-Site": "same-origin", "Origin": srv})[0] == 200


def test_csrf_token_of_one_session_does_not_work_for_another(srv):
    d1, h1 = web_login(srv)
    d2, h2 = web_login(srv)
    assert d1["csrf"] != d2["csrf"]
    assert call(srv, "/api/build-cache", "POST", {"ref": ""}, {"Cookie": cookie_of(h1)[0], "X-TB-CSRF": d2["csrf"]})[0] == 403


def test_bearer_needs_no_csrf(srv):
    s, d, _ = call(srv, "/api/login", "POST", {"username": "admin", "password": ADMIN_PW})
    assert call(srv, "/api/build-cache", "POST", {"ref": ""}, {"Authorization": "Bearer " + d["token"]})[0] == 200


def test_logout_revokes_and_clears_cookie(srv):
    d, h = web_login(srv)
    pair, _ = cookie_of(h)
    assert call(srv, "/api/logout", "POST", {}, {"Cookie": pair})[0] == 403             # sem CSRF não desloga
    s, _, h2 = call(srv, "/api/logout", "POST", {}, {"Cookie": pair, "X-TB-CSRF": d["csrf"]})
    assert s == 200 and "Max-Age=0" in h2["Set-Cookie"]
    assert call(srv, "/api/me", headers={"Cookie": pair})[0] == 401


def test_garbage_cookie_is_ignored(srv):
    for bad in ("tb_session=", "tb_session=abc", "tb_session=" + "x" * 300, "tb_session=a b;c"):
        assert call(srv, "/api/me", headers={"Cookie": bad})[0] == 401


def test_secure_flag_behind_trusted_https_proxy(tmp_path, engine, monkeypatch):
    from panel.config import Config
    from panel.service import Panel
    monkeypatch.setenv("PANEL_ADMIN_PASSWORD", ADMIN_PW)
    p = Panel(Config(data_dir=tmp_path / "d", background=False, trusted_proxies="127.0.0.1"), engine)
    s = api.serve(p, "127.0.0.1", 0)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    try:
        _, _, h = call(f"http://127.0.0.1:{s.server_address[1]}", "/api/login", "POST", {"username": "admin", "password": ADMIN_PW}, {"X-TB-Client": "web", "X-Forwarded-Proto": "https"})
        assert "Secure" in h["Set-Cookie"]
    finally:
        s.shutdown()


def test_ui_code_never_stores_session_token():
    js = "".join(p.read_text() for p in (security.__file__ and __import__("pathlib").Path(security.__file__).parent / "static").rglob("js/**/*.js"))
    assert "setItem('tb_token'" not in js and "S.token = r.token" not in js


# ---------------------------------------------------------------- política de senha
def test_policy_defaults_and_custom(panel, admin):
    assert panel.pw_policy() == {"min_length": 10, "require_symbol": False, "block_common": True, "block_username": False}
    assert security.check_password_policy("Abcdefg123") is None
    panel.pw_policy_set(admin, {"min_length": 14, "require_symbol": True})
    with pytest.raises(PanelError, match="14"):
        panel.create_user(admin, "ana", "Abcdefg123!", "viewer", "")
    with pytest.raises(PanelError, match="símbolo"):
        panel.create_user(admin, "ana", "Abcdefghijkl123", "viewer", "")
    panel.create_user(admin, "ana", "Abcdefghijkl-123", "viewer", "")


def test_policy_bounds_and_admin_only(panel, admin):
    assert panel.pw_policy_set(admin, {"min_length": 2})["min_length"] == 8
    assert panel.pw_policy_set(admin, {"min_length": 999})["min_length"] == 64
    panel.pw_policy_set(admin, {})
    panel.create_user(admin, "dev1", "Dev-Senha-12345", "dev", "")
    dev = panel.db.one("SELECT * FROM users WHERE username='dev1'")
    with pytest.raises(PanelError):
        panel.pw_policy_set(dev, {"min_length": 20})


def test_common_and_username_passwords_blocked():
    assert "comum" in security.check_password_policy("Password123", None, "x")
    assert security.check_password_policy("Joana-2026-Ok1", None, "joana") is None             # padrão: aceita
    assert "nome do usuário" in security.check_password_policy("Joana-2026-Ok1", {"block_username": True}, "joana")
    assert security.check_password_policy("Password123", {"block_common": False}, "x") is None
    assert "repetidos" in security.check_password_policy("Aaaaaaaaaa1A", None, "x")
