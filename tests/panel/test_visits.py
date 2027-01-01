"""O que o proxy mostra quando o site não atende, o modo manutenção e a soma dos acessos."""
import json
import time

import pytest

from helpers import deploy, new_app
from panel.errors import PanelError
from panel.visits import PATHS_MAX, shape


def line(host="loja.exemplo.com", uri="/", status=200, ms=50, ts=None):
    return json.dumps({"ts": ts or time.time(), "request": {"host": host, "uri": uri}, "status": status, "duration": ms / 1000}) + "\n"


@pytest.fixture
def site(panel, admin, repo, engine):
    aid = new_app(panel, admin, repo)
    deploy(panel, aid)
    panel.set_app_domains(admin, aid, {"domain": "loja.exemplo.com", "others": [{"domain": "www.loja.exemplo.com", "redirect": False}]})
    panel.proxy_configure(admin, True, 18080, 18443)
    return aid


def caddyfile(panel):
    return (panel.cfg.data_dir / "proxy" / "Caddyfile").read_text()


def test_down_page_has_the_brand_and_cannot_break_the_file(panel, admin, site):
    assert "Voltamos já" in caddyfile(panel) and caddyfile(panel).count("import opsteira_down") == 2
    panel.brand_set(admin, {"name": "Loja } `{$HOME}` <b>"})
    text = caddyfile(panel)
    assert "Loja &#125; &#96;&#123;$HOME&#125;&#96; &lt;b&gt;" in text


def test_maintenance_replaces_the_site_and_comes_back(panel, admin, site):
    panel.set_maintenance(admin, site, True, "Volta às 15h")
    v = panel.app_view(panel.get_app(site))
    assert v["maintenance_at"] and v["maintenance_text"] == "Volta às 15h"
    assert caddyfile(panel).count("Volta às 15h") == 2 and "reverse_proxy" not in caddyfile(panel)
    since = v["maintenance_at"]
    panel.set_maintenance(admin, site, True, "Atrasou")
    assert panel.get_app(site)["maintenance_at"] == since
    panel.set_maintenance(admin, site, False)
    assert "Atrasou" not in caddyfile(panel) and "reverse_proxy" in caddyfile(panel)
    assert panel.get_app(site)["maintenance_text"] == "Atrasou"         # fica pronto para a próxima
    with pytest.raises(PanelError, match="400 caracteres"):
        panel.set_maintenance(admin, site, True, "x" * 401)


def test_maintenance_needs_a_domain_and_the_proxy(panel, admin, repo):
    aid = new_app(panel, admin, repo)
    with pytest.raises(PanelError, match="cadastre um domínio"):
        panel.set_maintenance(admin, aid, True)
    panel.set_app_domains(admin, aid, {"domain": "a.exemplo.com", "others": []})
    with pytest.raises(PanelError, match="ligue-o em Rede"):
        panel.set_maintenance(admin, aid, True)


def test_a_refused_change_is_undone(panel, admin, site, engine, monkeypatch):
    monkeypatch.setattr(engine, "reload_proxy", lambda: (False, "erro no arquivo"))
    with pytest.raises(PanelError, match="nada mudou"):
        panel.set_maintenance(admin, site, True)
    assert not panel.get_app(site)["maintenance_at"]


@pytest.mark.parametrize("path,same", [("/pedidos/123?token=x", "/pedidos/:id"), ("/u/3f2b8a52-1c1e-4d7a-9a55-0a1b2c3d4e5f/fotos", "/u/:id/fotos"), ("/assets/app.9f8e.js", "(arquivos do site)"),
                                       ("/blog/como-publicar-um-site-com-docker", "/blog/como-publicar-um-site-com-docker"), ("", "/")])
def test_pages_are_grouped(path, same):
    assert shape(path) == same


def test_visits_are_summed_once_and_only_for_known_addresses(panel, admin, site, engine):
    log = engine.shared["proxy"]
    log["log"] = (line(uri="/lenta", ms=900) * 3 + line(uri="/p/1") + line(host="www.loja.exemplo.com:443", uri="/p/2", status=500) + line(status=404, uri="/x") + line(host="outro.com") + "lixo\n").encode() + b'{"ts": 1'
    panel.visits_tick()
    panel.visits_tick()
    v = panel.app_visits(site, 24)
    assert (v["hits"], v["err4"], v["err5"], len(v["points"])) == (6, 1, 1, 24) and v["points"][-1]["hits"] + v["points"][-2]["hits"] == 6
    assert v["slow"][0]["path"] == "/lenta" and v["slow"][0]["ms"] == 900 and v["failing"][0] == {"path": "/p/:id", "hits": 2, "err5": 1, "ms": 50.0, "ms_max": 50.0}
    log["log"] = log["log"][:log["log"].rfind(b'{"ts": 1')] + line(uri="/depois").encode()          # a linha pela metade chega inteira na volta seguinte
    panel._visits_at = None                 # o painel reiniciou: continua de onde parou
    panel.visits_tick()
    assert panel.app_visits(site)["hits"] == 7


def test_too_many_different_pages_do_not_fill_the_database(panel, site, engine):
    engine.shared["proxy"]["log"] = "".join(line(uri=f"/pagina-{'a' * (i % 7)}{chr(97 + i % 26)}{chr(97 + i // 26)}") for i in range(400)).encode()
    panel.visits_tick()
    n = panel.db.one("SELECT COUNT(*) n, SUM(hits) h FROM app_pages WHERE app_id=?", (site,))
    assert n["n"] <= PATHS_MAX + 1 and n["h"] == 400
    panel.db.x("UPDATE app_visits SET hour=1")
    panel.db.x("UPDATE app_pages SET day=1")
    panel.visits_cleanup()
    assert not panel.db.one("SELECT 1 FROM app_visits UNION ALL SELECT 1 FROM app_pages")
