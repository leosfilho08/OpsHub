"""Terminal web: política, reautenticação, ticket de uso único, WebSocket + pty (shell simulado), limites, gravação e auditoria."""
import base64
import json
import os
import socket
import struct
import threading
import time

import pytest

from helpers import ADMIN_PW, new_app, deploy
from panel import api, security, websocket
from test_hardening import enable_2fa, req, serve


# ------------------------------------------------------------------ cliente WebSocket de teste
class WS:
    def __init__(self, port, ticket, origin=None, host=None):
        self.s = socket.create_connection(("127.0.0.1", port), timeout=8)
        key = base64.b64encode(os.urandom(16)).decode()
        h = f"GET /ws/terminal?ticket={ticket} HTTP/1.1\r\nHost: {host or f'127.0.0.1:{port}'}\r\nUpgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n"
        if origin:
            h += f"Origin: {origin}\r\n"
        self.s.sendall((h + "\r\n").encode())
        self.buf = b""
        while b"\r\n\r\n" not in self.buf:
            c = self.s.recv(4096)
            if not c:
                break
            self.buf += c
        head, _, self.buf = self.buf.partition(b"\r\n\r\n")
        self.head = head.decode()
        self.status = int(self.head.split()[1])
        self.key = key

    def _need(self, n):
        while len(self.buf) < n:
            c = self.s.recv(4096)
            if not c:
                raise EOFError
            self.buf += c
        r, self.buf = self.buf[:n], self.buf[n:]
        return r

    def recv(self):
        b1, b2 = self._need(2)
        n = b2 & 0x7F
        if n == 126:
            n = struct.unpack(">H", self._need(2))[0]
        elif n == 127:
            n = struct.unpack(">Q", self._need(8))[0]
        return b1 & 0x0F, self._need(n)

    def send(self, opcode, payload=b""):
        mask = os.urandom(4)
        n = len(payload)
        head = bytes([0x80 | opcode]) + (bytes([0x80 | n]) if n < 126 else bytes([0x80 | 126]) + struct.pack(">H", n))
        self.s.sendall(head + mask + bytes(c ^ mask[i % 4] for i, c in enumerate(payload)))

    def read_until(self, needle, timeout=8):
        end, out = time.time() + timeout, b""
        while time.time() < end and needle not in out:
            try:
                op, d = self.recv()
            except (EOFError, socket.timeout, OSError):
                break
            if op == 2:
                out += d
        return out

    def close(self):
        try:
            self.s.close()
        except OSError:
            pass


@pytest.fixture
def setup(panel, admin, repo):
    aid = new_app(panel, admin, repo)
    deploy(panel, aid)
    panel.terminal_policy_set(admin, {"enabled": True, "need_2fa": False, "confirm_weaker": True, "password": ADMIN_PW})
    panel.terminal_app_set(admin, aid, True)
    return {"id": aid}


def ticket(panel, admin, app_id, **kw):
    return panel.terminal_ticket(admin, app_id, {"password": ADMIN_PW, **kw}, "127.0.0.1")["ticket"]


# ------------------------------------------------------------------ protocolo
def test_websocket_accept_key_rfc_example():
    assert websocket.accept_key("dGhlIHNhbXBsZSBub25jZQ==") == "s3pPLMBiTxaQ9kYGzzhZRbK+xOo="


# ------------------------------------------------------------------ política e ticket
def test_terminal_off_by_default_and_per_app_optin(panel, admin, repo):
    a = {"id": new_app(panel, admin, repo)}
    deploy(panel, a["id"])
    with pytest.raises(Exception) as e:
        panel.terminal_ticket(admin, a["id"], {"password": ADMIN_PW}, "1.1.1.1")
    assert "desligado" in str(e.value)
    panel.terminal_policy_set(admin, {"enabled": True, "need_2fa": False, "confirm_weaker": True, "password": ADMIN_PW})
    with pytest.raises(Exception) as e:
        panel.terminal_ticket(admin, a["id"], {"password": ADMIN_PW}, "1.1.1.1")
    assert "nesta aplicação" in str(e.value)
    panel.terminal_app_set(admin, a["id"], True)
    info = panel.terminal_info(admin, a["id"])
    assert info["can_open"] and info["containers"][0]["state"] == "running"


