"""Rosto do catálogo: logos guardados pelo painel e descrições em português."""
import io
import json
import re

import pytest

from panel import catalogart
from panel.catalogspec import CatalogError, builtin_specs

PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 40
SVG = b"<!-- feito a mao -->\n<svg xmlns='http://www.w3.org/2000/svg'/>"


@pytest.fixture
def web(monkeypatch):
    """Internet de mentira: {endereço: conteúdo}. Guarda o que foi pedido."""
    pages, asked = {}, []

    def fetch(url, limit, allow_private=False, timeout=60):
        asked.append(url)
        if url not in pages:
            raise CatalogError("a fonte respondeu HTTP 404")
        return io.BytesIO(pages[url])
    monkeypatch.setattr(catalogart, "fetch", fetch)
    return pages, asked


def add(panel, *items, source="loja"):
    sid = panel.db.x("INSERT INTO catalog_sources(name,kind,url,enabled,builtin) VALUES(?,?,?,1,0)", (source, "portainer", "https://loja.example/" + source))
    base = dict(description="", category="", logo="", image="x/y:1", unsupported="", env=[], ports=[], volumes=[], command=None, warnings=[])
    panel._catalog_store(sid, [(catalogart.slug(i["title"]), {**base, **i}) for i in items])
    return sid


def item(panel, title, source="loja"):
    return next(i for i in panel.catalog_page(source=source)["items"] if i["title"] == title)


def logo_id(i):
    return int(re.match(r"^/api/catalog/logo/(\d+)\?v=[0-9a-f]{8}$", i["logo"])[1])


# --------------------------------------------------------------------------- textos
def test_texts_file_is_well_formed():
    lines = [x for x in catalogart.TEXTS_FILE.read_text(encoding="utf-8").splitlines() if not x.startswith("#")]
    keys = [x.partition("|")[0] for x in lines]
    assert len(keys) == len(set(keys)) > 800
    for line in lines:
        key, _, text = line.partition("|")
        assert re.fullmatch(r"[a-z0-9-]+", key) and 10 < len(text) < 160 and text.endswith("."), line


def test_portuguese_replaces_store_text_and_search_ignores_accents(panel):
    add(panel, dict(title="Adguard Home (stack)", description="Network-wide blocking"), dict(title="Coisa Nova", description="Brand **new** thing"),
        dict(title="Navidrome", description="Music server"))
    assert "Bloqueia anúncios" in item(panel, "Adguard Home (stack)")["description"]
    assert item(panel, "Coisa Nova")["description"] == "Brand new thing"          # sem tradução: fica o texto da loja
    find = lambda q: [i["title"] for i in panel.catalog_page(q, source="loja")["items"]]
    assert find("anuncios") == ["Adguard Home (stack)"] and find("NETWORK blocking") == ["Adguard Home (stack)"] and find("musicas") == ["Navidrome"]
    d = panel.catalog_item(item(panel, "Navidrome")["id"])
    assert "músicas" in d["summary"] and d["description"] == "Music server"


def test_existing_items_get_the_texts_when_the_panel_updates(panel):
    add(panel, dict(title="Navidrome", description="Music server"))
    panel.db.x("UPDATE catalog_items SET summary='', find=''")                  # como estava em quem já usava o painel
    panel.db.set_setting("catalog_texts", "versao-antiga")
    panel._catalog_init()
    assert "músicas" in item(panel, "Navidrome")["description"] and panel.catalog_page("musicas", source="loja")["total"] == 1
    assert "backup agendado" in item(panel, "PostgreSQL", "embutido")["description"]          # o texto próprio dos embutidos continua


# --------------------------------------------------------------------------- logos
def test_builtin_logos_ship_with_the_panel():
    from panel.assets import STATIC
    for key, spec in builtin_specs():
        assert catalogart.picture_type((STATIC / spec["logo"].lstrip("/")).read_bytes()) == "image/svg+xml", key


