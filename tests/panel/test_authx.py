"""Login com captcha, entrada com Google (OIDC), esqueci minha senha, e-mail verificado."""
import base64
import json
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

import pytest

from fake_engine import FakeEngine
from helpers import ADMIN_PW
from panel import captcha as cap, security
from panel.api import serve
from panel.config import Config
from panel.service import Panel, PanelError

NOT_BOT = "Qwerty-12345"


@pytest.fixture
def mails(panel):
    box = []
    panel.mail_sync = True
    panel.notifier.mail = lambda to, subject, text, c=None: (box.append({"to": to, "subject": subject, "text": text}) or (True, ""))
    panel.notifier.mail_ready = lambda: True
    panel.db.set_setting("public_url", "https://painel.exemplo.com.br")
    return box


def solve(panel, answer=None):
    cid, svg, text = panel.captchas.new()
    return {"id": cid, "answer": answer or text}


def wrong_logins(panel, n, user="vera", ip="9.9.9.9"):
    for _ in range(n):
        with pytest.raises(PanelError):
            panel.login(user, "errada", ip)


@pytest.fixture
def vera(panel, admin):
    panel.create_user(admin, "vera", "Viewer-Senha-123", "viewer", "vera@exemplo.com.br")
    return panel.db.one("SELECT * FROM users WHERE username='vera'")


# ------------------------------------------------------------------ captcha embutido
def test_captcha_svg_has_no_plain_text_and_single_use(panel):
    cid, svg, text = panel.captchas.new()
    assert len(text) == 5 and all(c in cap.ALPHABET for c in text)
    assert "<text" not in svg and text not in svg and svg.startswith("<svg")
    assert panel.captchas.check(cid, text.lower() + " ") is True      # sem distinguir maiúscula/minúscula nem espaços
    assert panel.captchas.check(cid, text) is False                    # uso único
    cid2, _, text2 = panel.captchas.new()
    assert panel.captchas.check(cid2, "XXXXX" if text2 != "XXXXX" else "YYYYY") is False
    assert panel.captchas.check(cid2, text2) is False                  # errar também gasta o desafio (sem força bruta)


def test_captcha_expires_and_store_is_bounded(panel):
    s = cap.CaptchaStore(ttl=-1, cap=5)
    cid, _, text = s.new()
    assert s.check(cid, text) is False
    s = cap.CaptchaStore(cap=5)
    for _ in range(20):
        s.new()
    assert len(s._d) <= 5


def test_captcha_adaptive_after_failures_then_lockout(panel, vera):
    assert panel.auth_public("9.9.9.9")["captcha"]["required"] is False
    wrong_logins(panel, 3)
    assert panel.auth_public("9.9.9.9")["captcha"]["required"] is True
    assert panel.auth_public("8.8.8.8")["captcha"]["required"] is False      # outro IP não é afetado
    with pytest.raises(PanelError) as e:
        panel.login("vera", "Viewer-Senha-123", "9.9.9.9")                    # senha certa, mas sem captcha: recusa
    assert e.value.status == 401 and e.value.extra["captcha_required"] is True
    with pytest.raises(PanelError) as e:
        panel.login("vera", "Viewer-Senha-123", "9.9.9.9", captcha=solve(panel, "AAAAA"))
    assert e.value.extra["captcha_required"] is True
    # o captcha vem antes da senha: sem ele nem se sabe se a senha estava certa; as 5 tentativas bloqueiam
    with pytest.raises(PanelError) as e:
        panel.login("vera", "Viewer-Senha-123", "9.9.9.9", captcha=solve(panel))
    assert e.value.status == 429


def test_captcha_adaptive_success_with_captcha_and_user_counter_cleared(panel, vera):
    wrong_logins(panel, 3)
    tok, u = panel.login("vera", "Viewer-Senha-123", "9.9.9.9", captcha=solve(panel))
    assert u["username"] == "vera" and panel.auth(tok)
    assert panel.captcha_required("7.7.7.7", "vera") is False                 # contador do usuário zerado no sucesso


