"""O painel e o Grafana no IP da máquina, por HTTPS. Os testes usam 127.0.0.2 como se fosse o IP da rede."""
import gc
import json
import socket
import ssl
import threading
import time
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest
from cryptography import x509

from helpers import new_app
from panel import lan
from panel.api import serve
from panel.service import PanelError

IP, OTHER = "127.0.0.2", "127.0.0.3"


@pytest.fixture
def ip(monkeypatch):
    now = {"ip": IP}
    monkeypatch.setattr(lan, "machine_ip", lambda: now["ip"])
    monkeypatch.setattr(lan, "machine_ips", lambda: [IP, OTHER])
    monkeypatch.setattr(lan, "SEEN_SECONDS", -1)
    return now


class Stay(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a): return None


def fetch(url, ca=None):
    ctx = ssl.create_default_context(cafile=str(ca)) if ca else None
    with urllib.request.build_opener(urllib.request.ProxyHandler({}), urllib.request.HTTPSHandler(context=ctx)).open(url, timeout=5) as r:
        return r.status, dict(r.headers), r.read()


@pytest.fixture
def doors(panel, ip):
    """O painel atendendo em 127.0.0.1, como na partida, e a rede local pronta para ligar."""
    srv = serve(panel, port=0)
    panel.cfg.port = srv.server_port
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    for _ in range(100):
        if srv.loop:
            break
        time.sleep(0.05)
    panel._lan_lock, panel.lan_front = threading.Lock(), lan.Front(srv)
    yield panel
    panel.lan_front.stop()
    srv.shutdown()
    srv.server_close()


def test_the_panel_opens_on_the_ip_only_with_https_and_the_old_address_stays(doors, admin):
    p = doors
    p.db.set_setting("public_url", f"http://127.0.0.1:{p.cfg.port}")
    v = p.lan_save(admin, {"on": True})
    assert v["url"] == f"https://{IP}:{p.cfg.port}" and p.db.setting("public_url") == v["url"] and not v["why"]
    ca = p.lan_dir / "autoridade.crt"
    status, head, _ = fetch(v["url"] + "/healthz", ca)
    assert status == 200 and "strict-transport-security" not in {k.lower() for k in head}
    assert fetch(f"http://127.0.0.1:{p.cfg.port}/healthz")[0] == 200
    with pytest.raises(urllib.error.HTTPError) as moved:         # quem digita sem https:// é mandado para lá, e não recebe nada sem cifra
        urllib.request.build_opener(urllib.request.ProxyHandler({}), Stay()).open(f"http://{IP}:{p.cfg.port}/x?a=1", timeout=5)
    assert moved.value.code == 308 and moved.value.headers["Location"] == f"https://{IP}:{p.cfg.port}/x?a=1"
    _, head, body = fetch(f"http://127.0.0.1:{p.cfg.port}/certificado.crt")
    assert body == ca.read_bytes() and b"PRIVATE" not in body and {k.lower(): v for k, v in head.items()}["content-type"].startswith("application/x-x509-ca-cert")
    off = p.lan_save(admin, {"on": False})
    assert not off["on"] and p.db.setting("public_url") == f"http://127.0.0.1:{p.cfg.port}"
    with pytest.raises((urllib.error.URLError, OSError)):
        fetch(v["url"] + "/healthz", ca)
    with pytest.raises(urllib.error.HTTPError):
        fetch(f"http://127.0.0.1:{p.cfg.port}/certificado.crt")


def test_a_new_ip_moves_the_door_and_the_certificate_but_keeps_the_authority(doors, admin, ip):
    p = doors
    p.lan_save(admin, {"on": True})
    ca = (p.lan_dir / "autoridade.crt").read_bytes()
    ip["ip"] = OTHER
    p.lan_sync()
    assert fetch(f"https://{OTHER}:{p.cfg.port}/healthz", p.lan_dir / "autoridade.crt")[0] == 200 and (p.lan_dir / "autoridade.crt").read_bytes() == ca
    assert p.db.setting("public_url") == "" or OTHER in p.db.setting("public_url")
    with pytest.raises((urllib.error.URLError, OSError)):
        fetch(f"https://{IP}:{p.cfg.port}/healthz", p.lan_dir / "autoridade.crt")


