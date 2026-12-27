"""Credenciais guardadas: situação, datas, histórico de testes, e a regra de que falha de conexão nunca apaga nem invalida uma chave."""
import json

import pytest

from panel.credentials import KEEP, failure_kind
from panel.service import PanelError

KEY = "AIzaSyTESTE-chave-falsa-123456"
KEY2 = "AIzaSyOUTRA-chave-falsa-654321"
CLAUDE = "sk-ant-teste-abcdef123456"


class Provider:
    """Transporte falso: responde sempre com o mesmo status e guarda para onde cada chave foi."""
    def __init__(self, status=200):
        self.status, self.seen = status, []

    def __call__(self, method, url, headers, body, timeout=15):
        self.seen.append((url, headers.get("x-goog-api-key") or headers.get("x-api-key") or headers.get("authorization", "")))
        if self.status != 200:
            return self.status, json.dumps({"error": {"code": self.status, "message": "x"}}), {}
        if method == "GET":
            return 200, json.dumps({"models": [{"name": "models/gemini-flash-latest", "supportedGenerationMethods": ["generateContent"]}]}), {}
        if "anthropic" in url:
            return 200, json.dumps({"content": [{"text": "ok"}]}), {}
        return 200, json.dumps({"candidates": [{"content": {"parts": [{"text": "ok"}]}}]}), {}


def provider(panel, pid):
    return next(p for p in panel.ai_settings()["providers"] if p["id"] == pid)


@pytest.fixture(autouse=True)
def no_wait(monkeypatch):
    monkeypatch.setattr("panel.assistant.time.sleep", lambda s: None)


def test_each_provider_keeps_its_own_key_and_changing_model_asks_nothing(panel, admin):
    t = panel.ai_transport = Provider()
    panel.ai_save(admin, "gemini", {"key": KEY})
    panel.ai_save(admin, "anthropic", {"key": CLAUDE, "model": "claude-x"})
    assert panel.ai_settings()["provider"] == "gemini"                      # o primeiro configurado entra em uso; o segundo só fica pronto
    panel.ai_save(admin, "gemini", {"model": "gemini-pro-latest"})
    g, a = provider(panel, "gemini"), provider(panel, "anthropic")
    assert g["model"] == "gemini-pro-latest" and g["credential"]["hint"] == "…3456" and a["credential"]["saved"]
    panel.ai_use(admin, {"provider": "anthropic"})
    assert panel.ai_complete("s", "p") == "ok" and t.seen[-1][1] == CLAUDE
    panel.ai_use(admin, {"provider": "none"})
    assert provider(panel, "gemini")["credential"]["saved"] and provider(panel, "anthropic")["credential"]["saved"]
    out = json.dumps(panel.ai_settings())
    assert KEY not in out and CLAUDE not in out


@pytest.mark.parametrize("status,state", [(503, "provider_down"), (500, "provider_down"), (429, "rate_limited"), (0, "network"), (404, "model_unavailable"), (401, "auth"), (403, "auth")])
def test_failure_names_the_real_reason_and_never_touches_the_key(panel, admin, status, state):
    panel.ai_save(admin, "gemini", {"key": KEY})
    panel.ai_transport = Provider(status)
    r = panel.ai_test_provider(admin, "gemini")
    p = provider(panel, "gemini")
    assert not r["ok"] and r["kind"] == state and p["state"] == state
    assert panel.db.setting("ai_key_gemini") == KEY and panel.ai_settings()["provider"] == "gemini"
    assert r["soft"] == (state in ("provider_down", "rate_limited", "network"))


def test_state_history_and_dates_follow_the_life_of_the_key(panel, admin):
    assert provider(panel, "gemini")["state"] == "none"
    panel.ai_save(admin, "gemini", {"key": KEY})
    p = provider(panel, "gemini")
    assert p["state"] == "saved" and p["credential"]["updated_at"] and p["credential"]["last_test"] is None
    panel.ai_transport = Provider()
    for _ in range(KEEP + 3):
        panel.ai_test_provider(admin, "gemini")
    p = provider(panel, "gemini")
    assert p["state"] == "connected" and len(p["credential"]["history"]) == KEEP and p["credential"]["history"][0]["by"] == admin["username"]
    at = p["credential"]["updated_at"]
    panel.ai_save(admin, "gemini", {"key": KEY})                            # a mesma chave de novo não é uma troca
    assert provider(panel, "gemini")["credential"]["updated_at"] == at
    panel.ai_save(admin, "gemini", {"key": KEY2})
    p = provider(panel, "gemini")
    assert p["state"] == "saved" and p["credential"]["updated_at"] > at and p["credential"]["history"]     # o teste antigo não vale para a chave nova


