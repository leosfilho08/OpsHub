"""Robustez para uso profissional: segredos cifrados, 2FA, sessões, proxy/IP, TLS, limites, logs, backup externo, restauração."""
import base64
import gzip
import hashlib
import hmac
import json
import os
import shutil
import sqlite3
import ssl
import subprocess
import threading
import time
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

import pytest

from helpers import ADMIN_PW, new_app
from panel import api, security, vault
from panel.config import Config
from panel.db import DB
from panel.service import Panel
from panel.vault import Vault, VaultError


# ------------------------------------------------------------------ cofre de segredos
def test_vault_roundtrip_and_tamper(tmp_path):
    v = Vault(b"k" * 32)
    t = v.seal("segredo-ç-123")
    assert t.startswith("enc:") and "segredo" not in t and v.open(t) == "segredo-ç-123"
    assert v.seal(t) == t and v.seal("") == "" and v.open("texto puro") == "texto puro"
    bad = t[:-3] + ("AAA" if not t.endswith("AAA") else "BBB")
    with pytest.raises(VaultError):
        v.open(bad)
    with pytest.raises(VaultError):
        Vault(b"x" * 32).open(t)


def old_cipher(vault, text):
    """Como as versões até a 2.4.1 cifravam quando faltava a biblioteca `cryptography`."""
    nonce, raw = os.urandom(16), text.encode()
    ct = bytes(a ^ b for a, b in zip(raw, vault._stream(nonce, len(raw))))
    tag = hmac.new(vault._k_mac, nonce + ct, hashlib.sha256).digest()
    return "enc:s1:" + base64.urlsafe_b64encode(nonce + ct + tag).decode().rstrip("=")


def test_nothing_is_sealed_without_aes(monkeypatch, tmp_path):
    v = Vault(b"z" * 32)
    old = old_cipher(v, "segredo")
    monkeypatch.setattr(vault, "AESGCM", None)
    with pytest.raises(VaultError, match="python3-cryptography"):
        v.seal("x")
    with pytest.raises(VaultError, match="python3-cryptography"):
        DB(tmp_path / "panel.db")
    assert v.open(old) == "segredo"
    with pytest.raises(VaultError):
        v.open(old[:-2] + "AA")


def test_old_cipher_is_replaced_by_aes_on_start(panel, admin, repo, tmp_path):
    app = new_app(panel, admin, repo)
    panel.set_env(admin, app, [{"key": "K", "value": "valor-ç", "secret": True}])
    panel.db.set_setting("smtp_password", "correio")
    v, db = panel.db.vault, panel.db.conn
    db.execute("UPDATE envs SET value=? WHERE key='K'", (old_cipher(v, "valor-ç"),))
    db.execute("UPDATE settings SET value=? WHERE key='smtp_password'", (old_cipher(v, "correio"),))
    aes = lambda: next(i for i in panel.readiness()["checks"] if "AES-256-GCM" in i["name"])["ok"]  # noqa: E731
    assert not aes()                    # cifrado, mas não com AES: a prontidão não pode dizer que está certo
    again = DB(panel.cfg.db_path)
    assert again.not_aes() == [] and "enc:s1:" not in "\n".join(again.conn.iterdump())
    assert again.one("SELECT value FROM envs WHERE key='K'")["value"] == "valor-ç" and again.setting("smtp_password") == "correio"
    assert aes()


def test_a_broken_value_stops_the_change_without_half_done(tmp_path):
    db = DB(tmp_path / "panel.db")
    db.set_setting("smtp_password", "ok")
    db.conn.execute("INSERT INTO envs(app_id,key,value) VALUES(1,'BOM','em texto puro')")
    db.conn.execute("INSERT INTO settings(key,value) VALUES('ai_key',?)", (old_cipher(Vault(b"x" * 32), "de outra chave"),))
    with pytest.raises(VaultError):
        db.seal_existing()
    assert db.conn.execute("SELECT value FROM envs").fetchone()[0] == "em texto puro"