def test_a_chosen_address_is_never_replaced(doors, admin):
    doors.db.set_setting("public_url", "https://painel.empresa.com.br")
    doors.lan_save(admin, {"on": True})
    doors.lan_save(admin, {"on": False})
    assert doors.db.setting("public_url") == "https://painel.empresa.com.br"


def test_grafana_goes_along_and_programs_without_a_password_do_not(doors, admin):
    class G(BaseHTTPRequestHandler):
        def log_message(self, *a): pass

        def do_GET(self):
            body = json.dumps({"host": self.headers["Host"]}).encode()
            self.send_response(200); self.send_header("Content-Length", str(len(body))); self.end_headers(); self.wfile.write(body)
    g = HTTPServer(("127.0.0.1", 0), G)
    threading.Thread(target=g.serve_forever, daemon=True).start()
    try:
        doors.db.set_setting("grafana_url", f"http://127.0.0.1:{g.server_port}")
        doors.db.set_setting("prometheus_url", "http://127.0.0.1:9090")
        v = doors.lan_save(admin, {"on": True})
        assert v["grafana"] == f"https://{IP}:{g.server_port}" and set(doors.lan_front.doors) == {(IP, doors.cfg.port), (IP, g.server_port)}
        assert json.loads(fetch(v["grafana"] + "/", doors.lan_dir / "autoridade.crt")[2]) == {"host": f"{IP}:{g.server_port}"}
    finally:
        g.shutdown()


def test_a_busy_port_is_explained(doors, admin):
    with socket.create_server((IP, doors.cfg.port)):
        v = doors.lan_save(admin, {"on": True})
        assert "não abriu" in v["why"] and not v["url"] and not doors.db.setting("lan_url")
    doors.lan_sync()
    assert doors.lan_view()["url"]


def test_only_on_a_private_network_and_only_for_admins(panel, admin, ip):
    ip["ip"] = "203.0.113.9"
    with pytest.raises(PanelError, match="é da internet"):
        panel.lan_save(admin, {"on": True})
    ip["ip"] = ""
    assert panel.lan_view()["why"] == lan.WHY_NONE
    ip["ip"] = IP
    with pytest.raises(PanelError):
        panel.lan_save({**admin, "role": "dev"}, {"on": True})
    panel.cfg.bind = "0.0.0.0"
    assert "PANEL_BIND" in panel.lan_view()["why"]


def test_the_authority_is_limited_to_local_addresses_and_files_are_private(tmp_path):
    cert, key, new = lan.ensure_cert(tmp_path / "tls", "192.168.0.10")
    assert new and lan.ensure_cert(tmp_path / "tls", "192.168.0.10")[2] is False and lan.ensure_cert(tmp_path / "tls", "192.168.0.11")[2] is True
    ca = x509.load_pem_x509_certificate((tmp_path / "tls" / "autoridade.crt").read_bytes())
    limits = ca.extensions.get_extension_for_class(x509.NameConstraints)
    assert limits.critical and "192.168.0.0/16" in [str(n.value) for n in limits.value.permitted_subtrees]
    assert all(f.stat().st_mode & 0o077 == 0 for f in (tmp_path / "tls").iterdir())
    assert len(lan.fingerprint(tmp_path / "tls").split(":")) == 32 and lan.fingerprint(tmp_path) == ""


def test_a_certificate_near_the_end_is_replaced(tmp_path, monkeypatch):
    monkeypatch.setattr(lan, "CERT_DAYS", 20)
    lan.ensure_cert(tmp_path, "10.0.0.2")
    monkeypatch.setattr(lan, "CERT_DAYS", 390)
    assert lan.ensure_cert(tmp_path, "10.0.0.2")[2] is True