def test_captcha_counts_failures_across_ips_for_one_username(panel, vera):
    for i in range(3):
        wrong_logins(panel, 1, ip=f"10.0.0.{i}")
    assert panel.captcha_required("10.0.0.99", "vera") is True                # ataque distribuído contra a mesma conta


def test_captcha_always_and_off(panel, admin, vera):
    panel.auth_settings_set(admin, {"captcha": {"mode": "always", "provider": "builtin"}})
    with pytest.raises(PanelError) as e:
        panel.login("vera", "Viewer-Senha-123", "1.1.1.1")
    assert e.value.extra["captcha_required"]
    assert panel.login("vera", "Viewer-Senha-123", "1.1.1.1", captcha=solve(panel))[1]["username"] == "vera"
    panel.auth_settings_set(admin, {"captcha": {"mode": "off"}})
    assert panel.login("vera", "Viewer-Senha-123", "1.1.1.1")[1]["username"] == "vera"


def test_captcha_env_emergency_off(panel, admin, vera, monkeypatch):
    panel.auth_settings_set(admin, {"captcha": {"mode": "always"}})
    monkeypatch.setenv("PANEL_CAPTCHA", "off")
    assert panel.login("vera", "Viewer-Senha-123", "1.1.1.1")[0]


def test_captcha_external_provider_verified_server_side_fail_closed(panel, admin, vera):
    seen = []

    def fake(url, data):
        seen.append((url, dict(data)))
        return {"success": data["response"] == "bom-token"}
    panel.auth_transport = fake
    with pytest.raises(PanelError):                                           # provedor externo exige as duas chaves
        panel.auth_settings_set(admin, {"captcha": {"mode": "always", "provider": "turnstile"}})
    panel.auth_settings_set(admin, {"captcha": {"mode": "always", "provider": "turnstile", "site_key": "0xSITE", "secret": "0xSECRET"}})
    assert panel.auth_public("1.1.1.1")["captcha"]["site_key"] == "0xSITE" and "secret" not in json.dumps(panel.auth_public("1.1.1.1"))
    assert panel.login("vera", "Viewer-Senha-123", "1.1.1.1", captcha={"answer": "bom-token"})[0]
    assert seen[0][0].startswith("https://challenges.cloudflare.com/") and seen[0][1]["secret"] == "0xSECRET" and seen[0][1]["remoteip"] == "1.1.1.1"
    with pytest.raises(PanelError):
        panel.login("vera", "Viewer-Senha-123", "1.1.1.1", captcha={"answer": "token-ruim"})

    def down(url, data):
        raise OSError("sem rede")
    panel.auth_transport = down
    with pytest.raises(PanelError) as e:                                      # provedor fora do ar: falha fechada
        panel.login("vera", "Viewer-Senha-123", "2.2.2.2", captcha={"answer": "bom-token"})
    assert e.value.extra["captcha_required"]
    assert panel.db.one("SELECT 1 FROM audit WHERE action='captcha.provedor_indisponivel'")
    # a CSP só abre o domínio do provedor enquanto ele está ativo
    assert "challenges.cloudflare.com" in panel.csp()
    panel.auth_settings_set(admin, {"captcha": {"mode": "adaptive", "provider": "builtin"}})
    assert "cloudflare" not in panel.csp() and "script-src 'self';" in panel.csp()


def test_captcha_secret_is_sealed_and_never_returned(panel, admin):
    panel.auth_settings_set(admin, {"captcha": {"mode": "adaptive", "provider": "hcaptcha", "site_key": "k", "secret": "SEGREDO-HC"}})
    raw = panel.db.conn.execute("SELECT value FROM settings WHERE key='captcha_secret'").fetchone()[0]
    assert raw.startswith("enc:") and "SEGREDO-HC" not in json.dumps(panel.auth_settings(admin))


def test_login_with_email_instead_of_username(panel, vera):
    assert panel.login("vera@exemplo.com.br", "Viewer-Senha-123")[1]["username"] == "vera"
    assert panel.login("VERA@exemplo.com.br", "Viewer-Senha-123")[1]["username"] == "vera"