@pytest.mark.parametrize("sealed", [True, False])
def test_key_change_cut_in_the_middle(tmp_path, sealed):
    """A máquina cai logo antes ou logo depois de cifrar tudo com a chave nova: nos dois casos o painel liga e lê os segredos."""
    db = DB(tmp_path / "panel.db")
    db.set_setting("smtp_password", "correio")
    new = Vault.generate_key()
    vault.write_key(tmp_path / vault.NEXT_KEY, new)
    if sealed:
        db.rekey(Vault.from_text(new))
    db.conn.close()
    assert DB(tmp_path / "panel.db").setting("smtp_password") == "correio"
    assert not (tmp_path / vault.NEXT_KEY).exists() and ((tmp_path / "master.key").read_text() == new) is sealed


def test_cli_explains_and_rotates_a_key_from_the_environment(tmp_path, monkeypatch, capsys):
    from panel import bootguard, cli
    old, new = Vault.generate_key(), Vault.generate_key()
    monkeypatch.setenv("PANEL_DATA", str(tmp_path))
    monkeypatch.setenv("PANEL_MASTER_KEY", old)
    DB(tmp_path / "panel.db").set_setting("smtp_password", "correio")
    monkeypatch.setattr("sys.argv", ["panel", "master-key", "--rotate"])
    assert cli.main(bootguard.Guard()) == 1
    monkeypatch.setenv("PANEL_NEW_MASTER_KEY", new)
    assert cli.main(bootguard.Guard()) == 0
    assert cli.main(bootguard.Guard()) == 1 and "chave mestra" in capsys.readouterr().err       # a antiga não abre mais
    monkeypatch.setenv("PANEL_MASTER_KEY", new)
    assert DB(tmp_path / "panel.db").setting("smtp_password") == "correio"


def test_secrets_are_encrypted_in_sqlite_file(panel, admin, repo):
    app = new_app(panel, admin, repo)
    panel.set_env(admin, app, [{"key": "STRIPE_KEY", "value": "sk_live_SUPERSECRETO", "secret": True}])
    db = panel.create_database(admin, "pg-teste", "postgres")
    panel.set_github_token(admin, "ghp_" + "a" * 36) if hasattr(panel, "set_github_token") else panel.db.set_setting("github_token", "ghp_" + "a" * 36)
    raw = panel.cfg.db_path.read_bytes() + b"".join(p.read_bytes() for p in panel.cfg.data_dir.glob("panel.db-*"))
    assert b"sk_live_SUPERSECRETO" not in raw and b"ghp_aaaa" not in raw
    # a leitura continua devolvendo texto puro para quem usa a API interna
    assert panel.get_env(admin, app, reveal=True)  # não quebra
    envs = {e["key"]: e["value"] for e in panel.db.q("SELECT key,value FROM envs WHERE app_id=?", (app,))}
    assert envs["STRIPE_KEY"] == "sk_live_SUPERSECRETO"
    assert panel.db.setting("github_token").startswith("ghp_")
    row = panel.db.conn.execute("SELECT value FROM envs WHERE key='STRIPE_KEY'").fetchone()[0]
    assert row.startswith("enc:")


def test_existing_plaintext_is_migrated_and_wrong_key_fails_early(tmp_path):
    f = tmp_path / "panel.db"
    db = DB(f)
    db.conn.execute("INSERT INTO apps(name,slug,repo_url,webhook_secret,git_token) VALUES('a','a','x','plano1','tok-plano')")
    db.conn.execute("INSERT INTO settings(key,value) VALUES('ai_key','sk-antigo')")
    db.conn.execute("INSERT INTO envs(app_id,key,value) VALUES(1,'K','valor-antigo')")
    assert db.conn.execute("SELECT git_token FROM apps").fetchone()[0] == "tok-plano"
    assert db.seal_existing() >= 4
    assert db.seal_existing() == 0   # idempotente
    assert db.conn.execute("SELECT value FROM envs").fetchone()[0].startswith("enc:")
    assert db.one("SELECT git_token FROM apps")["git_token"] == "tok-plano" and db.setting("ai_key") == "sk-antigo"
    db.conn.close()
    (tmp_path / "master.key").unlink()
    with pytest.raises(VaultError):
        DB(f)                        # banco cifrado sem chave: não gera outra em silêncio
    (tmp_path / "master.key").write_text(Vault.generate_key())
    with pytest.raises(VaultError):
        DB(f)                        # chave errada: falha na partida, com mensagem clara


