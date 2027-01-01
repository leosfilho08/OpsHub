"""Aviso de queda da Opsteira: visitas ao serviço de fora, com um servidor HTTP de verdade no lugar dele."""
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from panel import heartbeat
from panel.db import SEALED_SETTINGS
from panel.errors import PanelError


@pytest.fixture
def outside(monkeypatch):
    """O serviço de fora. Mora neste computador, então a recusa de endereço local fica desligada."""
    class H(BaseHTTPRequestHandler):
        seen, code = [], 200

        def do_GET(self):
            H.seen.append(self.path)
            self.send_response(H.code)
            if H.code == 302:
                self.send_header("Location", "/login")
            self.end_headers()

        def log_message(self, *a):
            pass
    srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    monkeypatch.setattr(heartbeat, "local_address", lambda u: False)
    H.url = f"http://127.0.0.1:{srv.server_port}/segredo-abc"
    yield H
    srv.shutdown()
    srv.server_close()


@pytest.fixture
def clock(monkeypatch):
    now = [1_000_000.0]
    monkeypatch.setattr("panel.heartbeat.time.time", lambda: now[0])
    return now


def test_visits_on_time_and_only_while_healthy(panel, admin, outside, clock, monkeypatch):
    panel.heartbeat_tick()
    assert not outside.seen and not panel.heartbeat_view(admin)["on"]
    panel.heartbeat_save(admin, {"url": outside.url, "every": 5})
    assert outside.seen == ["/segredo-abc"]
    clock[0] += 299
    panel.heartbeat_tick()
    assert len(outside.seen) == 1
    clock[0] += 1
    panel.heartbeat_tick()
    assert len(outside.seen) == 2
    clock[0] += 300
    monkeypatch.setattr(panel, "ready_state", lambda: {"db": True, "disk": False})      # painel doente: para de visitar, e quem está fora avisa
    panel.heartbeat_tick()
    assert len(outside.seen) == 2
    view = panel.heartbeat_view(admin)
    assert view["on"] and view["where"] == "127.0.0.1" and "segredo" not in json.dumps(view) and "heartbeat_url" in SEALED_SETTINGS


def test_three_failures_warn_and_one_success_closes(panel, admin, outside, clock):
    panel.heartbeat_save(admin, {"url": outside.url, "every": 1})
    outside.code = 500
    for n in (1, 2, 3):
        clock[0] += 60
        panel.heartbeat_tick()
        assert len(panel.alerts()["active"]) == (n == 3)
    alert = panel.alerts()["active"][0]
    assert "código 500" in alert["detail"] and "segredo" not in alert["detail"] and panel.heartbeat_view(admin)["error"]
    outside.code = 200
    clock[0] += 60
    panel.heartbeat_tick()
    assert not panel.alerts()["active"] and not panel.heartbeat_view(admin)["error"]


def test_nothing_is_saved_when_the_test_fails(panel, admin, outside):
    for code in (404, 302):
        outside.code = code
        with pytest.raises(PanelError, match=f"código {code}"):
            panel.heartbeat_save(admin, {"url": outside.url})
    for bad, why in (({}, "cole o endereço"), ({"url": "ftp://x"}, "só http"), ({"url": outside.url, "every": 7}, "1, 5 ou 15")):
        with pytest.raises(PanelError, match=why):
            panel.heartbeat_save(admin, bad)
    assert not panel.heartbeat_view(admin)["on"]
    outside.code = 200
    panel.heartbeat_save(admin, {"url": outside.url})
    panel.heartbeat_save(admin, {"every": 15})                        # em branco mantém o endereço
    assert panel.db.setting("heartbeat_url") == outside.url and panel.heartbeat_view(admin)["every"] == 15
    panel.heartbeat_off(admin)
    assert not panel.heartbeat_view(admin)["on"]


def test_same_computer_is_refused(panel, admin):
    with pytest.raises(PanelError, match="cai junto"):
        panel.heartbeat_save(admin, {"url": "http://localhost:3001/api/push/abc"})