def test_ticket_requires_password_and_throttles(panel, admin, setup):
    for _ in range(5):
        with pytest.raises(Exception) as e:
            panel.terminal_ticket(admin, setup["id"], {"password": "errada"}, "1.1.1.1")
        assert "senha incorreta" in str(e.value)
    with pytest.raises(Exception) as e:
        panel.terminal_ticket(admin, setup["id"], {"password": ADMIN_PW}, "1.1.1.1")
    assert "aguarde" in str(e.value)
    assert any(r["action"] == "terminal.confirmacao_falhou" for r in panel.db.q("SELECT action FROM audit"))


def test_ticket_needs_2fa_by_default_and_code(panel, admin, setup):
    panel.terminal_policy_set(admin, {"need_2fa": True})
    with pytest.raises(Exception) as e:
        panel.terminal_ticket(admin, setup["id"], {"password": ADMIN_PW}, "1.1.1.1")
    assert "duas etapas" in str(e.value)
    secret, _ = enable_2fa(panel, admin)
    with pytest.raises(Exception):
        panel.terminal_ticket(admin, setup["id"], {"password": ADMIN_PW, "code": "000000"}, "1.1.1.1")
    t = panel.terminal_ticket(admin, setup["id"], {"password": ADMIN_PW, "code": security.totp_now(secret, time.time() + 30)}, "1.1.1.1")
    assert t["ticket"]


def test_only_admin_and_stopped_container(panel, admin, setup):
    panel.create_user(admin, "dev1", "Senha-Dev-12345", "dev")
    dev = panel.auth(panel.login("dev1", "Senha-Dev-12345")[0])
    with pytest.raises(Exception) as e:
        panel.terminal_ticket(dev, setup["id"], {"password": "Senha-Dev-12345"}, "1.1.1.1")
    assert e.value.status == 403
    panel.engine.cstate["tb-demo-app"] = "exited"
    with pytest.raises(Exception) as e:
        panel.terminal_ticket(admin, setup["id"], {"password": ADMIN_PW}, "1.1.1.1")
    assert e.value.status == 409


def test_ticket_single_use_ip_bound_and_expires(panel, admin, setup):
    t = ticket(panel, admin, setup["id"])
    with pytest.raises(Exception) as e:
        panel.terminal_session(t, "9.9.9.9")
    assert e.value.status == 401
    with pytest.raises(Exception):      # já foi consumido pela tentativa anterior
        panel.terminal_session(t, "127.0.0.1")
    t = ticket(panel, admin, setup["id"])
    panel._tickets[t]["exp"] = time.time() - 1
    with pytest.raises(Exception):
        panel.terminal_session(t, "127.0.0.1")
    t = ticket(panel, admin, setup["id"])
    s = panel.terminal_session(t, "127.0.0.1")
    assert s.container == "tb-demo-app"
    panel._tsessions.pop(s.id, None)
    with pytest.raises(Exception):
        panel.terminal_session(t, "127.0.0.1")


def test_session_limit(panel, admin, setup):
    panel.terminal_policy_set(admin, {"max_sessions": 1})
    s = panel.terminal_session(ticket(panel, admin, setup["id"]), "127.0.0.1")
    with pytest.raises(Exception) as e:
        panel.terminal_session(ticket(panel, admin, setup["id"]), "127.0.0.1")
    assert e.value.status == 429
    panel._tsessions.pop(s.id, None)