def test_master_key_from_env(tmp_path, monkeypatch):
    k = Vault.generate_key()
    monkeypatch.setenv("PANEL_MASTER_KEY", k)
    db = DB(tmp_path / "p.db")
    assert db.key_source == "env" and not (tmp_path / "master.key").exists()
    monkeypatch.setenv("PANEL_MASTER_KEY", "curta")
    with pytest.raises(VaultError):
        DB(tmp_path / "q.db")


def test_master_key_file_permissions(panel):
    mode = (panel.cfg.data_dir / "master.key").stat().st_mode & 0o777
    assert mode == 0o600


# ------------------------------------------------------------------ 2FA
def test_totp_rfc6238_vectors():
    import base64
    secret = base64.b32encode(b"12345678901234567890").decode()
    assert security.totp_now(secret, t=59) == "287082" and security.totp_now(secret, t=1111111109) == "081804"
    assert security.totp_verify(secret, "287082", t=59) is not None
    assert security.totp_verify(secret, "287082", t=59 + 120) is None
    c = security.totp_verify(secret, "287082", t=59)
    assert security.totp_verify(secret, "287082", t=59, last=c) is None   # reutilização bloqueada


def enable_2fa(panel, user, pw=ADMIN_PW):
    s = panel.twofa_setup(user, pw)
    rec = panel.twofa_enable(user, security.totp_now(s["secret"]))
    return s["secret"], rec["recovery_codes"]


def test_2fa_login_flow_recovery_and_replay(panel, admin):
    secret, codes = enable_2fa(panel, admin)
    assert len(codes) == 10
    with pytest.raises(Exception) as e:
        panel.login("admin", ADMIN_PW)
    assert getattr(e.value, "extra", {}).get("need_2fa")
    with pytest.raises(Exception):
        panel.login("admin", ADMIN_PW, code="000000")
    now = time.time()
    code = security.totp_now(secret, now + 30)        # próximo intervalo, ainda dentro da janela
    tok, u = panel.login("admin", ADMIN_PW, code=code)
    assert u["totp"] and panel.auth(tok)
    with pytest.raises(Exception):
        panel.login("admin", ADMIN_PW, code=code)    # mesmo código não vale duas vezes
    panel.login("admin", ADMIN_PW, code=codes[0])    # código de recuperação vale uma vez
    with pytest.raises(Exception):
        panel.login("admin", ADMIN_PW, code=codes[0])
    assert panel.twofa_status(admin)["recovery_left"] == 9
    raw = panel.db.conn.execute("SELECT totp_secret FROM users WHERE username='admin'").fetchone()[0]
    assert raw.startswith("enc:") and secret not in raw


def test_2fa_wrong_codes_count_toward_lockout(panel, admin):
    enable_2fa(panel, admin)
    for _ in range(5):
        with pytest.raises(Exception):
            panel.login("admin", ADMIN_PW, ip="9.9.9.9", code="123456")
    with pytest.raises(Exception) as e:
        panel.login("admin", ADMIN_PW, ip="9.9.9.9", code="123456")
    assert "tentativas" in str(e.value)


def test_require_2fa_policy_and_disable_rules(panel, admin):
    with pytest.raises(Exception):
        panel.security_policy_set(admin, {"require_2fa": True})   # exige que o próprio admin já tenha 2FA
    secret, _ = enable_2fa(panel, admin)
    panel.security_policy_set(admin, {"require_2fa": True})
    panel.create_user(admin, "ana", "Senha-Ana-12345", "admin")
    tok, u = panel.login("ana", "Senha-Ana-12345")
    assert u["must_2fa"] and panel.auth(tok)["must_2fa"]
    with pytest.raises(Exception):
        panel.twofa_disable(admin, ADMIN_PW, security.totp_now(secret, time.time() + 30))
    panel.twofa_reset(admin, "ana")


