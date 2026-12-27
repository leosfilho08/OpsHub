"""De que países vêm os acessos: a tabela que vem com o painel, a soma por dia e o que nunca é guardado."""
import json
import re
import time
from pathlib import Path

import pytest

from helpers import new_app
from panel import geoip, visits
from panel.errors import PanelError
from panel.proxy import render
from test_clientaccess import http, req, token, two  # noqa: F401  (http e two são fixtures)
from test_visits import site  # noqa: F401

CODE = Path(__file__).resolve().parents[2]


@pytest.fixture(scope="module")
def table():
    return geoip.Countries()


@pytest.mark.parametrize("address, country", [("8.8.8.0", "US"), ("200.147.3.0", "BR"), ("2804:14c::", "BR"), ("::ffff:8.8.8.0", "US"), ("192.168.0.0", "local"), ("172.18.0.0", "local"),
                                              ("127.0.0.0", "local"), ("100.64.1.0", "local"), ("fd00::", "local"), ("", ""), ("não é", ""), (None, "")])
def test_the_table_knows_the_country(table, address, country):
    assert table.find(address) == country


def line(ip, host="loja.exemplo.com", ts=None):
    r = {"host": host, "uri": "/", **({"client_ip": ip} if ip else {})}
    return json.dumps({"ts": ts or time.time(), "request": r, "status": 200, "duration": 0.05})


def test_sums_by_country_and_keeps_no_address(panel, admin, site):  # noqa: F811
    panel._visits_add([line("200.147.3.0")] * 3 + [line("8.8.8.0"), line("192.168.0.0"), line(""), line("8.8.8.0", host="outro.exemplo.com")])
    panel._visits_add([line("200.147.9.0")])
    seen = panel.visits_map(1)
    assert seen["proxy"] and [(p["code"], p["hits"]) for p in seen["places"]] == [("BR", 4), ("US", 1), ("local", 1)]
    assert panel.visits_map(1, site)["places"] == seen["places"] == panel.app_visits(site)["countries"]
    dump = "\n".join(panel.db.conn.iterdump())
    assert "200.147" not in dump and "8.8.8.0" not in dump


def test_the_proxy_of_an_older_version_learns_to_write_the_place(panel, admin, site, engine):  # noqa: F811
    file = panel.cfg.data_dir / "proxy" / "Caddyfile"
    file.write_text(file.read_text().replace("client_ip ip_mask 24 48", "client_ip delete"))
    before = engine.shared["proxy"]["reloads"]
    panel._proxy_loaded = None                          # o painel acabou de reiniciar
    panel.visits_tick()
    panel.visits_tick()
    assert "ip_mask" in file.read_text() and engine.shared["proxy"]["reloads"] == before + 1


def test_period_and_cleanup(panel, admin, site):  # noqa: F811
    now = time.time()
    panel._visits_add([line("8.8.8.0", ts=now - 5 * 86400), line("200.147.3.0"), line("8.8.8.0", ts=now - 40 * 86400)])
    codes = lambda days: {p["code"] for p in panel.visits_map(days)["places"]}
    assert codes(1) == {"BR"} and codes(7) == {"BR", "US"}
    panel.visits_cleanup()
    assert panel.db.one("SELECT SUM(hits) n FROM app_countries")["n"] == 2


def test_the_table_is_only_opened_when_someone_came(panel, admin, site, monkeypatch):  # noqa: F811
    monkeypatch.setattr(geoip, "Countries", lambda: pytest.fail("abriu a tabela à toa"))
    panel._visits_add([line("")])
    panel._visits_add([line("8.8.8.0", host="ninguem.exemplo.com")])


def test_an_app_that_left_takes_its_numbers(panel, admin, repo):
    aid = new_app(panel, admin, repo)
    panel.db.x("INSERT INTO app_countries VALUES(?,?,?,?)", (aid, visits.local_day(time.time()), "BR", 1))
    panel.delete_app(admin, aid)
    assert not panel.db.q("SELECT * FROM app_countries")
    with pytest.raises(PanelError):
        panel.visits_map(7, aid)


def test_the_proxy_cuts_the_address():
    text = render([{"domain": "a.exemplo.com", "upstreams": ["a:80"]}], log="/x.log")
    assert "request>client_ip ip_mask 24 48" in text and "request>remote_ip delete" in text


def test_only_the_team_sees_every_app(http, panel, two):  # noqa: F811
    assert req(http, "GET", "/api/monitoring/visits", tok=token(panel, "dev-alfa"))[0] == 403


def test_every_country_has_a_place_and_a_flag(table):
    text = (CODE / "ui/src/globe-data.ts").read_text(encoding="utf-8")
    places = set(re.findall(r"([A-Z]{2})-?\d+,-?\d+", text))
    flags = {p.stem.upper() for p in (CODE / "panel/static/img/flags").glob("*.svg")}
    assert set(table.names) - {geoip.NOBODY} <= places == flags
    assert "CC BY" in (CODE / "docs/MANUAL-DA-PLATAFORMA.md").read_text(encoding="utf-8") and "db-ip.com" in (CODE / "ui/src/views/monitoring/visits.ts").read_text(encoding="utf-8")