def test_2fa_ticket_second_step_does_not_need_password_or_captcha_again(panel, admin):
    secret = security.totp_new_secret()
    panel.db.x("UPDATE users SET totp_secret=?, totp_enabled=1 WHERE username='admin'", (panel.db.seal(secret),))
    panel.auth_settings_set(admin, {"captcha": {"mode": "always"}})
    with pytest.raises(PanelError) as e:
        panel.login("admin", ADMIN_PW, "3.3.3.3", captcha=solve(panel))
    assert e.value.extra["need_2fa"] and e.value.extra["mfa_ticket"]
    t = e.value.extra["mfa_ticket"]
    with pytest.raises(PanelError) as e2:
        panel.login_mfa(t, "000000", "3.3.3.3")
    assert e2.value.status == 401
    tok, u = panel.login_mfa(t, security.totp_now(secret, time.time() + 30), "3.3.3.3")
    assert u["username"] == "admin" and panel.auth(tok)
    with pytest.raises(PanelError):                                           # ticket é de uso único
        panel.login_mfa(t, security.totp_now(secret, time.time() + 60), "3.3.3.3")


def test_mfa_ticket_dies_after_five_wrong_codes(panel, admin):
    secret = security.totp_new_secret()
    panel.db.x("UPDATE users SET totp_secret=?, totp_enabled=1 WHERE username='admin'", (panel.db.seal(secret),))
    with pytest.raises(PanelError) as e:
        panel.login("admin", ADMIN_PW, "4.4.4.4")
    t = e.value.extra["mfa_ticket"]
    for _ in range(5):
        with pytest.raises(PanelError):
            panel.login_mfa(t, "111111", f"5.5.5.{_}")
    with pytest.raises(PanelError) as e:
        panel.login_mfa(t, security.totp_now(secret, time.time() + 30), "5.5.5.9")
    assert e.value.extra.get("restart")


# ------------------------------------------------------------------ esqueci minha senha
def token_from(mail):
    return mail["text"].split("token=")[1].split()[0]


def test_forgot_password_full_flow_revokes_sessions_and_notifies(panel, vera, mails):
    old_tok, _ = panel.login("vera", "Viewer-Senha-123")
    r = panel.forgot_password("vera", "1.2.3.4", solve(panel))
    assert "Se existir uma conta" in r["message"] and len(mails) == 1
    assert mails[0]["to"] == "vera@exemplo.com.br" and "https://painel.exemplo.com.br/#/reset?token=" in mails[0]["text"]
    t = token_from(mails[0])
    assert panel.reset_check(t) == {"valid": True, "needs_code": False}
    with pytest.raises(PanelError):                                           # política de senha vale; o link NÃO é gasto
        panel.reset_password(t, "curta", "", "1.2.3.4")
    assert panel.reset_check(t)["valid"]
    panel.reset_password(t, "Nova-Senha-456", "", "1.2.3.4")
    assert panel.auth(old_tok) is None                                         # sessões antigas encerradas
    with pytest.raises(PanelError):
        panel.login("vera", "Viewer-Senha-123", "1.2.3.4")
    assert panel.login("vera", "Nova-Senha-456", "1.2.3.4")[0]
    assert "foi alterada" in mails[-1]["text"]
    with pytest.raises(PanelError) as e:                                       # uso único
        panel.reset_password(t, "Outra-Senha-789", "", "1.2.3.4")
    assert e.value.extra["invalid_link"]
    assert panel.db.one("SELECT 1 FROM audit WHERE action='senha.redefinida'")


def test_forgot_by_email_and_generic_answer_for_unknown(panel, vera, mails):
    a = panel.forgot_password("VERA@exemplo.com.br", "1.2.3.4", solve(panel))
    b = panel.forgot_password("ninguem@exemplo.com.br", "1.2.3.5", solve(panel))
    c = panel.forgot_password("admin", "1.2.3.6", solve(panel))                # admin existe mas sem e-mail verificado
    assert a == b == c and len(mails) == 1


def test_forgot_ignores_unverified_email_and_disabled_users(panel, admin, vera, mails):
    panel.db.x("UPDATE users SET email_verified=0 WHERE username='vera'")
    panel.forgot_password("vera", "1.2.3.4", solve(panel))
    assert mails == []
    panel.db.x("UPDATE users SET email_verified=1, disabled=1 WHERE username='vera'")
    panel.forgot_password("vera", "1.2.3.4", solve(panel))
    assert mails == []