def test_2fa_setup_requires_password_and_wrong_enable_code(panel, admin):
    with pytest.raises(Exception):
        panel.twofa_setup(admin, "senha errada")
    panel.twofa_setup(admin, ADMIN_PW)
    with pytest.raises(Exception):
        panel.twofa_enable(admin, "111111")
    assert not panel.twofa_status(admin)["enabled"]


# ------------------------------------------------------------------ sessões
def test_sessions_list_revoke_and_idle(panel, admin):
    tok2, _ = panel.login("admin", ADMIN_PW, ip="10.0.0.5", ua="Firefox")
    me = panel.auth(tok2)
    rows = panel.sessions(me)
    assert any(r["current"] for r in rows) and any(r["ip"] == "10.0.0.5" and r["ua"] == "Firefox" for r in rows)
    other = [r for r in rows if not r["current"]][0]
    panel.session_revoke(me, other["id"])
    assert len(panel.sessions(me)) == len(rows) - 1
    # inatividade
    panel.db.x("UPDATE tokens SET last_seen=? WHERE token_hash=?", (time.time() - panel.cfg.idle_minutes * 60 - 5, me["token_hash"]))
    assert panel.auth(tok2) is None


def test_password_change_revokes_other_sessions(panel, admin):
    tok_a, _ = panel.login("admin", ADMIN_PW)
    tok_b, _ = panel.login("admin", ADMIN_PW)
    me = panel.auth(tok_b)
    panel.change_own_password(me, ADMIN_PW, "Outra-Senha-123")
    assert panel.auth(tok_a) is None and panel.auth(tok_b)


# ------------------------------------------------------------------ rede: IP real, TLS, limites, logs
def test_real_ip_only_behind_trusted_proxy():
    nets = security.parse_nets("127.0.0.1, 10.0.0.0/8")
    assert security.real_ip("127.0.0.1", "203.0.113.9", nets) == "203.0.113.9"
    assert security.real_ip("127.0.0.1", "6.6.6.6, 203.0.113.9", nets) == "203.0.113.9"   # ignora o que o cliente forjou
    assert security.real_ip("127.0.0.1", "203.0.113.9, 10.1.1.1", nets) == "203.0.113.9"
    assert security.real_ip("198.51.100.7", "1.2.3.4", nets) == "198.51.100.7"            # não confiável: ignora o cabeçalho


def serve(panel):
    srv = api.serve(panel, "127.0.0.1", 0)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


def req(base, path, method="GET", body=None, token=None, headers=None):
    h = {"Content-Type": "application/json", **(headers or {})}
    if token:
        h["Authorization"] = "Bearer " + token
    r = urllib.request.Request(base + path, method=method, data=json.dumps(body).encode() if body is not None else None, headers=h)
    try:
        resp = urllib.request.urlopen(r)
        return resp.status, json.loads(resp.read() or b"{}"), resp.headers
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"{}"), e.headers