# ------------------------------------------------------------------ ponta a ponta (HTTP + WebSocket + pty)
def test_end_to_end_shell_recording_audit_and_kill(panel, admin, setup):
    srv = serve(panel)
    port = srv.server_address[1]
    base = f"http://127.0.0.1:{port}"
    try:
        tok = req(base, "/api/login", "POST", {"username": "admin", "password": ADMIN_PW})[1]["token"]
        s, d, _ = req(base, f"/api/apps/{setup['id']}/terminal/ticket", "POST", {"password": ADMIN_PW}, token=tok)
        assert s == 200 and d["container"] == "tb-demo-app"
        ws = WS(port, d["ticket"])
        assert ws.status == 101 and websocket.accept_key(ws.key) in ws.head
        assert b"terminal simulado de tb-demo-app" in ws.read_until(b"$ ")
        ws.send(2, b"ls -la\n")
        out = ws.read_until(b"recebi 'ls -la'")
        assert b"recebi 'ls -la'" in out
        ws.send(1, json.dumps({"t": "resize", "cols": 120, "rows": 40}).encode())
        # sessão aparece como ativa
        s, lst, _ = req(base, "/api/terminal", token=tok)
        sid = lst["sessions"][0]["id"]
        assert lst["sessions"][0]["active"] and lst["sessions"][0]["container"] == "tb-demo-app"
        # encerra pelo painel
        assert req(base, f"/api/terminal/sessions/{sid}/kill", "POST", {}, token=tok)[0] == 200
        deadline = time.time() + 12
        while time.time() < deadline:
            r = panel.db.one("SELECT ended,reason,bytes_in,bytes_out FROM terminal_sessions WHERE id=?", (sid,))
            if r and r["ended"]:
                break
            time.sleep(0.3)
        assert r["ended"] and "encerrada por admin" in r["reason"] and r["bytes_in"] >= 7 and r["bytes_out"] > 0
        ws.close()
        # gravação em texto e arquivo .cast (0600), sem a entrada do usuário
        s, rec, _ = req(base, f"/api/terminal/sessions/{sid}/text", token=tok)
        assert s == 200 and "terminal simulado" in rec["text"] and "recebi 'ls -la'" in rec["text"]
        f = panel.cfg.data_dir / "terminal" / rec["file"]
        assert oct(f.stat().st_mode & 0o777) == "0o600"
        assert json.loads(f.read_text().splitlines()[0])["version"] == 2
        acts = [r["action"] for r in panel.db.q("SELECT action FROM audit")]
        assert {"terminal.abriu", "terminal.fechou", "terminal.encerrou", "terminal.viu_gravacao"} <= set(acts)
        # ticket reutilizado e origem estranha são recusados
        assert WS(port, d["ticket"]).status == 401
        t2 = panel.terminal_ticket(panel.auth(tok), setup["id"], {"password": ADMIN_PW}, "127.0.0.1")["ticket"]
        assert WS(port, t2, origin="http://evil.example").status == 403
        assert len(panel._tsessions) == 0
    finally:
        srv.shutdown()


def test_shell_exit_closes_session_and_idle_timeout(panel, admin, setup, monkeypatch):
    srv = serve(panel)
    port = srv.server_address[1]
    try:
        ws = WS(port, ticket(panel, admin, setup["id"]))
        ws.read_until(b"$ ")
        ws.send(2, b"exit\n")
        got_exit = False
        for _ in range(20):
            try:
                op, d = ws.recv()
            except (EOFError, OSError):
                break
            if op == 1 and json.loads(d).get("t") == "exit":
                got_exit = True
            if op == 8:
                break
        assert got_exit
        time.sleep(0.5)
        assert not panel._tsessions
        # inatividade: política mínima de 1 min; força a sessão a parecer antiga
        panel.terminal_policy_set(admin, {"idle_minutes": 1})
        ws = WS(port, ticket(panel, admin, setup["id"]))
        ws.read_until(b"$ ")
        sess = next(iter(panel._tsessions.values()))
        sess.last = time.time() - 120
        end = time.time() + 10
        while time.time() < end and panel._tsessions:
            time.sleep(0.3)
        assert not panel._tsessions
        r = panel.db.one("SELECT reason FROM terminal_sessions ORDER BY started DESC LIMIT 1")
        assert "inatividade" in r["reason"]
        ws.close()
    finally:
        srv.shutdown()


def test_cleanup_removes_old_recordings(panel, admin, setup):
    d = panel.cfg.data_dir / "terminal"
    d.mkdir(parents=True, exist_ok=True)
    old = d / "velho.cast"
    old.write_text("x")
    os.utime(old, (time.time() - 200 * 86400,) * 2)
    panel.terminal_cleanup()
    assert not old.exists()


def test_non_admin_cannot_list_or_record(panel, admin, setup):
    panel.create_user(admin, "dev2", "Senha-Dev-12345", "dev")
    dev = panel.auth(panel.login("dev2", "Senha-Dev-12345")[0])
    for fn in (lambda: panel.terminal_sessions(dev), lambda: panel.terminal_recording(dev, "x"), lambda: panel.terminal_kill(dev, "x"),
               lambda: panel.terminal_policy_set(dev, {"enabled": True}), lambda: panel.terminal_app_set(dev, setup["id"], True)):
        with pytest.raises(Exception) as e:
            fn()
        assert e.value.status == 403


