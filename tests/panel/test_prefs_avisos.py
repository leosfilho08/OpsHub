"""Preferências de acessibilidade por pessoa, canais de aviso com teste de verdade e proteção contra senha no lugar da chave."""
import io
import json
import re
import smtplib
import urllib.error
from pathlib import Path

import pytest

from panel import prefs
from panel.notify import EVENTS, GROUPS, ICON, explain
from panel.service import PanelError

JS = Path(__file__).resolve().parents[2] / "panel/static/js"
SLACK, DISCORD = "https://hooks.slack.com/services/T/B/abcd", "https://discord.com/api/webhooks/1/wxyz"
GOOD_KEY, OTHER_KEY = "AIzaSy" + "a" * 33, "AQ." + "b" * 50


# ------------------------------------------------------------------ preferências
def test_prefs_follow_the_person_and_are_validated(panel, admin):
    assert panel.my_prefs(admin) is None
    panel.set_my_prefs(admin, {"text": "125", "hv_btn": "outline"})
    assert panel.my_prefs(admin) == {"text": "125", "hv_btn": "outline"}
    vera = panel.create_user(admin, "vera", "Vera-Senha-12345", "viewer")
    vera = panel.db.one("SELECT * FROM users WHERE username='vera'")
    assert panel.my_prefs(vera) is None                         # a escolha de um não muda a tela do outro
    for bad in ({"text": "999"}, {"onclick": "x"}, {"theme": ["dark"]}, "x"):
        with pytest.raises(PanelError):
            panel.set_my_prefs(admin, bad)


def test_screen_and_server_know_the_same_options():
    src = (JS / "core/prefs.js").read_text()
    defaults = dict(re.findall(r"^  (\w+): '([^']+)',$", src.split("const DEFAULTS = {")[1].split("};")[0], re.M))
    assert set(defaults) == set(prefs.OPTIONS) and all(v in prefs.OPTIONS[k] for k, v in defaults.items())


def test_keys_of_other_services_are_never_password_fields():
    """Campo de senha é preenchido sozinho pelo navegador com a senha do painel; chave e token usam core/secret.js."""
    loose = [f"{p.name}:{n}" for p in JS.rglob("*.js") for n, line in enumerate(p.read_text().splitlines(), 1)
             if "type: 'password'" in line and "current-password" not in line and "new-password" not in line]
    assert loose == []


# ------------------------------------------------------------------ chave da IA
class Google:
    def __init__(self, ok=(GOOD_KEY,)):
        self.ok, self.sent, self.budget = ok, [], 0

    def __call__(self, method, url, headers, body, timeout=15):
        self.sent.append(headers["x-goog-api-key"])
        if headers["x-goog-api-key"] not in self.ok:
            return 400, json.dumps({"error": {"code": 400, "message": "API key not valid.", "details": [{"reason": "API_KEY_INVALID"}]}}), {}
        if method == "GET":
            return 200, json.dumps({"models": [{"name": "models/gemini-flash-latest", "supportedGenerationMethods": ["generateContent"]}]}), {}
        self.budget = json.loads(body)["generationConfig"]["maxOutputTokens"]
        return 200, json.dumps({"candidates": [{"content": {"parts": [{"text": "pensando...", "thought": True}, {"text": "ok"}]}}]}), {}


def test_browser_password_is_not_accepted_nor_sent_as_gemini_key(panel, admin):
    g = panel.ai_transport = Google()
    with pytest.raises(PanelError) as e:
        panel.ai_connect(admin, {"provider": "gemini", "key": "minhasenha1"})
    assert "11 caracteres" in str(e.value) and "minhasenha1" not in str(e.value)
    # instalação que já salvou a senha antes desta versão: avisa, não envia e não mostra o final dela
    panel.db.set_setting("ai_provider", "gemini")
    panel.db.set_setting("ai_model", "gemini-flash-latest")
    panel.db.set_setting("ai_key", "minhasenha1")
    s = panel.ai_settings()
    assert s["key_problem"] and s["key_hint"] == "" and "nha1" not in json.dumps(s)
    assert not panel.ai_test(admin)["ok"]
    with pytest.raises(PanelError):
        panel.ai_complete("s", "p")
    assert g.sent == []


def test_connect_saves_tests_and_keeps_the_key_that_worked(panel, admin):
    g = panel.ai_transport = Google()
    r = panel.ai_connect(admin, {"provider": "gemini", "key": GOOD_KEY})
    assert r["ok"] and r["answer"] == "ok" and g.budget > 2000        # sobra para o modelo pensar antes de responder
    r = panel.ai_connect(admin, {"provider": "gemini", "key": OTHER_KEY})
    assert not r["ok"] and r["restored"] and panel.db.setting("ai_key_gemini") == GOOD_KEY