def test_http_2fa_login_headers_and_forwarded_ip(tmp_path, engine, monkeypatch):
    monkeypatch.setenv("PANEL_ADMIN_PASSWORD", ADMIN_PW)
    p = Panel(Config(data_dir=tmp_path / "d", background=False, trusted_proxies="127.0.0.1"), engine)
    srv = serve(p)
    base = f"http://127.0.0.1:{srv.server_address[1]}"
    try:
        s, d, h = req(base, "/api/login", "POST", {"username": "admin", "password": ADMIN_PW}, headers={"X-Forwarded-For": "203.0.113.9", "X-Forwarded-Proto": "https"})
        assert s == 200 and "Strict-Transport-Security" in h
        tok = d["token"]
        assert p.db.one("SELECT ip FROM tokens WHERE kind='session' ORDER BY created_at DESC LIMIT 1")["ip"] == "203.0.113.9"
        me = p.auth(tok)
        secret, _ = enable_2fa(p, me)
        s, d, _ = req(base, "/api/login", "POST", {"username": "admin", "password": ADMIN_PW})
        assert s == 401 and d["need_2fa"] is True
        s, d, _ = req(base, "/api/login", "POST", {"username": "admin", "password": ADMIN_PW, "code": security.totp_now(secret, time.time() + 30)})
        assert s == 200
        s, d, h = req(base, "/api/me", token=d["token"])
        assert d["totp"] is True and "Strict-Transport-Security" not in h
        # sem proxy confiável, o cabeçalho forjado não vale
        s, _, h = req(base, "/api/brand", headers={"X-Forwarded-Proto": "https"})
        assert "Strict-Transport-Security" in h    # 127.0.0.1 é proxy confiável nesta configuração
    finally:
        srv.shutdown()


def test_untrusted_peer_cannot_spoof_https_header(panel):
    srv = serve(panel)
    base = f"http://127.0.0.1:{srv.server_address[1]}"
    try:
        s, _, h = req(base, "/api/brand", headers={"X-Forwarded-Proto": "https", "X-Forwarded-For": "1.2.3.4"})
        assert s == 200 and "Strict-Transport-Security" not in h
    finally:
        srv.shutdown()


def test_rate_limit_public_and_authenticated(tmp_path, engine, monkeypatch):
    monkeypatch.setenv("PANEL_ADMIN_PASSWORD", ADMIN_PW)
    p = Panel(Config(data_dir=tmp_path / "d", background=False, rate_public=5, rate_auth=8), engine)
    srv = serve(p)
    base = f"http://127.0.0.1:{srv.server_address[1]}"
    try:
        codes = [req(base, "/api/brand")[0] for _ in range(8)]
        assert codes[:5] == [200] * 5 and 429 in codes[5:]
        _, h, hd = req(base, "/api/brand")
        tok = p.login("admin", ADMIN_PW)[0]
        codes = [req(base, "/api/me", token=tok)[0] for _ in range(12)]
        assert codes.count(200) == 8 and codes[-1] == 429
    finally:
        srv.shutdown()


def test_native_tls_serves_https(tmp_path, engine, monkeypatch):
    if not shutil.which("openssl"):
        pytest.skip("openssl ausente")
    crt, key = tmp_path / "c.pem", tmp_path / "k.pem"
    subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-keyout", str(key), "-out", str(crt), "-days", "1", "-subj", "/CN=localhost"], check=True, capture_output=True)
    monkeypatch.setenv("PANEL_ADMIN_PASSWORD", ADMIN_PW)
    p = Panel(Config(data_dir=tmp_path / "d", background=False, tls_cert=str(crt), tls_key=str(key)), engine)
    srv = serve(p)
    try:
        ctx = ssl.create_default_context(cafile=str(crt))
        r = urllib.request.urlopen(f"https://localhost:{srv.server_address[1]}/api/brand", context=ctx)
        assert r.status == 200 and "Strict-Transport-Security" in r.headers
        with pytest.raises(Exception):
            urllib.request.urlopen(f"http://127.0.0.1:{srv.server_address[1]}/api/brand", timeout=3)
    finally:
        srv.shutdown()


def test_error_500_is_logged_with_reference_and_access_log_has_no_query(panel, admin, monkeypatch):
    srv = serve(panel)
    base = f"http://127.0.0.1:{srv.server_address[1]}"
    monkeypatch.setattr(panel, "overview", lambda u: 1 / 0)
    tok = panel.login("admin", ADMIN_PW)[0]
    try:
        s, d, _ = req(base, "/api/overview", token=tok)
        assert s == 500 and "ref " in d["error"] and "ZeroDivision" not in d["error"]
        ref = d["error"].split("ref ")[1][:8]
        req(base, "/api/actions/preview?token=SEGREDO123", token=tok)
    finally:
        srv.shutdown()
    for lg in __import__("logging").Logger.manager.loggerDict.values():
        for h in getattr(lg, "handlers", []):
            h.flush()
    log = (panel.cfg.logs_dir / "panel.log").read_text()
    acc = (panel.cfg.logs_dir / "access.log").read_text()
    assert ref in log and "ZeroDivisionError" in log
    assert "SEGREDO123" not in acc and "/api/overview 500" in acc


