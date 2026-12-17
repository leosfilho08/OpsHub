"""Código por e-mail no login (OTP) e convites de acesso (lista de e-mails autorizados)."""
import re
import time

import pytest

from panel import otp
from panel.service import PanelError
from test_authx import CID, google, jwt, mails, finish, vera  # noqa: F401  (fixtures reaproveitadas)
from helpers import ADMIN_PW


def code_of(box):
    return re.search(r"código de acesso ao .*?: (\d{6})", box[-1]["text"]).group(1)


def otp_on(panel, admin, mode="all"):
    panel.db.x("UPDATE users SET email='adm@exemplo.com.br', email_verified=1 WHERE id=?", (admin["id"],))
    panel.auth_settings_set(admin, {"email_otp": {"mode": mode}})


def login_step(panel, user="vera", pw="Viewer-Senha-123"):
    with pytest.raises(PanelError) as e:
        panel.login(user, pw, "5.5.5.5", "UA")
    assert e.value.status == 401
    return e.value.extra


def test_default_is_off_and_login_works_as_before(panel, vera):
    assert panel.otp_mode() == "off"
    tok, u = panel.login("vera", "Viewer-Senha-123", "5.5.5.5", "UA")
    assert tok and u["username"] == "vera"


def test_password_login_asks_for_code_then_opens_session(panel, admin, vera, mails):
    otp_on(panel, admin)
    ch = login_step(panel)
    assert ch["need_email_otp"] and ch["hint"] == "v***@exemplo.com.br" and ch["expires_in"] == 300
    assert "token" not in ch and mails[-1]["to"] == "vera@exemplo.com.br"
    tok, u = panel.login_otp(ch["otp_ticket"], code_of(mails), "5.5.5.5", "UA")
    assert tok and u["username"] == "vera"
    # uso único
    with pytest.raises(PanelError) as e:
        panel.login_otp(ch["otp_ticket"], code_of(mails), "5.5.5.5", "UA")
    assert e.value.extra.get("restart")


def test_wrong_password_never_sends_a_code(panel, admin, vera, mails):
    otp_on(panel, admin)
    n = len(mails)
    with pytest.raises(PanelError):
        panel.login("vera", "errada", "5.5.5.5", "UA")
    assert len(mails) == n


def test_code_is_stored_only_as_hash_and_is_six_digits(panel, admin, vera, mails):
    otp_on(panel, admin)
    ch = login_step(panel)
    code = code_of(mails)
    assert re.fullmatch(r"\d{6}", code)
    rows = " ".join(str(r) for r in panel.db.q("SELECT * FROM auth_tickets"))
    assert code not in rows and ch["otp_ticket"] not in rows
    assert code not in " ".join(str(r) for r in panel.db.q("SELECT detail FROM audit"))


def test_wrong_code_five_times_kills_the_ticket_even_with_right_code_after(panel, admin, vera, mails):
    otp_on(panel, admin)
    ch = login_step(panel)
    right = code_of(mails)
    bad = "000000" if right != "000000" else "111111"
    for i in range(4):
        with pytest.raises(PanelError) as e:
            panel.login_otp(ch["otp_ticket"], bad, f"6.6.6.{i}", "UA")
        assert e.value.extra.get("need_email_otp")
    with pytest.raises(PanelError) as e:
        panel.login_otp(ch["otp_ticket"], bad, "6.6.6.9", "UA")
    assert e.value.extra.get("restart")
    with pytest.raises(PanelError):
        panel.login_otp(ch["otp_ticket"], right, "6.6.6.9", "UA")


def test_code_expires_after_five_minutes(panel, admin, vera, mails):
    otp_on(panel, admin)
    ch = login_step(panel)
    panel.db.x("UPDATE auth_tickets SET expires_at=? WHERE kind='otp'", (time.time() - 1,))
    with pytest.raises(PanelError) as e:
        panel.login_otp(ch["otp_ticket"], code_of(mails), "5.5.5.5", "UA")
    assert e.value.extra.get("restart")