def test_forgot_requires_captcha_rate_limits_and_per_account_cap(panel, vera, mails):
    with pytest.raises(PanelError) as e:
        panel.forgot_password("vera", "1.2.3.4", None)
    assert e.value.extra["captcha_required"] and mails == []
    for i in range(3):
        panel.forgot_password("vera", f"20.0.0.{i}", solve(panel))
    assert len(mails) == 3
    panel.forgot_password("vera", "20.0.0.9", solve(panel))                    # 4º pedido na hora: silenciosamente limitado
    assert len(mails) == 3
    for _ in range(5):
        panel.forgot_password("x", "30.0.0.1", solve(panel))
    with pytest.raises(PanelError) as e:
        panel.forgot_password("x", "30.0.0.1", solve(panel))
    assert e.value.status == 429


def test_forgot_without_smtp_or_public_url_sends_nothing_but_answers_the_same(panel, vera):
    panel.mail_sync = True
    r = panel.forgot_password("vera", "1.2.3.4", solve(panel))
    assert r["ok"] and panel.db.one("SELECT 1 FROM audit WHERE action='senha.recuperacao_sem_envio'")
    assert panel.auth_public()["reset"]["enabled"] is False


def test_forgot_disabled_by_admin(panel, admin, vera, mails):
    panel.auth_settings_set(admin, {"reset": {"enabled": False}})
    with pytest.raises(PanelError) as e:
        panel.forgot_password("vera", "1.2.3.4", solve(panel))
    assert e.value.status == 403


def test_reset_does_not_bypass_2fa(panel, vera, mails):
    secret = security.totp_new_secret()
    panel.db.x("UPDATE users SET totp_secret=?, totp_enabled=1 WHERE username='vera'", (panel.db.seal(secret),))
    panel.forgot_password("vera", "1.2.3.4", solve(panel))
    t = token_from(mails[0])
    assert panel.reset_check(t)["needs_code"] is True
    with pytest.raises(PanelError) as e:
        panel.reset_password(t, "Nova-Senha-456", "", "1.2.3.4")
    assert e.value.extra["need_2fa"]
    with pytest.raises(PanelError):
        panel.reset_password(t, "Nova-Senha-456", "123456", "1.2.3.4")
    now = time.time()                                                           # guardado: o relógio pode virar o código no meio do teste
    panel.reset_password(t, "Nova-Senha-456", security.totp_now(secret, now), "1.2.3.4")
    with pytest.raises(PanelError):                                            # o mesmo código não vale duas vezes
        panel.login("vera", "Nova-Senha-456", "1.2.3.4", code=security.totp_now(secret, now))
    assert panel.login("vera", "Nova-Senha-456", "1.2.3.4", code=security.totp_now(secret, now + 30))[0]


def test_reset_token_expires_and_is_stored_hashed(panel, vera, mails):
    panel.forgot_password("vera", "1.2.3.4", solve(panel))
    t = token_from(mails[0])
    assert t not in json.dumps(panel.db.q("SELECT * FROM auth_tickets"))
    panel.db.x("UPDATE auth_tickets SET expires_at=? WHERE kind='reset'", (time.time() - 1,))
    assert panel.reset_check(t)["valid"] is False
    with pytest.raises(PanelError):
        panel.reset_password(t, "Nova-Senha-456", "", "1.2.3.4")
    assert panel.reset_check("lixo")["valid"] is False


def test_admin_reset_link_and_cli_reset(panel, admin, vera, mails):
    r = panel.admin_reset_link(admin, "vera")
    assert r["link"].startswith("https://painel.exemplo.com.br/#/reset?token=") and r["expires_minutes"] == 30
    panel.reset_password(r["token"], "Nova-Senha-456", "", "1.1.1.1")
    pw = panel.reset_password_local("vera")
    assert panel.login("vera", pw)[0]
    viewer = panel.auth(panel.login("vera", pw)[0])
    with pytest.raises(PanelError):
        panel.admin_reset_link(viewer, "admin")