def test_readyz_and_healthz(panel):
    srv = serve(panel)
    base = f"http://127.0.0.1:{srv.server_address[1]}"
    try:
        s, d, _ = req(base, "/readyz")
        assert s == 200 and d["ready"] and d["checks"]["vault"]
        panel.stop_flag.set()
        s, d, _ = req(base, "/readyz")
        assert s == 503 and d["checks"]["running"] is False
        assert req(base, "/healthz")[0] == 200
    finally:
        srv.shutdown()


# ------------------------------------------------------------------ backup do painel
def test_panel_backup_copy_external_and_restore(panel, admin, tmp_path):
    ext = tmp_path / "externo"
    panel.security_policy_set(admin, {"backup_copy_to": str(ext)})
    row = panel.backup_panel_now(admin)
    copies = list(ext.glob("*.sqlite.gz"))
    assert len(copies) == 1 and (copies[0].stat().st_mode & 0o777) == 0o600
    raw = gzip.decompress(copies[0].read_bytes())
    assert b"SEGREDO" not in raw
    with pytest.raises(Exception):
        panel.security_policy_set(admin, {"backup_copy_to": "relativo/pasta"})
    # restauração por linha de comando em outro diretório de dados
    dst = tmp_path / "novo"
    shutil.copytree(panel.cfg.data_dir, dst, ignore=shutil.ignore_patterns("backups", "logs"))
    (dst / "panel.db").unlink()
    r = subprocess.run(["python3", "-m", "panel", "restore-panel", str(copies[0])], env={"PANEL_DATA": str(dst), "PATH": "/usr/bin:/bin"}, cwd=Path(__file__).resolve().parents[2], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr + r.stdout
    q = sqlite3.connect(str(dst / "panel.db"))
    assert q.execute("SELECT username FROM users").fetchone()[0] == "admin"
    DB(dst / "panel.db")       # abre com a mesma chave mestra, sem erro


def test_readiness_checklist(panel, admin):
    r = panel.readiness()
    names = {c["name"]: c for c in r["checks"]}
    assert 0 <= r["score"] <= 100 and r["total"] == len(r["checks"])
    assert names["Segredos cifrados em repouso (AES-256-GCM)"]["ok"]
    assert not names["Verificação em duas etapas em todos os administradores"]["ok"]
    enable_2fa(panel, admin)
    assert {c["name"]: c for c in panel.readiness()["checks"]}["Verificação em duas etapas em todos os administradores"]["ok"]


def test_http_blocks_everything_but_2fa_setup_when_policy_requires(panel, admin):
    enable_2fa(panel, admin)
    panel.security_policy_set(admin, {"require_2fa": True})
    panel.create_user(admin, "bia", "Senha-Bia-12345", "admin")
    srv = serve(panel)
    base = f"http://127.0.0.1:{srv.server_address[1]}"
    try:
        tok = req(base, "/api/login", "POST", {"username": "bia", "password": "Senha-Bia-12345"})[1]["token"]
        s, d, _ = req(base, "/api/overview", token=tok)
        assert s == 403 and d["must_2fa"] is True
        assert req(base, "/api/me", token=tok)[1]["must_2fa"] is True
        s, d, _ = req(base, "/api/me/2fa/setup", "POST", {"password": "Senha-Bia-12345"}, token=tok)
        assert s == 200 and d["secret"]
        s, d, _ = req(base, "/api/me/2fa/enable", "POST", {"code": security.totp_now(d["secret"])}, token=tok)
        assert s == 200
        assert req(base, "/api/overview", token=tok)[0] == 200
    finally:
        srv.shutdown()