def test_rejected_replacement_brings_the_working_key_back(panel, admin):
    panel.ai_transport = Provider()
    panel.ai_test_provider(admin, "gemini", {"key": KEY})
    panel.ai_transport = Provider(401)
    r = panel.ai_test_provider(admin, "gemini", {"key": KEY2})
    assert r["restored"] and panel.db.setting("ai_key_gemini") == KEY
    panel.ai_transport = Provider(503)                                      # provedor fora do ar não diz nada sobre a chave: a nova fica
    r = panel.ai_test_provider(admin, "gemini", {"key": KEY2})
    assert not r.get("restored") and panel.db.setting("ai_key_gemini") == KEY2


def test_removing_one_key_leaves_the_others(panel, admin):
    panel.ai_save(admin, "gemini", {"key": KEY})
    panel.ai_save(admin, "anthropic", {"key": CLAUDE, "model": "claude-x"})
    panel.ai_remove_key(admin, "gemini")
    assert panel.ai_settings()["provider"] == "none" and not provider(panel, "gemini")["credential"]["saved"] and provider(panel, "anthropic")["credential"]["saved"]
    with pytest.raises(PanelError):
        panel.ai_remove_key({**admin, "role": "dev"}, "anthropic")
    with pytest.raises(PanelError):
        panel.ai_save(admin, "outro", {})


def test_old_single_key_moves_to_its_owner(panel, admin):
    for k, v in {"ai_provider": "openai", "ai_model": "gpt-x", "ai_url": "http://localhost:1/v1", "ai_key": "sk-antiga-123456"}.items():
        panel.db.set_setting(k, v)
    s = panel.ai_settings()
    assert s["provider"] == "openai" and s["model"] == "gpt-x" and s["has_key"] and panel.db.setting("ai_key") == ""
    assert panel.db.one("SELECT value FROM settings WHERE key='ai_key_openai'")["value"] == "sk-antiga-123456"


def test_git_token_test_is_remembered_without_changing_the_token(panel, admin):
    tok = "ghp_" + "a" * 36
    panel.github_configure(admin, {"token": tok})
    panel.github_transport = lambda m, u, h, b=None, timeout=15: (503, "{}", {})
    with pytest.raises(PanelError) as e:
        panel.github_test(admin)
    c = panel.github_settings()["credential"]
    assert "fora do ar" in str(e.value) and c["saved"] and c["last_test"]["kind"] == "provider_down" and c["last_test"]["soft"]
    panel.github_transport = lambda m, u, h, b=None, timeout=15: (200, json.dumps({"login": "ana"}), {})
    panel.github_test(admin)
    c = panel.github_settings()["credential"]
    assert c["last_test"]["ok"] and "ana" in c["last_test"]["detail"] and len(c["history"]) == 2 and tok not in json.dumps(panel.github_settings())


def test_registry_password_is_replaced_without_registering_again(panel, admin):
    r = panel.registry_add(admin, {"name": "ghcr", "host": "ghcr.io", "username": "ana", "password": "senha-antiga"})
    panel.registry_update(admin, r["id"], {"password": "senha-nova"})
    row = panel.db.one("SELECT username,secret,updated_at,created_at FROM registries WHERE id=?", (r["id"],))
    assert row["username"] == "ana" and row["secret"] == "senha-nova" and row["updated_at"] >= row["created_at"]


def test_http_status_translation():
    assert [failure_kind(s) for s in (0, 401, 403, 429, 500, 503, 418)] == ["network", "auth", "auth", "rate_limited", "provider_down", "provider_down", "other"]