# ------------------------------------------------------------------ e-mail da conta
def test_set_email_verify_flow_and_uniqueness(panel, admin, vera, mails):
    me = panel.auth(panel.login("admin", ADMIN_PW)[0])
    with pytest.raises(PanelError):
        panel.set_my_email(me, "senha-errada", "admin@exemplo.com.br")
    with pytest.raises(PanelError):
        panel.set_my_email(me, ADMIN_PW, "isto-nao-e-email")
    with pytest.raises(PanelError) as e:
        panel.set_my_email(me, ADMIN_PW, "vera@exemplo.com.br")
    assert e.value.status == 409
    r = panel.set_my_email(me, ADMIN_PW, "Admin@Exemplo.com.br")
    assert r == {"email": "admin@exemplo.com.br", "verified": False, "sent": True}
    assert panel.my_profile(me)["email_verified"] is False
    panel.forgot_password("admin", "1.1.1.1", solve(panel))
    assert len(mails) == 1                                                       # só a confirmação; sem e-mail verificado não há recuperação
    panel.verify_email(token_from(mails[0]))
    assert panel.my_profile(me)["email_verified"] is True
    with pytest.raises(PanelError):
        panel.verify_email(token_from(mails[0]))
    panel.forgot_password("admin", "1.1.1.2", solve(panel))
    assert len(mails) == 2


def test_changing_email_invalidates_old_verification_link(panel, admin, mails):
    me = panel.auth(panel.login("admin", ADMIN_PW)[0])
    panel.set_my_email(me, ADMIN_PW, "um@exemplo.com.br")
    old = token_from(mails[0])
    panel.set_my_email(me, ADMIN_PW, "dois@exemplo.com.br")
    with pytest.raises(PanelError):
        panel.verify_email(old)                                                   # o link era do e-mail antigo


def test_admin_created_email_counts_as_verified_and_password_optional(panel, admin):
    panel.create_user(admin, "sem-senha", "", "dev", "pessoa@exemplo.com.br")
    u = panel.db.one("SELECT * FROM users WHERE username='sem-senha'")
    assert u["email_verified"] == 1
    with pytest.raises(PanelError):
        panel.create_user(admin, "sem-email", "", "dev")


# ------------------------------------------------------------------ Google (OIDC)
def jwt(claims):
    enc = lambda o: base64.urlsafe_b64encode(json.dumps(o).encode()).decode().rstrip("=")  # noqa: E731
    return f"{enc({'alg': 'RS256'})}.{enc(claims)}.assinatura"


CID = "123-abc.apps.googleusercontent.com"


@pytest.fixture
def google(panel, admin, mails):
    panel.auth_settings_set(admin, {"google": {"enabled": True, "client_id": CID, "secret": "GSEC"}})
    ctx = {"claims": {}, "calls": []}

    def transport(url, data):
        ctx["calls"].append((url, dict(data)))
        st = ctx["state"]
        c = {"iss": "https://accounts.google.com", "aud": CID, "exp": time.time() + 600, "nonce": st["nonce"], "sub": "sub-1", "email": "vera@exemplo.com.br", "email_verified": True}
        c.update(ctx["claims"])
        return {"id_token": jwt(c)}
    panel.auth_transport = transport

    def run(**claims):
        ctx["claims"] = claims
        r = panel.google_start("1.1.1.1")
        q = dict(urllib.parse.parse_qsl(urllib.parse.urlparse(r["url"]).query))
        t = panel._ticket_get(r["state"], "gstate")
        ctx["state"] = t["data"]
        assert q["state"] == r["state"] and q["code_challenge_method"] == "S256" and q["nonce"] == t["data"]["nonce"] and q["client_id"] == CID
        assert q["redirect_uri"] == "https://painel.exemplo.com.br/api/auth/google/callback"
        return panel.google_callback("CODIGO", r["state"], "", "1.1.1.1"), r["state"]
    ctx["run"] = run
    return ctx


def finish(panel, where):
    q = dict(urllib.parse.parse_qsl(urllib.parse.urlparse(where.split("#", 1)[1]).query))
    return panel.google_finish(q["x"], "1.1.1.1", "UA")


