"""Vários endereços por aplicação, o www que leva ao principal e a senha para abrir o site."""
import pytest
from helpers import deploy, new_app

from panel.errors import PanelError
from panel.proxy import render

GOOD = "$2a$14$" + "a" * 53


def block(text, domain):
    return text.split(f"\n{domain} {{", 1)[1].split("\n}\n", 1)[0]


def caddyfile(panel):
    return (panel.cfg.data_dir / "proxy" / "Caddyfile").read_text()


@pytest.fixture
def app(panel, admin, repo):
    aid = new_app(panel, admin, repo)
    deploy(panel, aid)
    panel.proxy_configure(admin, True, 8080, 8443, "")
    return aid


def test_other_addresses_open_or_lead_to_the_main_one(panel, admin, app):
    panel.set_app_domains(admin, app, {"domain": "Loja.com.br", "others": [{"domain": "www.loja.com.br", "redirect": True}, {"domain": "loja.localhost"}, {"domain": ""}]})
    text = caddyfile(panel)
    assert "redir https://loja.com.br{uri} permanent" in block(text, "www.loja.com.br") and "reverse_proxy" not in block(text, "www.loja.com.br")
    assert "reverse_proxy" in block(text, "loja.com.br") and "reverse_proxy" in block(text, "loja.localhost") and "tls internal" in block(text, "loja.localhost")
    assert [(d["domain"], d["main"], d["leads_to"]) for d in panel.domains_overview()["domains"]] == [("loja.com.br", True, ""), ("www.loja.com.br", False, "loja.com.br"), ("loja.localhost", False, "")]
    assert {"loja.com.br", "www.loja.com.br"} == set(panel._cert_targets())
    panel.update_app(admin, app, {"domain": "loja.localhost"})             # um dos outros vira o principal
    assert [x["domain"] for x in panel.app_access(app)["others"]] == ["www.loja.com.br"]
    panel.update_app(admin, app, {"domain": ""})
    assert panel.app_access(app) == {"domain": "", "others": [], "user": ""} and "loja" not in caddyfile(panel)


def test_an_address_belongs_to_one_only(panel, admin, app, repo):
    panel.set_app_domains(admin, app, {"domain": "a.com.br", "others": [{"domain": "b.com.br"}]})
    other = new_app(panel, admin, repo, name="outra-app", domain="c.com.br")
    for d, why in (({"domain": "b.com.br"}, "em uso por demo-app"), ({"domain": "c.com.br", "others": [{"domain": "a.com.br"}]}, "em uso"),
                   ({"domain": "d.com.br", "others": [{"domain": "d.com.br"}]}, "repetido"), ({"domain": "", "others": [{"domain": "d.com.br"}]}, "principal antes"),
                   ({"domain": "d.com.br", "others": [{"domain": "x y"}]}, "inválido"), ({"domain": "d.com.br", "others": [{"domain": f"n{i}.com"} for i in range(21)]}, "no máximo")):
        with pytest.raises(PanelError, match=why):
            panel.set_app_domains(admin, other, d)
    with pytest.raises(PanelError, match="em uso"):
        panel.update_app(admin, other, {"domain": "b.com.br"})
    with pytest.raises(PanelError, match="em uso"):
        panel._check_service_domain("b.com.br")
    assert panel.get_app(other)["domain"] == "c.com.br"


def test_password_is_asked_on_every_address_that_opens_the_site(panel, admin, app):
    with pytest.raises(PanelError, match="domínio antes"):
        panel.set_app_password(admin, app, "visita", "senha-boa-1")
    panel.set_app_domains(admin, app, {"domain": "a.com.br", "others": [{"domain": "b.com.br"}, {"domain": "www.a.com.br", "redirect": True}]})
    for user, password, why in (("a b", "senha-boa-1", "usuário"), ("visita", "curta", "8 a 72"), ("visita", "x" * 73, "8 a 72")):
        with pytest.raises(PanelError, match=why):
            panel.set_app_password(admin, app, user, password)
    assert panel.set_app_password(admin, app, "visita", "senha-boa-1")["user"] == "visita"
    text = caddyfile(panel)
    assert "basic_auth" in block(text, "a.com.br") and "basic_auth" in block(text, "b.com.br") and "basic_auth" not in block(text, "www.a.com.br")
    raw = panel.db.conn.execute("SELECT access_hash FROM apps WHERE id=?", (app,)).fetchone()[0]
    assert raw.startswith("enc:") and "access_hash" not in panel.app_view(panel.get_app(app))
    panel.set_app_password(admin, app, "", "")
    assert "basic_auth" not in caddyfile(panel)


def test_a_refused_change_goes_back(panel, admin, app, monkeypatch):
    panel.set_app_domains(admin, app, {"domain": "a.com.br", "others": []})
    monkeypatch.setattr(panel.engine, "reload_proxy", lambda: (False, "arquivo inválido"))
    with pytest.raises(PanelError, match="nada mudou"):
        panel.set_app_domains(admin, app, {"domain": "a.com.br", "others": [{"domain": "b.com.br"}]})
    assert panel.app_access(app)["others"] == []


def test_a_broken_password_closes_the_site_instead_of_opening_it():
    e = {"domain": "a.com.br", "upstreams": ["x:80"], "health_path": "/"}
    assert "basic_auth" in render([{**e, "auth": ("visita", GOOD)}])
    for auth in (("visita", ""), ("visita", GOOD + "\n}"), ("vi sita", GOOD)):
        text = render([{**e, "auth": auth}])
        assert "reverse_proxy" not in text and "503" in text
    assert "evil" not in render([{"domain": "a.com.br", "leads_to": "evil {\n"}])