def test_logo_is_downloaded_once_and_kept(panel, web):
    pages, asked = web
    pages["https://a.example/x.png"] = PNG
    add(panel, dict(title="App X", logo="https://a.example/x.png"))
    i = item(panel, "App X")
    assert "a.example" not in json.dumps(i)                                       # o navegador nunca recebe o endereço de fora
    assert panel.catalog_logo(logo_id(i)) == (PNG, "image/png") == panel.catalog_logo(logo_id(i))
    assert asked == ["https://a.example/x.png"]


def test_missing_logo_comes_from_another_store_or_the_open_collection(panel, web):
    pages, asked = web
    pages["https://a.example/x.svg"] = SVG
    pages[catalogart.ICONS.format("app-y")] = PNG
    add(panel, dict(title="App X", logo="https://a.example/x.svg"), source="outra")
    add(panel, dict(title="App X", image="z/z:1", logo="https://a.example/sumiu.png"), dict(title="App Y (container)", image="y/y:1"))
    assert panel.catalog_logo(logo_id(item(panel, "App X"))) == (SVG, "image/svg+xml")
    assert panel.catalog_logo(logo_id(item(panel, "App Y (container)"))) == (PNG, "image/png")


def test_what_is_not_an_image_is_refused_and_not_asked_again(panel, web):
    pages, asked = web
    pages["https://a.example/x.png"] = b"<!doctype html><html><svg></svg><script>alert(1)</script>"
    add(panel, dict(title="App X", logo="https://a.example/x.png"), dict(title="App Z", image="", logo="javascript:alert(1)"))
    i = logo_id(item(panel, "App X"))
    assert panel.catalog_logo(i) is None and panel.catalog_logo(i) is None and len(asked) == 2
    assert panel.catalog_logo(logo_id(item(panel, "App Z"))) is None and "javascript:alert(1)" not in asked
    assert panel.catalog_logo(999999) is None


def test_unused_logos_are_removed_when_a_store_is_refreshed(panel, web):
    pages, _ = web
    pages.update({"https://a.example/x.png": PNG, "https://a.example/y.png": PNG})
    add(panel, dict(title="App X", logo="https://a.example/x.png"), dict(title="App Y", logo="https://a.example/y.png"))
    for t in ("App X", "App Y"):
        panel.catalog_logo(logo_id(item(panel, t)))
    panel.db.x("DELETE FROM catalog_items WHERE title='App Y'")
    panel._logos_prune()
    assert [p.name for p in panel._logo_dir().iterdir()] == [panel._logo_file("https://a.example/x.png")]


def test_http_needs_login_and_sends_a_locked_down_image(panel, web):
    import urllib.error
    import urllib.request

    from helpers import ADMIN_PW
    from test_hardening import serve
    pages, _ = web
    pages["https://a.example/x.svg"] = SVG
    add(panel, dict(title="App X", logo="https://a.example/x.svg"), dict(title="Sem Logo", image="q/q:1"))
    srv = serve(panel)
    get = lambda path, tok="": urllib.request.urlopen(urllib.request.Request(f"http://127.0.0.1:{srv.server_address[1]}{path}", headers={"Authorization": "Bearer " + tok} if tok else {}), timeout=10)
    try:
        path = item(panel, "App X")["logo"]
        with pytest.raises(urllib.error.HTTPError) as e:
            get(path)
        assert e.value.code == 401
        tok = panel.login("admin", ADMIN_PW)[0]
        with get(path, tok) as r:
            assert r.read() == SVG and r.headers["Content-Type"] == "image/svg+xml" and r.headers["X-Content-Type-Options"] == "nosniff"
            assert "sandbox" in r.headers["Content-Security-Policy"] and r.headers.get_all("Cache-Control") == ["private, max-age=604800"]
        with get(item(panel, "Sem Logo")["logo"], tok) as r:
            assert r.status == 204 and r.headers["Cache-Control"] == "no-store"
    finally:
        srv.shutdown()
        srv.server_close()