def test_google_links_existing_user_by_verified_email_and_logs_in(panel, vera, google):
    where, state = google["run"]()
    assert where.startswith("/#/auth/done?x=") and f"s={state}" in where and "token" not in where.replace("x=", "")
    r = finish(panel, where)
    assert r["user"]["username"] == "vera" and panel.auth(r["token"])["username"] == "vera"
    assert panel.db.one("SELECT google_sub FROM users WHERE username='vera'")["google_sub"] == "sub-1"
    # PKCE: o verifier é enviado na troca do código, o secret nunca vai ao navegador
    url, data = google["calls"][0]
    assert url == "https://oauth2.googleapis.com/token" and data["code_verifier"] and data["client_secret"] == "GSEC" and data["grant_type"] == "authorization_code"
    # segunda vez: entra pelo sub, mesmo que o e-mail mude
    panel.db.x("UPDATE users SET email='outro@exemplo.com.br' WHERE username='vera'")
    assert finish(panel, google["run"]()[0])["user"]["username"] == "vera"


def test_google_state_is_single_use_and_unknown_state_rejected(panel, vera, google):
    r = panel.google_start("1.1.1.1")
    panel.google_callback("c", "estado-inventado", "", "1.1.1.1")
    google["state"] = panel._ticket_get(r["state"], "gstate")["data"]
    w1 = panel.google_callback("c", r["state"], "", "1.1.1.1")
    w2 = panel.google_callback("c", r["state"], "", "1.1.1.1")
    assert "x=" in w1 and "e=" in w2 and "x=" not in w2
    assert "e=" in panel.google_callback("c", "estado-inventado", "", "1.1.1.1")


def test_google_exchange_code_is_single_use(panel, vera, google):
    where, _ = google["run"]()
    finish(panel, where)
    with pytest.raises(PanelError):
        finish(panel, where)


@pytest.mark.parametrize("bad", [{"aud": "outro.apps.googleusercontent.com"}, {"iss": "https://evil.example.com"}, {"exp": 1}, {"nonce": "errado"},
                                 {"email_verified": False}, {"sub": ""}, {"email": ""}])
def test_google_rejects_bad_claims(panel, vera, google, bad):
    where, _ = google["run"](**bad)
    assert "e=" in where and "x=" not in where
    assert panel.db.one("SELECT google_sub FROM users WHERE username='vera'")["google_sub"] == ""


def test_google_unknown_email_is_refused_without_auto_create(panel, vera, google):
    where, _ = google["run"](sub="sub-9", email="estranho@gmail.com")
    assert "e=" in where and panel.db.one("SELECT COUNT(*) AS n FROM users")["n"] == 2


def test_google_unverified_panel_email_is_not_used_for_linking(panel, vera, google):
    panel.db.x("UPDATE users SET email_verified=0 WHERE username='vera'")
    assert "e=" in google["run"]()[0]


def test_google_blocked_for_disabled_user_and_conflicting_link(panel, admin, vera, google):
    panel.db.x("UPDATE users SET google_sub='sub-1', disabled=1 WHERE username='vera'")
    assert "e=" in google["run"]()[0]
    panel.db.x("UPDATE users SET google_sub='outro-sub', disabled=0 WHERE username='vera'")
    assert "e=" in google["run"](sub="sub-2")[0]


def test_google_auto_create_only_for_allowed_domain_never_admin(panel, admin, google):
    with pytest.raises(PanelError):
        panel.auth_settings_set(admin, {"google": {"auto_create": True}})        # exige domínios
    with pytest.raises(PanelError):
        panel.auth_settings_set(admin, {"google": {"role": "admin"}})
    panel.auth_settings_set(admin, {"google": {"auto_create": True, "domains": "escola.edu.br", "role": "dev"}})
    assert "e=" in google["run"](sub="s1", email="alguem@gmail.com")[0]                         # fora do domínio
    assert "e=" in google["run"](sub="s2", email="fake@escola.edu.br")[0]                       # domínio certo, mas sem hd (não é Workspace)
    where, _ = google["run"](sub="s3", email="Maria.Silva@escola.edu.br", hd="escola.edu.br")
    r = finish(panel, where)
    assert r["user"]["username"] == "maria.silva" and r["user"]["role"] == "dev"
    u = panel.db.one("SELECT * FROM users WHERE username='maria.silva'")
    assert u["email_verified"] == 1 and u["google_sub"] == "s3"
    where, _ = google["run"](sub="s4", email="maria.silva@escola.edu.br", hd="escola.edu.br")  # outro sub, mesmo e-mail já vinculado
    assert "e=" in where


