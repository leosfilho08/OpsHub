"""Validade do HTTPS: quem é conferido, quando avisa e a leitura de verdade em um servidor com TLS."""
import datetime as dt
import shutil
import socket
import ssl
import subprocess
import threading

import pytest
from helpers import deploy, new_app

from panel.certwatch import DAY, RECHECK, RETRY, read_certificate

NOW = 1_800_000_000.0


@pytest.fixture
def site(panel, admin, repo, engine):
    """Uma aplicação publicada com domínio, atrás do proxy ligado."""
    aid = new_app(panel, admin, repo)
    deploy(panel, aid)
    panel.proxy_configure(admin, True, 8080, 8443)
    panel.update_app(admin, aid, {"domain": "loja.exemplo.com.br"})
    asked = []
    panel.answer = {"ok": True, "issuer": "Let's Encrypt", "issued_at": NOW - 10 * DAY, "expires_at": NOW + 80 * DAY}
    panel.cert_fn = lambda host, ip, port: asked.append((host, ip, port)) or panel.answer
    return aid, asked


def keys(panel):
    return sorted(a["key"] for a in panel.alerts()["active"] if a["key"].startswith("cert."))


def test_proxy_is_asked_twice_a_day_and_problems_every_hour(panel, admin, site):
    aid, asked = site
    panel.certs_tick(NOW)
    panel.certs_tick(NOW + 60)
    assert asked == [("loja.exemplo.com.br", "127.0.0.1", 8443)] and not keys(panel)
    assert panel.domains_overview()["domains"][0]["cert"]["state"] == "ok"
    panel.answer = {"ok": False, "state": "unreachable", "error": "sem resposta"}
    panel.certs_tick(NOW + RECHECK)
    panel.certs_tick(NOW + RECHECK + 60)
    panel.certs_tick(NOW + RECHECK + RETRY)
    assert len(asked) == 3 and not keys(panel)                       # do proxy fora do ar já existe outro alerta
    panel.db.set_setting("public_url", "https://painel.exemplo.com.br:9443")
    panel.certs_tick(NOW + RECHECK + RETRY + 60)
    assert asked[-1] == ("painel.exemplo.com.br", "painel.exemplo.com.br", 9443)


def test_warns_two_weeks_before_then_three_days_then_expired(panel, admin, site):
    aid, _ = site
    for left, issued, expected in ((20, 70, []), (13, 77, ["cert.soon"]), (2, 88, ["cert.bad", "cert.soon"]), (80, 10, [])):
        panel.answer = {"ok": True, "issuer": "", "issued_at": NOW - issued * DAY, "expires_at": NOW + left * DAY}
        panel.certs_tick(NOW, only="loja.exemplo.com.br")
        assert keys(panel) == [f"{k}:loja.exemplo.com.br" for k in expected], left
    panel.answer = {"ok": False, "state": "invalid", "error": "o certificado venceu (certificate has expired)"}
    panel.certs_tick(NOW, only="loja.exemplo.com.br")
    alert = panel.alerts()["active"][0]
    assert alert["severity"] == "critical" and "não funciona" in alert["title"] and "portas 80 e 443" in alert["detail"]
    panel.update_app(admin, aid, {"domain": ""})
    panel.certs_tick(NOW + 1)
    assert not keys(panel) and not panel.db.q("SELECT * FROM certs")  # sem domínio, sem aviso


def test_short_certificates_and_local_names(panel, admin, site):
    aid, asked = site
    panel.answer = {"ok": True, "issuer": "", "issued_at": NOW - 3 * DAY, "expires_at": NOW + 3 * DAY}      # certificado de seis dias, na metade
    panel.certs_tick(NOW)
    assert not keys(panel)
    panel.update_app(admin, aid, {"domain": "loja.localhost"})
    panel.certs_tick(NOW + RECHECK)
    assert len(asked) == 1


def serve(cert, key):
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.load_cert_chain(cert, key)
    s = socket.create_server(("127.0.0.1", 0))

    def run():
        while True:
            try:
                c, _ = s.accept()
            except OSError:
                return
            try:
                ctx.wrap_socket(c, server_side=True).close()
            except OSError:
                pass
    threading.Thread(target=run, daemon=True).start()
    return s


@pytest.mark.skipif(not shutil.which("openssl"), reason="openssl ausente")
def test_reads_a_real_server_like_a_browser(tmp_path, monkeypatch):
    def run(*a):
        subprocess.run(["openssl", *map(str, a)], check=True, capture_output=True, cwd=tmp_path)

    def stamp(days):
        return (dt.datetime.now(dt.UTC) + dt.timedelta(days=days)).strftime("%Y%m%d%H%M%SZ")
    run("req", "-x509", "-newkey", "rsa:2048", "-nodes", "-keyout", "ca.key", "-out", "ca.pem", "-days", "30", "-subj", "/O=Turma/CN=CA de teste", "-addext", "keyUsage=critical,keyCertSign,cRLSign")
    (tmp_path / "db.txt").write_text("")
    (tmp_path / "serial").write_text("01")
    (tmp_path / "ca.cnf").write_text("[ca]\ndefault_ca=x\n[x]\ndatabase=db.txt\nserial=serial\nnew_certs_dir=.\ncertificate=ca.pem\nprivate_key=ca.key\ndefault_md=sha256\npolicy=p\nunique_subject=no\n"
                                     "[p]\ncommonName=supplied\n[v]\nsubjectAltName=DNS:loja.exemplo.com.br\nauthorityKeyIdentifier=keyid\n")
    for name, start, end in (("bom", -5, 9), ("vencido", -9, -1)):
        run("req", "-newkey", "rsa:2048", "-nodes", "-keyout", f"{name}.key", "-out", f"{name}.csr", "-subj", "/CN=loja.exemplo.com.br")
        run("ca", "-batch", "-config", "ca.cnf", "-extensions", "v", "-startdate", stamp(start), "-enddate", stamp(end), "-in", f"{name}.csr", "-out", f"{name}.pem", "-notext")
    good, old = (serve(tmp_path / f"{n}.pem", tmp_path / f"{n}.key") for n in ("bom", "vencido"))
    try:
        port, old_port = good.getsockname()[1], old.getsockname()[1]
        assert read_certificate("loja.exemplo.com.br", "127.0.0.1", port)["error"].startswith("os navegadores não confiam")
        monkeypatch.setenv("SSL_CERT_FILE", str(tmp_path / "ca.pem"))
        r = read_certificate("loja.exemplo.com.br", "127.0.0.1", port)
        assert r["ok"], r
        assert r["days"] == 8 and round((r["expires_at"] - r["issued_at"]) / DAY) == 14 and r["issuer"] == "Turma"
        assert read_certificate("outra.exemplo.com.br", "127.0.0.1", port)["error"].startswith("o certificado é de outro endereço")
        assert read_certificate("loja.exemplo.com.br", "127.0.0.1", old_port)["error"].startswith("o certificado venceu")
    finally:
        good.close()
        old.close()
    with socket.create_server(("127.0.0.1", 0)) as free:
        port = free.getsockname()[1]
    assert read_certificate("loja.exemplo.com.br", "127.0.0.1", port)["state"] == "unreachable"
