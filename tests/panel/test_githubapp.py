"""Conectar o GitHub por um botão: a ida, a volta, a escolha dos repositórios e o token de 1 hora."""
import base64
import json
import time
import urllib.parse
from http.client import HTTPConnection

import pytest
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from test_clientaccess import http  # noqa: F401

from panel.errors import PanelError

KEY = rsa.generate_private_key(65537, 2048)
PEM = KEY.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.TraditionalOpenSSL, serialization.NoEncryption()).decode()
BASE = "https://painel.exemplo.com.br"


class FakeGitHub:
    """Confere a assinatura do painel e responde como a API do GitHub."""
    def __init__(self):
        self.calls, self.repos, self.selection, self.installed, self.down, self.issued = [], ["Ana/loja"], "selected", False, 0, 0

    def __call__(self, method, url, headers, body, timeout=15):
        path = url.removeprefix("https://api.github.com")
        self.calls.append((method, path))
        if self.down:
            return self.down, "", {}
        auth = headers.get("Authorization", "")
        if path.endswith("/conversions"):
            assert not auth
            return 201, json.dumps({"id": 77, "slug": "opsteira-abc", "name": "Opsteira abc", "pem": PEM, "webhook_secret": "w", "client_secret": "c", "owner": {"login": "Ana", "type": "User"}}), {}
        if path.startswith("/app/"):
            head, claims, sig = auth.removeprefix("Bearer ").split(".")
            KEY.public_key().verify(base64.urlsafe_b64decode(sig + "=="), f"{head}.{claims}".encode(), padding.PKCS1v15(), hashes.SHA256())
            c = json.loads(base64.urlsafe_b64decode(claims + "=="))
            assert c["iss"] == "77" and c["iat"] < time.time() < c["exp"] <= time.time() + 600
            if method == "POST":
                self.issued += 1
                return 201, json.dumps({"token": f"ghs_{self.issued}"}), {}
            return 200, json.dumps([{"id": 5, "account": {"login": "Ana"}, "repository_selection": self.selection}] if self.installed else []), {}
        if path.startswith("/installation/repositories"):
            assert auth.startswith("Bearer ghs_")
            return 200, json.dumps({"repositories": [{"full_name": r, "private": True, "default_branch": "main", "pushed_at": "2026-12-01"} for r in self.repos]}), {}
        return 200, "[]", {}


@pytest.fixture
def gh(panel):
    panel.github_transport = FakeGitHub()
    return panel.github_transport


def connect(panel, admin):
    r = panel.github_app_start(admin, "", BASE)
    state = urllib.parse.parse_qs(urllib.parse.urlsplit(r["url"]).query)["state"][0]
    return state, panel.github_app_created("codigo-12345", state)


def test_the_way_there_and_back(panel, admin, gh):
    r = panel.github_app_start(admin, "minha-empresa", BASE)
    sheet = json.loads(r["manifest"])
    assert r["url"].startswith("https://github.com/organizations/minha-empresa/settings/apps/new?state=")
    assert sheet["redirect_url"] == BASE + "/api/github/app/created" and sheet["public"] is False and sheet["default_permissions"]["contents"] == "write" and len(sheet["name"]) <= 34
    state, to = connect(panel, admin)
    assert to == "https://github.com/apps/opsteira-abc/installations/new"
    assert "venceu" in urllib.parse.unquote(panel.github_app_created("codigo-12345", state))          # o state só vale uma vez
    raw = panel.db.conn.execute("SELECT value FROM settings WHERE key='github_app_key'").fetchone()[0]
    assert raw.startswith("enc:") and "PRIVATE" not in json.dumps(panel.github_overview(False)) + json.dumps(panel.github_app_state(admin))
    for bad in ("a/b", "-x", "x y"):
        with pytest.raises(PanelError):
            panel.github_app_start(admin, bad, BASE)
    with pytest.raises(PanelError, match="já está conectado"):
        panel.github_app_start(admin, "", BASE)
    with pytest.raises(PanelError):
        panel.github_app_start({"username": "d", "role": "dev"}, "", BASE)