def test_google_domain_restriction_applies_to_linking_too(panel, admin, vera, google):
    panel.auth_settings_set(admin, {"google": {"domains": "outra.com.br"}})
    assert "e=" in google["run"]()[0]


def test_google_with_2fa_asks_for_code(panel, vera, google):
    secret = security.totp_new_secret()
    panel.db.x("UPDATE users SET totp_secret=?, totp_enabled=1 WHERE username='vera'", (panel.db.seal(secret),))
    r = finish(panel, google["run"]()[0])
    assert r["need_2fa"] and "token" not in r
    tok, u = panel.login_mfa(r["mfa_ticket"], security.totp_now(secret, time.time() + 30), "1.1.1.1")
    assert u["username"] == "vera"
    assert panel.db.one("SELECT detail FROM audit WHERE action='login.ok' ORDER BY id DESC LIMIT 1")["detail"] == "google+2fa"


def test_google_token_endpoint_failure_is_friendly(panel, vera, google):
    def down(url, data):
        raise OSError("sem rede")
    panel.auth_transport = down
    r = panel.google_start("1.1.1.1")
    where = panel.google_callback("c", r["state"], "", "1.1.1.1")
    assert "e=" in where and "sem%20rede" not in where


def test_google_requires_https_public_url_and_credentials(panel, admin):
    with pytest.raises(PanelError):
        panel.auth_settings_set(admin, {"google": {"enabled": True, "client_id": CID, "secret": "x"}})   # sem URL pública
    panel.db.set_setting("public_url", "http://painel.exemplo.com.br")
    with pytest.raises(PanelError):
        panel.auth_settings_set(admin, {"google": {"enabled": True, "client_id": CID, "secret": "x"}})   # http fora de localhost
    panel.db.set_setting("public_url", "http://127.0.0.1:8090")
    panel.auth_settings_set(admin, {"google": {"enabled": True, "client_id": CID, "secret": "x"}})
    assert panel.google_enabled()
    with pytest.raises(PanelError):
        panel.auth_settings_set(admin, {"google": {"client_id": "invalido"}})
    assert "GSEC" not in json.dumps(panel.auth_settings(admin))
    raw = panel.db.conn.execute("SELECT value FROM settings WHERE key='google_client_secret'").fetchone()[0]
    assert raw.startswith("enc:")


def test_google_unlink_needs_password(panel, vera):
    panel.db.x("UPDATE users SET google_sub='abc' WHERE username='vera'")
    me = panel.auth(panel.login("vera", "Viewer-Senha-123")[0])
    with pytest.raises(PanelError):
        panel.google_unlink(me, "errada")
    panel.google_unlink(me, "Viewer-Senha-123")
    assert panel.my_profile(me)["google_linked"] is False


def test_settings_are_admin_only(panel, vera):
    viewer = panel.auth(panel.login("vera", "Viewer-Senha-123")[0])
    for fn in (lambda: panel.auth_settings(viewer), lambda: panel.auth_settings_set(viewer, {"captcha": {"mode": "off"}}), lambda: panel.admin_reset_link(viewer, "admin")):
        with pytest.raises(PanelError) as e:
            fn()
        assert e.value.status == 403


# ------------------------------------------------------------------ HTTP
def http(base, path, method="GET", body=None, token=None, follow=True):
    req = urllib.request.Request(base + path, method=method, data=None if body is None else json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json", **({"Authorization": "Bearer " + token} if token else {})})

    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, *a, **k):
            return None
    opener = urllib.request.build_opener(*([] if follow else [NoRedirect]))
    try:
        with opener.open(req, timeout=10) as r:
            raw = r.read()
            return r.status, (json.loads(raw) if raw and r.headers.get("Content-Type", "").startswith("application/json") else raw), r.headers
    except urllib.error.HTTPError as e:
        raw = e.read()
        try:
            return e.code, json.loads(raw or b"{}"), e.headers
        except ValueError:
            return e.code, raw, e.headers