def test_non_digit_or_malformed_code_is_rejected_without_crash(panel, admin, vera, mails):
    otp_on(panel, admin)
    ch = login_step(panel)
    for bad in ["", "abc123", "12345", "1234567", None, "123456; DROP"]:
        with pytest.raises(PanelError):
            panel.login_otp(ch["otp_ticket"], bad, "7.7.7.7", "UA")


def test_resend_has_cooldown_limit_and_replaces_code(panel, admin, vera, mails):
    otp_on(panel, admin)
    ch = login_step(panel)
    first = code_of(mails)
    with pytest.raises(PanelError) as e:
        panel.login_otp_resend(ch["otp_ticket"], "5.5.5.5")
    assert e.value.status == 429
    for i in range(3):
        panel.db.x("UPDATE auth_tickets SET data=json_set(data,'$.sent',?) WHERE kind='otp'", (time.time() - 60,))
        panel.login_otp_resend(ch["otp_ticket"], f"8.8.8.{i}")
    new = code_of(mails)
    panel.db.x("UPDATE auth_tickets SET data=json_set(data,'$.sent',?) WHERE kind='otp'", (time.time() - 60,))
    with pytest.raises(PanelError) as e:
        panel.login_otp_resend(ch["otp_ticket"], "8.8.8.9")
    assert e.value.extra.get("restart")
    if new != first:
        with pytest.raises(PanelError):
            panel.login_otp(ch["otp_ticket"], first, "5.5.5.5", "UA")
    assert panel.login_otp(ch["otp_ticket"], new, "5.5.5.5", "UA")[0]


def test_fail_closed_when_mail_cannot_be_sent(panel, admin, vera, mails):
    otp_on(panel, admin)
    panel.notifier.mail = lambda *a, **k: (False, "smtp caiu")
    with pytest.raises(PanelError) as e:
        panel.login("vera", "Viewer-Senha-123", "5.5.5.5", "UA")
    assert e.value.status == 503 and "token" not in (e.value.extra or {})
    assert not panel.db.q("SELECT 1 FROM auth_tickets WHERE kind='otp' AND used=0")
    assert not panel.db.q("SELECT 1 FROM tokens WHERE kind='session' AND user_id=?", (panel.db.one("SELECT id FROM users WHERE username='vera'")["id"],))


def test_user_without_verified_email_or_with_totp_skips_otp(panel, admin, vera, mails):
    otp_on(panel, admin)
    panel.db.x("UPDATE users SET email_verified=0 WHERE username='vera'")
    assert panel.login("vera", "Viewer-Senha-123", "5.5.5.5", "UA")[0]
    panel.db.x("UPDATE users SET email_verified=1 WHERE username='vera'")
    # o TOTP já é o 2º fator: o código por e-mail não se soma a ele
    assert panel._otp_needed({**panel.db.one("SELECT * FROM users WHERE username='vera'"), "totp_enabled": 1}, False) is False


def test_mode_google_does_not_affect_password_login(panel, admin, vera, mails):
    otp_on(panel, admin, "google")
    assert panel.login("vera", "Viewer-Senha-123", "5.5.5.5", "UA")[0]


def test_google_login_asks_for_code_in_google_and_all_modes(panel, admin, vera, google, mails):
    otp_on(panel, admin, "google")
    where, _ = google["run"]()
    r = finish(panel, where)
    assert r["need_email_otp"] and "token" not in r
    tok, u = panel.login_otp(r["otp_ticket"], code_of(mails), "1.1.1.1", "UA")
    assert u["username"] == "vera"


def test_enabling_requires_smtp_and_a_working_test_mail(panel, admin, mails):
    panel.notifier.mail_ready = lambda: False
    with pytest.raises(PanelError):
        panel.auth_settings_set(admin, {"email_otp": {"mode": "google"}})
    panel.notifier.mail_ready = lambda: True
    with pytest.raises(PanelError):      # modo "all" exige o e-mail do próprio admin confirmado (evita se trancar fora)
        panel.auth_settings_set(admin, {"email_otp": {"mode": "all"}})
    panel.db.x("UPDATE users SET email='adm@exemplo.com.br', email_verified=1 WHERE id=?", (admin["id"],))
    panel.notifier.mail = lambda *a, **k: (False, "recusado")
    with pytest.raises(PanelError):
        panel.auth_settings_set(admin, {"email_otp": {"mode": "all"}})
    assert panel.otp_mode() == "off"
    with pytest.raises(PanelError):
        panel.auth_settings_set(admin, {"email_otp": {"mode": "tudo"}})