def test_key_of_one_provider_never_goes_to_another(panel, admin):
    panel.ai_transport = Google()
    panel.ai_configure(admin, {"provider": "gemini", "key": GOOD_KEY})
    panel.ai_configure(admin, {"provider": "none"})
    assert panel.db.setting("ai_key_gemini") == GOOD_KEY                      # desligar não apaga
    panel.ai_configure(admin, {"provider": "openai", "model": "llama3.1", "url": "http://localhost:11434/v1"})
    assert panel.db.setting("ai_key_openai") == "" and not panel.ai_settings()["has_key"]
    assert panel.db.setting("ai_key_gemini") == GOOD_KEY               # trocar de provedor não apaga a do outro


# ------------------------------------------------------------------ canais de aviso
def test_webhooks_are_added_and_removed_one_by_one(panel, admin):
    panel.notify_configure(admin, {"webhook_add": SLACK})
    panel.notify_configure(admin, {"webhook_add": DISCORD})
    with pytest.raises(PanelError):
        panel.notify_configure(admin, {"webhook_add": SLACK})
    s = panel.notify_settings(admin)
    assert [w["label"] for w in s["webhooks"]] == ["Slack", "Discord"] and SLACK not in json.dumps(s)
    panel.notify_configure(admin, {"webhook_remove": 0})
    assert panel.db.setting("notify_webhook") == DISCORD
    with pytest.raises(PanelError):
        panel.notify_configure(admin, {"webhook_remove": 5})


def test_channel_test_tells_what_happened_in_each_target(panel, admin):
    def opener(req):
        assert req.get_header("User-agent") and "Python" not in req.get_header("User-agent")        # o Discord recusa o padrão do Python
        if "discord" in req.full_url:
            raise urllib.error.HTTPError(req.full_url, 404, "Not Found", {}, io.BytesIO(b'{"message": "Unknown Webhook"}'))
    panel.notifier.opener = opener
    with pytest.raises(PanelError):
        panel.notify_test(admin, "webhook")
    panel.notify_configure(admin, {"webhook": f"{SLACK} {DISCORD}"})
    r = panel.notify_test(admin, "webhook")
    assert [x["ok"] for x in r["results"]] == [True, False] and not r["ok"]
    assert "Unknown Webhook" in r["results"][1]["detail"] and DISCORD not in json.dumps(r)
    assert panel.notify_settings(admin)["last"]["webhook"]["ok"] is False
    panel.notify_configure(admin, {"webhook_remove": 1})
    assert panel.notify_settings(admin)["last"]["webhook"] is None     # mudou o canal: o resultado antigo não vale


def test_whatsapp_refuses_a_password_and_flags_a_saved_one(panel, admin):
    with pytest.raises(PanelError) as e:
        panel.notify_configure(admin, {"whatsapp": {"token": "minhasenha1"}})
    assert "EAA" in str(e.value)
    panel.db.set_setting("wa_token", "minhasenha1")
    assert panel.notify_settings(admin)["whatsapp"]["token_problem"]
    panel.notify_configure(admin, {"whatsapp": {"clear": True}})
    assert not panel.notify_settings(admin)["whatsapp"]["has_token"]


def test_mail_on_port_465_starts_encrypted(panel, admin, monkeypatch):
    used = []

    class Fake:
        def __init__(self, host, port, **kw): used.append((type(self).__name__, port))
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def starttls(self): used.append("starttls")
        def login(self, u, p): raise smtplib.SMTPAuthenticationError(535, b"bad")
        def send_message(self, m): used.append("enviado")

    class FakeSSL(Fake):
        pass
    monkeypatch.setattr(smtplib, "SMTP", Fake)
    monkeypatch.setattr(smtplib, "SMTP_SSL", FakeSSL)
    panel.notify_configure(admin, {"smtp_host": "smtp.x.com", "smtp_port": 465, "smtp_to": "a@b.com"})
    assert panel.notify_test(admin, "email")["ok"] and used == [("FakeSSL", 465), "enviado"]
    panel.notify_configure(admin, {"smtp_port": 587, "smtp_user": "u", "smtp_password": "segredo-x"})
    r = panel.notify_test(admin, "email")
    assert "senha de app" in r["results"][0]["detail"] and ("Fake", 587) in used and "starttls" in used


def test_every_event_has_a_friendly_name_and_icon():
    assert len(EVENTS) == len(set(EVENTS)) == 19 and set(EVENTS) <= set(ICON)
    assert all(name and "." not in name for _, _, items in GROUPS for _, name in items)


def test_network_errors_are_explained():
    assert "recusada" in explain(urllib.error.URLError(ConnectionRefusedError()), "webhook")
    assert "a tempo" in explain(TimeoutError(), "email")


def test_local_public_url_is_flagged(panel, admin):
    for url, local in (("http://127.0.0.1:8090", True), ("http://localhost:8090", True), ("https://painel.exemplo.com.br", False), ("", False)):
        panel.notify_configure(admin, {"public_url": url})
        assert panel.notify_settings(admin)["public_url_local"] is local
