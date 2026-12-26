"""O servidor HTTP: conexão reaproveitada com segurança e interface guardada pelo navegador."""
import http.client
import re
import socket
import threading
import time

import pytest

from helpers import ADMIN_PW
from panel.api import serve


@pytest.fixture
def server(panel):
    srv = serve(panel, "127.0.0.1", 0)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield srv
    srv.shutdown()
    srv.server_close()


@pytest.fixture
def conn(server):
    c = http.client.HTTPConnection("127.0.0.1", server.server_port, timeout=10)
    yield c
    c.close()


def ask(c, method, path, body=None, **headers):
    c.request(method, path, body, headers)
    r = c.getresponse()
    return r, r.read()


def raw(server, data):
    with socket.create_connection(("127.0.0.1", server.server_port), timeout=5) as s:
        s.sendall(data)
        out = b""
        while chunk := s.recv(65536):
            out += chunk
    return out


def test_one_connection_serves_many_requests(conn):
    conn.connect()
    sock = conn.sock
    for path, status in (("/", 200), ("/js/main.js", 200), ("/healthz", 200), ("/api/apps", 401), ("/api/nada", 404), ("/api/webhooks/github/1", 404)):
        assert ask(conn, "GET", path)[0].status == status and conn.sock is sock, path
    assert ask(conn, "POST", "/api/login", '{"username":"admin","password":"%s"}' % ADMIN_PW)[0].status == 200 and conn.sock is sock


@pytest.mark.parametrize("headers", ["Content-Length: 5000000\r\n", "Content-Length: -5\r\n", "Content-Length: abc\r\n", "Content-Length: 1\r\nContent-Length: 40\r\n", "Transfer-Encoding: chunked\r\nContent-Length: 4\r\n"])
def test_unread_body_never_becomes_a_second_request(server, headers):
    """Se o corpo não foi lido, a conexão fecha: o que vem depois não pode ser entendido como outro pedido (request smuggling)."""
    out = raw(server, f"POST /api/login HTTP/1.1\r\nHost: x\r\n{headers}\r\nGET /healthz HTTP/1.1\r\nHost: x\r\n\r\n".encode())
    assert out.count(b"HTTP/1.1 ") == 1 and out.startswith((b"HTTP/1.1 400", b"HTTP/1.1 413")) and b"connection: close" in out.lower()


def test_csrf_refusal_and_body_on_get_close_the_connection(server):
    for first in ("POST /api/apps HTTP/1.1\r\nCookie: tb_session=" + "a" * 43 + "\r\n", "GET /js/main.js HTTP/1.1\r\n"):
        out = raw(server, f"{first}Host: x\r\nContent-Length: 40\r\n\r\nGET /healthz HTTP/1.1\r\nHost: x\r\n\r\n1234567890".encode())
        assert out.count(b"HTTP/1.1 ") == 1, first


def test_interface_is_versioned_and_cached_forever(conn):
    r, html = ask(conn, "GET", "/")
    html = html.decode()
    main = re.search(r'src="(/v/[0-9a-f]{12}/js/main\.js)"', html).group(1)
    assert r.getheader("Cache-Control") == "no-cache" and html.count("modulepreload") > 50 and 'href="/css/tokens.css"' not in html
    r, body = ask(conn, "GET", main)
    assert r.status == 200 and "immutable" in r.getheader("Cache-Control") and b"import" in body
    r, _ = ask(conn, "GET", "/v/000000000000/js/main.js")          # página antiga aberta durante uma atualização: funciona, mas não fica guardada
    assert r.status == 200 and "immutable" not in r.getheader("Cache-Control")
    for bad in ("/v/000000000000/../../../etc/passwd", "/../api.py", "/js/%2e%2e/%2e%2e/api.py"):
        assert b"<!doctype html>" in ask(conn, "GET", bad)[1]


def test_answers_do_not_wait_for_the_network_to_fill_a_packet(conn):
    """Sem TCP_NODELAY, cada resposta em uma conexão reaproveitada esperava 40 ms."""
    times = []
    for _ in range(15):
        begin = time.perf_counter()
        ask(conn, "GET", "/healthz")
        times.append(time.perf_counter() - begin)
    assert sorted(times)[7] < 0.03


def test_someone_who_connects_and_says_nothing_is_disconnected(panel, monkeypatch):
    monkeypatch.setattr("panel.web.server.IDLE_SECONDS", 1)
    srv = serve(panel, "127.0.0.1", 0)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        assert raw(srv, b"") == b"" and raw(srv, b"GET / HTTP/1.1\r\nHost:") == b""
    finally:
        srv.shutdown()
        srv.server_close()