def test_a_wrong_return_connects_nothing(panel, admin, gh):
    for code, state in (("codigo-12345", "inventado"), ("", ""), ("../../x", None)):
        if state is None:
            state = urllib.parse.parse_qs(urllib.parse.urlsplit(panel.github_app_start(admin, "", BASE)["url"]).query)["state"][0]
        assert panel.github_app_created(code, state).startswith("/#/integrations/codigo?e=")
    gh.down = 404
    assert "404" in connect(panel, admin)[1] and not panel.db.setting("github_app_id") and not [c for c in gh.calls if ".." in c[1]]


def test_token_only_for_the_chosen_repositories(panel, admin, gh, monkeypatch):
    connect(panel, admin)
    assert panel.github_app_state(admin)["repos"] is None and panel.account_token("https://github.com/ana/loja") == ""
    gh.installed = True
    s = panel.github_app_state(admin)
    assert (s["repos"], s["all"], s["install"]) == (1, False, "https://github.com/settings/installations/5")
    panel.db.set_setting("github_token", "ghp_" + "a" * 36)
    got = panel.account_token("https://github.com/ana/LOJA.git")
    assert got.startswith("ghs_") and panel.account_token("https://github.com/ana/outra").startswith("ghp_") and panel.account_token("https://github.com/bia/loja").startswith("ghp_")
    before = len(gh.calls)
    assert panel.account_token("https://github.com/ana/loja") == got and len(gh.calls) == before        # guardado na memória
    app = panel.create_app(admin, {"name": "loja", "repo_url": "https://github.com/ana/loja"})
    assert panel.clone_token(panel.get_app(app)) == got == panel.github_for(panel.get_app(app))[0].token
    assert [r["name"] for r in panel.git_repos(admin)["repos"]] == ["Ana/loja"]
    now = time.time()
    monkeypatch.setattr("panel.githubapp.time.time", lambda: now + 3100)
    assert panel.account_token("https://github.com/ana/loja") not in (got, "")                          # venceu: pediu outro
    gh.repos = ["Ana/loja", "Ana/nova"]
    monkeypatch.setattr("panel.githubapp.time.time", lambda: now + 3130)
    assert panel.account_token("https://github.com/ana/nova").startswith("ghs_")                        # escolhido agora há pouco


def test_an_organization_repository_never_gets_it(panel, admin, gh):
    connect(panel, admin)
    gh.installed = True
    app = panel.create_app(admin, {"name": "loja", "repo_url": "https://github.com/ana/loja"})
    panel.db.x("UPDATE apps SET git_account=-1 WHERE id=?", (app,))
    a = panel.get_app(app)
    assert panel.clone_token(a) == "" == panel.github_token(a) and panel.github_for(a) is None


def test_github_down_does_not_hold_the_screens(panel, admin, gh):
    connect(panel, admin)
    gh.down = 503
    panel._gh_forget()
    before = len(gh.calls)
    assert [panel.account_token("https://github.com/ana/loja") for _ in range(5)] == [""] * 5 and len(gh.calls) == before + 1
    assert "503" in panel.github_app_state(admin)["problem"]
    panel.github_app_remove(admin)
    assert panel.github_app_state(admin) == {"connected": False} and not panel.db.setting("github_app_key")


def test_over_http_the_browser_comes_back_without_a_session(http, panel, admin, gh):  # noqa: F811
    state = urllib.parse.parse_qs(urllib.parse.urlsplit(panel.github_app_start(admin, "", BASE)["url"]).query)["state"][0]
    c = HTTPConnection(http.removeprefix("http://"))
    c.request("GET", f"/api/github/app/created?code=codigo-12345&state={state}")
    r = c.getresponse()
    assert (r.status, r.getheader("Location")) == (302, "https://github.com/apps/opsteira-abc/installations/new")
    r.read()
    c.request("GET", "/api/github/app/installed?installation_id=9")
    assert c.getresponse().getheader("Location") == "/#/integrations/codigo"
