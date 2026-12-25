"""Marca OpsHub (logo padrão) e economia de recursos: gzip/ETag, modo econômico, uma sondagem por réplica e pragmas do SQLite."""
import gzip
import threading
import time
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

import pytest

from helpers import deploy, new_app
from panel.api import make_handler

STATIC = Path(__file__).resolve().parents[2] / "panel" / "static"


@pytest.fixture
def base(panel):
    srv = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(panel))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_port}"
    srv.shutdown()
    srv.server_close()


def get(url, **headers):
    class NoRedirect(urllib.request.HTTPErrorProcessor):
        pass
    req = urllib.request.Request(url, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return r.status, dict(r.headers), r.read()
    except urllib.error.HTTPError as e:
        return e.code, dict(e.headers), e.read()


# ------------------------------------------------------------------ marca
def test_default_brand_is_opshub_with_logo(panel, admin, base):
    b = panel.brand()
    assert b["name"] == "OpsHub" and b["logo"] == "" and not b["custom"]
    assert b["logo_url"] == "/img/opshub-96.png" and b["hero_url"] == "/img/opshub-320.png" and b["color"] == "#3F6AE0"
    st, hdr, body = get(base + b["logo_url"])
    assert st == 200 and hdr["Content-Type"] == "image/png" and body[:8] == b"\x89PNG\r\n\x1a\n"
    assert get(base + b["hero_url"])[0] == 200
    html = get(base + "/")[2].decode()
    assert "<title>OpsHub</title>" in html and 'href="/img/opshub-64.png"' in html and "/css/tokens.css" in html and "/js/main.js" in html


def test_custom_brand_still_editable_and_logo_overrides_default(panel, admin):
    png = (STATIC / "img" / "opshub-64.png").read_bytes()
    import base64
    r = panel.brand_logo_set(admin, base64.b64encode(png).decode(), "x.png")
    assert r["logo_url"].startswith("/brand/logo?v=") and r["hero_url"] == r["logo_url"]
    panel.brand_set(admin, {"name": "Minha Marca", "color": "#7c3aed"})
    assert panel.brand()["name"] == "Minha Marca" and panel.brand()["custom"]
    r = panel.brand_reset(admin)
    assert r["name"] == "OpsHub" and r["logo_url"] == "/img/opshub-96.png"


# ------------------------------------------------------------------ HTTP: gzip e cache
def test_static_gzip_etag_and_304(base):
    raw = (STATIC / "js" / "main.js").read_bytes()
    st, hdr, body = get(base + "/js/main.js", **{"Accept-Encoding": "gzip"})
    assert st == 200 and hdr["Content-Encoding"] == "gzip" and gzip.decompress(body) == raw and len(body) < len(raw) / 2
    etag = hdr["ETag"]
    assert "must-revalidate" in hdr["Cache-Control"] and hdr["Vary"] == "Accept-Encoding"
    st, hdr, body = get(base + "/js/main.js", **{"If-None-Match": etag})
    assert st == 304 and body == b""
    st, hdr, body = get(base + "/js/main.js")                                   # sem Accept-Encoding: sem gzip
    assert st == 200 and "Content-Encoding" not in hdr and body == raw
    assert get(base + "/js/main.js", **{"If-None-Match": '"outro"'})[0] == 200


def test_api_json_gzip_only_when_big_and_asked(panel, admin, base):
    import json
    tok = json.loads(urllib.request.urlopen(urllib.request.Request(base + "/api/login", data=json.dumps({"username": "admin", "password": "Admin-Teste-123"}).encode(),
                                                                     headers={"Content-Type": "application/json"})).read())["token"]
    st, hdr, body = get(base + "/api/overview", Authorization=f"Bearer {tok}", **{"Accept-Encoding": "gzip"})
    assert st == 200 and hdr["Cache-Control"] == "no-store" and "Content-Encoding" not in hdr       # pequeno: não compensa comprimir
    st, hdr, body = get(base + "/api/audit", Authorization=f"Bearer {tok}", **{"Accept-Encoding": "gzip"})
    big = json.loads(gzip.decompress(body) if hdr.get("Content-Encoding") == "gzip" else body)
    assert st == 200 and isinstance(big, list)


# ------------------------------------------------------------------ modo econômico
def test_eco_factor(panel):
    panel.cfg.eco_idle_factor = 3
    assert panel.eco_factor() == 3                                   # ninguém usando
    panel.touch()
    assert panel.eco_factor() == 1                                   # alguém usando agora
    panel._last_activity = time.time() - 301
    assert panel.eco_factor() == 3
    panel.set_alert("app.down:1", True, "critical", "x", "y")
    assert panel.eco_factor() == 1                                   # incidente crítico aberto: monitoramento na velocidade normal
    panel.set_alert("app.down:1", False)
    panel.cfg.eco_idle_factor = 1
    assert panel.eco_factor() == 1                                   # PANEL_ECO_IDLE_FACTOR=1 desliga o modo


def test_authenticated_api_marks_activity_but_webhooks_do_not(panel, admin, base):
    import json
    panel._last_activity = 0
    urllib.request.urlopen(urllib.request.Request(base + "/api/login", data=json.dumps({"username": "admin", "password": "Admin-Teste-123"}).encode(), headers={"Content-Type": "application/json"})).read()
    assert panel._last_activity == 0                                 # login sozinho (sem Authorization) não conta
    tok = panel.login("admin", "Admin-Teste-123")[0]
    get(base + "/api/me", Authorization=f"Bearer {tok}")
    assert time.time() - panel._last_activity < 5
    panel._last_activity = 0
    get(base + "/api/webhooks/github/1")
    assert panel._last_activity == 0


def test_sample_probes_each_replica_once(panel, admin, repo, engine, monkeypatch):
    aid = new_app(panel, admin, repo)
    deploy(panel, aid)
    calls = []
    orig = panel._probe
    monkeypatch.setattr(panel, "_probe", lambda a, pl: calls.append(pl["name"]) or orig(a, pl))
    panel.sample_once()
    assert len(calls) == 1                                           # antes eram 2 sondagens por réplica a cada ciclo
    assert panel.db.one("SELECT COUNT(*) n FROM ctr_samples WHERE kind='app'")["n"] >= 1


def test_sqlite_pragmas(panel):
    c = panel.db.conn
    assert c.execute("PRAGMA journal_mode").fetchone()[0] == "wal" and c.execute("PRAGMA synchronous").fetchone()[0] == 1
    assert c.execute("PRAGMA temp_store").fetchone()[0] == 2


def test_backup_slot_nunca_repete_nome(panel, monkeypatch):
    """Dois backups no mesmo milissegundo não podem gerar o mesmo arquivo (o pre-restore apagaria o original)."""
    import time as _t
    monkeypatch.setattr(_t, "time", lambda: 1_800_000_000.123)
    nomes = set()
    for _ in range(3):
        bid, path = panel._slot("database", 1, "cache", "manual", "admin", "rdb")
        path.write_text("x")
        nomes.add(path.name)
    assert len(nomes) == 3


def test_background_returns_to_normal_pace_when_someone_opens_the_panel(panel, monkeypatch):
    """Ocioso, a coleta espera N voltas; com alguém usando ela retoma na volta seguinte, e uma falha fica no log sem parar a rotina."""
    calls, seen, waits = [], [], []

    class Stop:
        def wait(self, every):
            waits.append(every)
            if len(waits) == 2:
                panel.touch()          # alguém abriu o painel no meio da espera longa
            seen.append(len(calls))
            return len(waits) > 4

    def sample_once():
        calls.append(1)
        raise RuntimeError("falha de coleta")
    panel.cfg.eco_idle_factor, panel._last_activity, panel.stop_flag = 10, 0, Stop()
    monkeypatch.setattr(panel, "sample_once", sample_once)

    class Now:
        def __init__(self, target, args, daemon): self.run = (lambda: target(*args)) if args[0] is sample_once else (lambda: None)
        def start(self): self.run()
    monkeypatch.setattr("panel.background.threading.Thread", Now)
    panel.start_background()
    assert seen == [0, 0, 1, 2, 3]
    assert "rotina sample_once falhou" in (panel.cfg.logs_dir / "panel.log").read_text()