def test_http_login_with_captcha_flow_and_google_redirect(tmp_path, monkeypatch):
    monkeypatch.setenv("PANEL_ADMIN_PASSWORD", ADMIN_PW)
    eng = FakeEngine()
    p = Panel(Config(data_dir=tmp_path / "d", background=False), eng)
    admin = p.auth(p.login("admin", ADMIN_PW)[0])
    p.create_user(admin, "vera", "Viewer-Senha-123", "viewer", "vera@exemplo.com.br")
    p.db.set_setting("public_url", "http://127.0.0.1:1")
    p.auth_settings_set(admin, {"captcha": {"mode": "always"}, "google": {"enabled": True, "client_id": CID, "secret": "GSEC"}})
    p.mail_sync = True
    srv = serve(p, port=0)  # porta livre: não colide com um painel rodando na máquina
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_address[1]}"
    try:
        s, cfg, _ = http(base, "/api/auth/config")
        assert s == 200 and cfg["captcha"]["required"] and cfg["google"]["enabled"] and "secret" not in json.dumps(cfg)
        s, d, _ = http(base, "/api/login", "POST", {"username": "vera", "password": "Viewer-Senha-123"})
        assert s == 401 and d["captcha_required"] is True
        s, c, h = http(base, "/api/auth/captcha")
        assert s == 200 and c["image"].startswith("data:image/svg+xml;base64,") and h["Cache-Control"] == "no-store"
        text = p.captchas._d[c["id"]][0]
        s, d, _ = http(base, "/api/login", "POST", {"username": "vera", "password": "Viewer-Senha-123", "captcha": {"id": c["id"], "answer": text}})
        assert s == 200 and d["token"]
        # a página de entrada recebe a CSP calculada pelo painel
        s, body, h = http(base, "/")
        assert s == 200 and "script-src 'self';" in h["Content-Security-Policy"]
        # retorno do Google: 302 para o fragmento da SPA (nunca devolve o token na URL)
        s, r, h = http(base, "/api/auth/google/callback?code=x&state=inexistente", follow=False)
        assert s == 302 and h["Location"].startswith("/#/auth/done?e=") and h["Cache-Control"] == "no-store"
        s, d, _ = http(base, "/api/auth/google/start", "POST", {})
        assert s == 200 and d["url"].startswith("https://accounts.google.com/o/oauth2/v2/auth?") and d["state"]
        # recuperação: resposta genérica pela API pública
        s, c, _ = http(base, "/api/auth/captcha")
        s, d, _ = http(base, "/api/auth/forgot", "POST", {"identifier": "nao-existe", "captcha": {"id": c["id"], "answer": p.captchas._d[c["id"]][0]}})
        assert s == 200 and d["ok"] and "Se existir" in d["message"]
        s, d, _ = http(base, "/api/auth/reset", "POST", {"token": "lixo", "password": "Nova-Senha-456"})
        assert s == 400 and d["invalid_link"]
        # administração exige admin
        s, _, _ = http(base, "/api/auth/settings")
        assert s == 401
    finally:
        srv.shutdown()
        srv.server_close()
        eng.shutdown()


def test_http_mfa_route_is_public_and_reports_restart(tmp_path, monkeypatch):
    """A segunda etapa é pública (usa o ticket); ticket inválido volta ao início do login."""
    monkeypatch.setenv("PANEL_ADMIN_PASSWORD", ADMIN_PW)
    eng = FakeEngine()
    p = Panel(Config(data_dir=tmp_path / "d", background=False), eng)
    srv = serve(p, port=0)  # porta livre: não colide com um painel rodando na máquina
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_address[1]}"
    try:
        s, d, _ = http(base, "/api/login/mfa", "POST", {"ticket": "x", "code": "1"})
        assert s == 401 and d["restart"] is True
    finally:
        srv.shutdown()
        srv.server_close()
        eng.shutdown()
