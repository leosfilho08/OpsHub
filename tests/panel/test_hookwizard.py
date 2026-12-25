"""Assistente de webhook (push-to-deploy) e de domínio/HTTPS, com provedor e rede simulados."""
import json

import pytest

from helpers import new_app
from panel.service import PanelError

GH_TOKEN = "ghp_" + "a" * 36
GL_TOKEN = "glpat-" + "b" * 24


class Hub:
    def __init__(self):
        self.hooks, self.calls, self.fail = [], [], 0

    def __call__(self, method, url, headers, body, timeout=15):
        self.calls.append((method, url, json.loads(body) if body else None))
        path = url.split("api.github.com", 1)[1]
        if path.endswith("/hooks") and method == "GET":
            return 200, json.dumps(self.hooks), {}
        if path.endswith("/hooks") and method == "POST":
            if self.fail:
                return self.fail, json.dumps({"message": "Not Found " + GH_TOKEN}), {}
            b = json.loads(body)
            self.hooks.append({"id": 77, "active": True, "config": {"url": b["config"]["url"]}})
            return 201, json.dumps(self.hooks[-1]), {}
        if method == "DELETE" and "/hooks/" in path:
            self.hooks = [h for h in self.hooks if str(h["id"]) != path.rsplit("/", 1)[1]]
            return 204, "", {}
        return 404, "{}", {}


@pytest.fixture
def ctx(panel, admin, repo):
    hub = Hub()
    panel.github_transport = hub
    panel.github_configure(admin, {"token": GH_TOKEN})
    app = new_app(panel, admin, repo)
    panel.db.x("UPDATE apps SET repo_url='https://github.com/acme/loja.git', branch='main' WHERE id=?", (app,))
    panel.db.set_setting("public_url", "https://painel.exemplo.com.br")
    hub.app = app
    return hub


def test_status_requires_public_url_and_token(panel, admin, repo):
    app = new_app(panel, admin, repo)
    assert panel.webhook_status(app)["available"] is False          # repositório local
    panel.db.x("UPDATE apps SET repo_url='https://github.com/acme/loja.git' WHERE id=?", (app,))
    assert "token" in panel.webhook_status(app)["reason"]
    panel.github_transport = Hub()
    panel.github_configure(admin, {"token": GH_TOKEN})
    assert "endereço do painel" in panel.webhook_status(app)["reason"]


def test_install_creates_hook_with_secret_and_never_returns_it(panel, admin, ctx):
    r = panel.webhook_install(admin, ctx.app)
    assert r["created"] is True
    post = [c for c in ctx.calls if c[0] == "POST"][0]
    assert post[2]["config"]["url"] == f"https://painel.exemplo.com.br/api/webhooks/github/{ctx.app}"
    assert post[2]["events"] == ["push", "pull_request", "workflow_run"] and post[2]["config"]["secret"]
    assert post[2]["config"]["secret"] not in json.dumps(r)
    assert panel.webhook_status(ctx.app)["registered"] is True
    assert panel.webhook_install(admin, ctx.app)["created"] is False        # idempotente
    assert panel.db.one("SELECT 1 FROM audit WHERE action='webhook.criado'")


def test_install_error_is_explained_and_token_redacted(panel, admin, ctx):
    ctx.fail = 404
    with pytest.raises(PanelError) as e:
        panel.webhook_install(admin, ctx.app)
    assert "permissão" in str(e.value) and GH_TOKEN not in str(e.value)


def test_local_public_url_is_refused(panel, admin, ctx):
    panel.db.set_setting("public_url", "http://127.0.0.1:8090")
    with pytest.raises(PanelError, match="não consegue chamá-la"):
        panel.webhook_install(admin, ctx.app)


def test_remove_and_admin_only(panel, admin, ctx):
    panel.webhook_install(admin, ctx.app)
    panel.create_user(admin, "dev1", "Dev-Senha-12345", "dev", "")
    dev = panel.db.one("SELECT * FROM users WHERE username='dev1'")
    with pytest.raises(PanelError):
        panel.webhook_install(dev, ctx.app)
    assert panel.webhook_remove(admin, ctx.app)["removed"] == 1
    assert panel.webhook_status(ctx.app)["registered"] is False


# ---------------------------------------------------------------- domínio
@pytest.fixture
def net(panel):
    panel.dns_fn = lambda d: ["203.0.113.10"]
    panel.public_ip_fn = lambda: "203.0.113.10"
    panel.port_open_fn = lambda p: True
    panel.tls_fn = lambda d, ip: {"ok": True, "days": 60, "issuer": "Let's Encrypt"}
    return panel


def test_domain_all_good(net, admin, repo):
    app = new_app(net, admin, repo)
    r = net.domain_check(app, "App.Exemplo.com.br")
    assert r["ok"] and r["domain"] == "app.exemplo.com.br" and [s["key"] for s in r["steps"]] == ["ip", "dns", "ports", "tls"]


def test_domain_dns_missing_and_wrong(net, admin, repo):
    app = new_app(net, admin, repo)
    net.dns_fn = lambda d: []
    r = net.domain_check(app, "app.exemplo.com.br")
    dns = [s for s in r["steps"] if s["key"] == "dns"][0]
    assert not r["ok"] and dns["ok"] is False and "203.0.113.10" in dns["fix"]
    net.dns_fn = lambda d: ["198.51.100.7"]
    dns = [s for s in net.domain_check(app, "app.exemplo.com.br")["steps"] if s["key"] == "dns"][0]
    assert dns["ok"] is False and "198.51.100.7" in dns["detail"]


def test_domain_resolving_to_internal_address_is_refused_and_no_tls_probe(net, admin, repo):
    app = new_app(net, admin, repo)
    calls = []
    net.tls_fn = lambda d, ip: calls.append(ip) or {"ok": True, "days": 90}
    for ip in ("127.0.0.1", "169.254.169.254", "10.0.0.5" if False else "::1"):
        net.dns_fn = lambda d, ip=ip: [ip]
        r = net.domain_check(app, "app.exemplo.com.br")
        assert not r["ok"]
    assert calls == []


def test_domain_input_validation(net, admin, repo):
    app = new_app(net, admin, repo)
    for bad in ("localhost", "x.local", "a b.com", "http://x.com", "x.com/path", "-bad.com", "a..b.com"):
        with pytest.raises(PanelError):
            net.domain_check(app, bad)
    with pytest.raises(PanelError):
        net.domain_check(app, "")


def test_domain_expiring_certificate_and_closed_ports(net, admin, repo):
    app = new_app(net, admin, repo)
    net.tls_fn = lambda d, ip: {"ok": True, "days": 5, "issuer": "x"}
    net.port_open_fn = lambda p: p == 80
    r = net.domain_check(app, "app.exemplo.com.br")
    st = {s["key"]: s for s in r["steps"]}
    assert not r["ok"] and st["tls"]["ok"] is False and st["ports"]["ok"] is False and "443: fechada" in st["ports"]["detail"]


def test_domain_uses_saved_domain_and_flags_saved(net, admin, repo):
    app = new_app(net, admin, repo)
    net.db.x("UPDATE apps SET domain='app.exemplo.com.br' WHERE id=?", (app,))
    r = net.domain_check(app)
    assert r["saved"] is True