# ------------------------------------------------------------------ exigência de 2FA configurável
def test_2fa_mode_default_is_required_and_blocks_with_clear_reason(panel, admin, repo):
    aid = new_app(panel, admin, repo)
    deploy(panel, aid)
    pol = panel.terminal_policy()
    assert pol["tfa_mode"] == "required" and pol["need_2fa"]
    panel.terminal_policy_set(admin, {"enabled": True})
    panel.terminal_app_set(admin, aid, True)
    info = panel.terminal_info(admin, aid)
    assert not info["can_open"] and info["blocked"] == "need_2fa"
    with pytest.raises(Exception) as e:
        panel.terminal_ticket(admin, aid, {"password": ADMIN_PW}, "1.1.1.1")
    assert e.value.status == 403 and e.value.extra.get("need_2fa_setup")


def test_weakening_2fa_needs_confirmation_and_password(panel, admin):
    with pytest.raises(Exception) as e:
        panel.terminal_policy_set(admin, {"tfa_mode": "password"})
    assert e.value.extra.get("need_confirm") and panel.terminal_policy()["tfa_mode"] == "required"
    with pytest.raises(Exception) as e:
        panel.terminal_policy_set(admin, {"tfa_mode": "password", "confirm_weaker": True, "password": "errada"})
    assert e.value.status == 403 and panel.terminal_policy()["tfa_mode"] == "required"
    panel.terminal_policy_set(admin, {"tfa_mode": "password", "confirm_weaker": True, "password": ADMIN_PW})
    assert panel.terminal_policy()["tfa_mode"] == "password"
    panel.terminal_policy_set(admin, {"tfa_mode": "required"})                 # reforçar não pede nada
    acts = [r["action"] for r in panel.db.q("SELECT action FROM audit")]
    assert "terminal.2fa_afrouxado" in acts and "terminal.2fa_reforcado" in acts
    assert not any("Admin-Teste" in (r["detail"] or "") for r in panel.db.q("SELECT detail FROM audit"))
    with pytest.raises(Exception):
        panel.terminal_policy_set(admin, {"tfa_mode": "nenhum"})


def test_legacy_setting_off_means_if_enabled(panel, admin):
    panel.db.set_setting("terminal_need_2fa", "0")
    assert panel.terminal_policy()["tfa_mode"] == "if_enabled"


def test_password_mode_skips_code_even_with_2fa(panel, admin, setup):
    enable_2fa(panel, admin)
    with pytest.raises(Exception) as e:
        panel.terminal_ticket(admin, setup["id"], {"password": ADMIN_PW}, "1.1.1.1")
    assert e.value.extra.get("need_code") and e.value.status == 403         # if_enabled: tem 2FA, então pede o código
    panel.terminal_policy_set(admin, {"tfa_mode": "password", "confirm_weaker": True, "password": ADMIN_PW})
    assert panel.terminal_ticket(admin, setup["id"], {"password": ADMIN_PW}, "1.1.1.1")["ticket"]


def test_reused_code_gets_specific_message_and_wrong_pw_is_not_401(panel, admin, setup):
    secret, _ = enable_2fa(panel, admin)                     # o código atual acabou de ser usado ao ativar
    with pytest.raises(Exception) as e:
        panel.terminal_ticket(admin, setup["id"], {"password": ADMIN_PW, "code": security.totp_now(secret)}, "1.1.1.1")
    assert "já foi usado" in str(e.value) and e.value.status == 403
    with pytest.raises(Exception) as e:
        panel.terminal_ticket(admin, setup["id"], {"password": "errada", "code": "123456"}, "1.1.1.1")
    assert e.value.status == 403 and "senha incorreta" in str(e.value)
    with pytest.raises(Exception) as e:
        panel.terminal_ticket(admin, setup["id"], {"password": ""}, "1.1.1.1")
    assert e.value.extra.get("need_password")


def test_reauth_window_skips_confirmation_for_same_ip_only(panel, admin, setup):
    panel.terminal_policy_set(admin, {"reauth_minutes": 10})
    ticket(panel, admin, setup["id"])
    assert panel.terminal_info(admin, setup["id"])["reconfirm_in"] > 500
    assert panel.terminal_ticket(admin, setup["id"], {}, "127.0.0.1")["ticket"]
    with pytest.raises(Exception) as e:
        panel.terminal_ticket(admin, setup["id"], {}, "10.0.0.9")
    assert e.value.extra.get("need_password")
    panel.terminal_policy_set(admin, {"tfa_mode": "required"})               # mudar a política zera a janela
    assert panel.terminal_info(admin, setup["id"])["reconfirm_in"] == 0
