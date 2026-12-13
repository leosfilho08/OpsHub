"""Marca personalizável (white label)."""
import base64
import json
import threading
import urllib.request
from http.server import ThreadingHTTPServer

import pytest

from helpers import ADMIN_PW
from panel import api
from panel.brand import contrast_fg

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 40
SVG = b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 10 10"><rect width="10" height="10" fill="#123456"/></svg>'


def b64(b):
    return base64.b64encode(b).decode()


def test_defaults_and_set(panel, admin):
    b = panel.brand()
    assert b["name"] == "Terabits Panel" and b["logo"] == "" and not b["custom"]
    r = panel.brand_set(admin, {"name": "Acme Deploy", "color": "#1D4ED8", "tagline": "Plataforma interna", "footer": "TI: ti@acme.com"})
    assert r["name"] == "Acme Deploy" and r["color"] == "#1D4ED8" and r["fg"] == "#ffffff" and r["custom"]
    assert "Acme Deploy" in panel.brand_head() and "--acc:#1D4ED8" in panel.brand_head()


def test_validation(panel, admin):
    for bad in ({"name": ""}, {"name": "x" * 41}, {"color": "azul"}, {"color": "#FFFF00"}, {"logo_mode": "x"}, {"tagline": "y" * 141}):
        with pytest.raises(Exception):
            panel.brand_set(admin, bad)


def test_html_in_name_is_escaped(panel, admin):
    panel.brand_set(admin, {"name": '<script>alert(1)</script>'})
    h = panel.brand_head()
    assert "<script>" not in h and "&lt;script&gt;" in h


def test_logo_upload_formats_and_limits(panel, admin):
    r = panel.brand_logo_set(admin, b64(PNG), "logo.png")
    assert r["logo"].startswith("/brand/logo?v=")
    raw, ct = panel.brand_logo_file()
    assert ct == "image/png" and raw == PNG
    panel.brand_logo_set(admin, "data:image/svg+xml;base64," + b64(SVG))
    assert panel.brand_logo_file()[1] == "image/svg+xml"
    assert len(list((panel.cfg.data_dir / "brand").glob("logo.*"))) == 1
    with pytest.raises(Exception):
        panel.brand_logo_set(admin, b64(b"MZ not an image"))
    with pytest.raises(Exception):
        panel.brand_logo_set(admin, b64(PNG + b"\0" * 400_000))


@pytest.mark.parametrize("evil", [
    b'<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script></svg>',
    b'<svg xmlns="http://www.w3.org/2000/svg" onload="alert(1)"></svg>',
    b'<svg xmlns="http://www.w3.org/2000/svg"><a href="javascript:alert(1)"><rect/></a></svg>',
    b'<svg xmlns="http://www.w3.org/2000/svg"><image href="http://evil.example/x.png"/></svg>',
    b'<svg xmlns="http://www.w3.org/2000/svg"><foreignObject><div/></foreignObject></svg>',
    b'<!DOCTYPE svg [<!ENTITY a "aaaa">]><svg xmlns="http://www.w3.org/2000/svg"/>',
])
def test_svg_with_active_content_is_rejected(panel, admin, evil):
    with pytest.raises(Exception):
        panel.brand_logo_set(admin, b64(evil))


def test_only_admin_and_reset(panel, admin):
    panel.create_user(admin, "dev1", "Senha-Dev-123", "dev")
    dev = panel.auth(panel.login("dev1", "Senha-Dev-123")[0])
    with pytest.raises(Exception):
        panel.brand_set(dev, {"name": "X"})
    with pytest.raises(Exception):
        panel.brand_logo_set(dev, b64(PNG))
    panel.brand_set(admin, {"name": "Acme", "color": "#B91C1C"})
    panel.brand_logo_set(admin, b64(PNG))
    r = panel.brand_reset(admin)
    assert r["name"] == "Terabits Panel" and r["logo"] == "" and not r["custom"]
    assert panel.brand_logo_file() is None
    assert any(a["action"].startswith("marca.") for a in panel.db.q("SELECT action FROM audit"))


def test_contrast():
    assert contrast_fg("#0F766E") == "#ffffff" and contrast_fg("#F59E0B") == "#111418"


def test_http_logo_index_and_status_page(panel, admin):
    srv = ThreadingHTTPServer(("127.0.0.1", 0), api.make_handler(panel))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_address[1]}"
    try:
        panel.brand_set(admin, {"name": "Acme Deploy", "color": "#1D4ED8"})
        panel.brand_logo_set(admin, b64(SVG))
        pub = json.loads(urllib.request.urlopen(base + "/api/brand").read())   # sem login: a tela de entrada precisa
        assert pub["name"] == "Acme Deploy"
        r = urllib.request.urlopen(base + pub["logo"])
        assert r.headers["Content-Type"] == "image/svg+xml" and "sandbox" in r.headers["Content-Security-Policy"]
        idx = urllib.request.urlopen(base + "/").read().decode()
        assert "<title>Acme Deploy</title>" in idx and "--acc:#1D4ED8" in idx and "<!--BRAND-->" not in idx
        # upload só com token de admin
        req = urllib.request.Request(base + "/api/brand", method="PUT", data=b'{"name":"x"}', headers={"Content-Type": "application/json"})
        with pytest.raises(urllib.error.HTTPError) as ei:
            urllib.request.urlopen(req)
        assert ei.value.code == 401
        c = panel.client_create(admin, {"name": "Cliente Teste"})
        html = urllib.request.urlopen(base + c["status_path"]).read().decode()
        assert "Acme Deploy" in html
    finally:
        srv.shutdown()