def test_machine_ip_can_be_chosen_and_is_never_loopback(monkeypatch):
    monkeypatch.setenv("PANEL_LAN_IP", "192.168.7.7")
    assert lan.machine_ip() == "192.168.7.7"
    monkeypatch.delenv("PANEL_LAN_IP")
    assert not lan.machine_ip().startswith("127.")


def test_apps_open_on_the_ip_by_the_general_choice_or_their_own(doors, admin, repo):
    p, aid = doors, new_app(doors, admin, repo)
    before = p.app_view(p.get_app(aid))["url"]
    p.start_deploy("teste", aid)
    assert p.wait_idle(40)
    p.lan_save(admin, {"on": True})
    port, ca = p.get_app(aid)["host_port"], p.lan_dir / "autoridade.crt"
    v = p.app_view(p.get_app(aid))
    assert before == f"http://127.0.0.1:{port}" and v["url"] == f"https://{IP}:{port}" and v["lan"]["on"]
    assert fetch(v["url"] + "/health", ca)[0] == 200 and fetch(f"http://{IP}:{port}/health")[0] == 200         # outro programa pode não aceitar o certificado
    assert p.app_lan_save(admin, aid, "0")["on"] is False and p.app_view(p.get_app(aid))["url"] == before
    with pytest.raises((urllib.error.URLError, OSError)):
        fetch(f"http://{IP}:{port}/health")
    p.lan_save(admin, {"apps": False})
    assert p.app_lan_save(admin, aid, "")["on"] is False and p.app_lan_save(admin, aid, "1")["on"] is True
    p.db.x("UPDATE apps SET access_user='ana' WHERE id=?", (aid,))
    p.lan_sync()
    assert set(p.lan_front.doors) == {(IP, p.cfg.port)}         # a senha é pedida no domínio; pela porta ninguém pediria
    with pytest.raises(PanelError, match="senha"):
        p.app_lan_save(admin, aid, "1")


def test_replicas_share_the_connections_and_a_dead_one_is_skipped(doors):
    class Who(BaseHTTPRequestHandler):
        def log_message(self, *a): pass

        def do_GET(self):
            body = str(self.server.server_port).encode()
            self.send_response(200); self.send_header("Content-Length", str(len(body))); self.end_headers(); self.wfile.write(body)
    two = [HTTPServer(("127.0.0.1", 0), Who) for _ in range(2)]
    [threading.Thread(target=s.serve_forever, daemon=True).start() for s in two]
    with socket.create_server(("127.0.0.1", 0)) as s:
        dead = s.getsockname()[1]
    ports = [s.server_port for s in two]
    doors.lan_front.open((IP, ports[0]), [*ports, dead], True)
    got = [int(fetch(f"http://{IP}:{ports[0]}/")[2]) for _ in range(9)]
    assert set(got) == set(ports)
    [s.shutdown() for s in two]


def test_a_slow_answer_is_not_lost_when_python_cleans_the_memory(doors):
    class Slow(BaseHTTPRequestHandler):
        def log_message(self, *a): pass

        def do_GET(self):
            for _ in range(3):
                time.sleep(0.1)
                gc.collect()
            self.send_response(200); self.send_header("Content-Length", "2"); self.end_headers(); self.wfile.write(b"ok")
    srv = HTTPServer(("127.0.0.1", 0), Slow)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    doors.lan_front.open((IP, srv.server_port), [srv.server_port], True)
    assert [fetch(f"http://{IP}:{srv.server_port}/")[2] for _ in range(3)] == [b"ok"] * 3
    srv.shutdown()


def test_the_ip_can_be_chosen_among_the_ones_of_this_machine(doors, admin):
    assert doors.lan_save(admin, {"on": True, "ip": OTHER})["url"].startswith(f"https://{OTHER}:")
    with pytest.raises(PanelError, match="desta máquina"):
        doors.lan_save(admin, {"ip": "192.168.9.9"})
    assert doors.lan_save(admin, {"ip": ""})["ip"] == IP