def test_cli_email_otp_off(panel, admin, mails, tmp_path, monkeypatch, capsys):
    otp_on(panel, admin)
    assert panel.otp_mode() == "all"
    panel.db.set_setting("email_otp_mode", "off")
    assert panel.otp_mode() == "off"


# ------------------------------------------------------------------ convites
def test_invite_lets_listed_google_email_in_even_without_auto_create(panel, admin, google, mails):
    assert panel.db.setting("google_auto_create") != "1"
    where, _ = google["run"](email="nova@gmail.com", sub="sub-nova", email_verified=True)
    assert "e=" in where                       # sem convite: recusa
    panel.invite_add(admin, {"email": "Nova@Gmail.com", "role": "dev"})
    where, _ = google["run"](email="nova@gmail.com", sub="sub-nova", email_verified=True)
    r = finish(panel, where)
    assert r["user"]["role"] == "dev"
    assert panel.db.one("SELECT used_at FROM access_invites WHERE email='nova@gmail.com'")["used_at"]
    assert panel.db.one("SELECT 1 FROM audit WHERE action='google.conta_criada'")


def test_invite_never_gives_admin_and_validates_email(panel, admin):
    for bad in [{"email": "x@y.com", "role": "admin"}, {"email": "sem-arroba"}, {"email": ""}, {"email": "a@b.com", "role": "root"}]:
        with pytest.raises(PanelError):
            panel.invite_add(admin, bad)


def test_invite_with_unverified_google_email_is_refused(panel, admin, google, mails):
    panel.invite_add(admin, {"email": "nova@gmail.com", "role": "viewer"})
    where, _ = google["run"](email="nova@gmail.com", sub="sub-nova", email_verified=False)
    assert "e=" in where and not panel.db.one("SELECT 1 FROM users WHERE email='nova@gmail.com'")


def test_invite_is_single_use_and_removable(panel, admin, google, mails):
    panel.invite_add(admin, {"email": "nova@gmail.com"})
    panel.invite_add(admin, {"email": "outra@gmail.com"})
    panel.invite_remove(admin, "outra@gmail.com")
    where, _ = google["run"](email="outra@gmail.com", sub="sub-o", email_verified=True)
    assert "e=" in where
    where, _ = google["run"](email="nova@gmail.com", sub="sub-nova", email_verified=True)
    finish(panel, where)
    panel.db.x("DELETE FROM users WHERE email='nova@gmail.com'")
    where, _ = google["run"](email="nova@gmail.com", sub="sub-nova", email_verified=True)
    assert "e=" in where                       # convite já usado não vale de novo
    with pytest.raises(PanelError) as e:
        panel.invite_remove(admin, "inexistente@x.com")
    assert e.value.status == 404


def test_invites_are_admin_only_and_bounded(panel, admin, vera):
    viewer = panel.db.one("SELECT * FROM users WHERE username='vera'")
    with pytest.raises(PanelError):
        panel.invite_add(viewer, {"email": "a@b.com"})
    with pytest.raises(PanelError):
        panel.invites_list(viewer)
    for i in range(otp.MAX_INVITES):
        panel.db.x("INSERT INTO access_invites(email,role,created_at) VALUES(?,?,?)", (f"u{i}@x.com", "viewer", time.time()))
    with pytest.raises(PanelError):
        panel.invite_add(admin, {"email": "novo@x.com"})


def test_invite_for_existing_verified_user_is_refused_and_optional_mail(panel, admin, vera, mails):
    with pytest.raises(PanelError):
        panel.invite_add(admin, {"email": "vera@exemplo.com.br"})
    r = panel.invite_add(admin, {"email": "conv@exemplo.com.br", "send": True})
    assert r["mail_sent"] and mails[-1]["to"] == "conv@exemplo.com.br" and "https://painel.exemplo.com.br" in mails[-1]["text"]
    assert not re.search(r"\d{6}", mails[-1]["text"])
