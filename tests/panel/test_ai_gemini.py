"""Gemini (Google AI Studio, plano gratuito): configuração, formato da chamada, chave fora de URL/log, teste de conexão e limites."""
import json
import time

import pytest

from helpers import deploy, new_app
from panel.service import PanelError

KEY = "AIzaSyTESTE-chave-falsa-123456"


class Gemini:
    """Transporte falso que imita a API do Gemini."""
    def __init__(self, reply="Causa: teste X falhou.", status=200, err=None, models=("gemini-flash-latest", "gemini-flash-lite-latest", "text-embedding-004")):
        self.calls, self.reply, self.status, self.err, self.models = [], reply, status, err, models

    def __call__(self, method, url, headers, body, timeout=15):
        self.calls.append({"method": method, "url": url, "headers": dict(headers), "body": body.decode() if body else ""})
        if self.status != 200:
            return self.status, json.dumps({"error": self.err or {"code": self.status, "message": "x"}}), {}
        if method == "GET":
            return 200, json.dumps({"models": [{"name": "models/" + m, "supportedGenerationMethods": ["embedContent"] if "embedding" in m else ["generateContent"]} for m in self.models]}), {}
        return 200, json.dumps({"candidates": [{"content": {"parts": [{"text": self.reply}]}, "finishReason": "STOP"}]}), {}


def failed_deploy(panel, admin, repo):
    return deploy(panel, new_app(panel, admin, repo, test_image="node:22", test_command="exit 1"))


def test_gemini_is_offered_first_and_defaults_model(panel, admin):
    s = panel.ai_settings()
    assert s["providers"][1]["id"] == "gemini" and s["providers"][1]["default_model"] == "gemini-flash-latest"
    with pytest.raises(PanelError):
        panel.ai_configure(admin, {"provider": "gemini", "model": ""})           # sem chave
    out = panel.ai_configure(admin, {"provider": "gemini", "key": KEY})
    assert out["model"] == "gemini-flash-latest" and out["has_key"] and KEY not in json.dumps(out)
    import sqlite3
    raw = sqlite3.connect(panel.cfg.db_path).execute("SELECT value FROM settings WHERE key='ai_key_gemini'").fetchone()[0]
    assert KEY not in raw                                                       # cifrada em disco
    assert not any(KEY in (r["detail"] or "") + (r["target"] or "") for r in panel.db.q("SELECT * FROM audit"))
    with pytest.raises(PanelError):
        panel.ai_configure(admin, {"provider": "gemini", "model": "../../x"})
    with pytest.raises(PanelError):
        panel.ai_configure(admin, {"provider": "gemini", "key": "com espaço"})


def test_gemini_request_shape_key_in_header_not_url(panel, admin, repo):
    d = failed_deploy(panel, admin, repo)
    g = Gemini()
    panel.ai_transport = g
    panel.db.x("UPDATE stages SET log=? WHERE deployment_id=? AND name='test'", ("DB_PASSWORD=hunter2\nAssertionError", d["id"]))
    panel.ai_configure(admin, {"provider": "gemini", "key": KEY})
    out = panel.ai_explain(admin, d["id"])
    c = g.calls[-1]
    assert out["ai"]["text"] == "Causa: teste X falhou." and out["ai"]["model"] == "gemini-flash-latest"
    assert c["url"] == "https://generativelanguage.googleapis.com/v1beta/models/gemini-flash-latest:generateContent"
    assert c["headers"]["x-goog-api-key"] == KEY and KEY not in c["url"] and "hunter2" not in c["body"]
    body = json.loads(c["body"])
    assert body["systemInstruction"]["parts"][0]["text"] and body["contents"][0]["role"] == "user"


def test_connection_test_lists_models_and_saves_result(panel, admin):
    g = Gemini(reply="ok")
    panel.ai_transport = g
    panel.ai_configure(admin, {"provider": "gemini", "key": KEY})
    r = panel.ai_test(admin)
    assert r["ok"] and r["models"] == ["gemini-flash-latest", "gemini-flash-lite-latest"] and r["answer"] == "ok"
    assert g.calls[0]["method"] == "GET" and KEY not in g.calls[0]["url"]
    assert panel.ai_settings()["last_test"]["ok"]


@pytest.mark.parametrize("status,err,expect", [
    (400, {"code": 400, "message": "API key not valid. Please pass a valid API key.", "details": [{"reason": "API_KEY_INVALID"}]}, "chave de API do Gemini é inválida"),
    (403, {"code": 403, "message": "Permission denied"}, "não tem permissão"),
    (404, {"code": 404, "message": "models/x is not found"}, "não encontrado"),
    (429, {"code": 429, "message": "Quota exceeded", "details": [{"@type": "type.googleapis.com/google.rpc.RetryInfo", "retryDelay": "17s"}]}, "tente de novo em 17 s"),
    (429, {"code": 429, "message": "Quota exceeded for metric generate_content_free_tier_requests, limit: 50 per day", "details": [{"quotaId": "GenerateRequestsPerDayPerProjectPerModel-FreeTier"}]}, "limite diário"),
])
def test_errors_are_explained_without_leaking_key(panel, admin, status, err, expect):
    panel.ai_transport = Gemini(status=status, err=err)
    panel.ai_configure(admin, {"provider": "gemini", "key": KEY})
    r = panel.ai_test(admin)
    assert not r["ok"] and expect in r["detail"] and KEY not in json.dumps(r)


def test_rate_limit_cooldown_avoids_hammering(panel, admin):
    g = Gemini(status=429, err={"code": 429, "message": "Quota", "details": [{"retryDelay": "30s"}]})
    panel.ai_transport = g
    panel.ai_configure(admin, {"provider": "gemini", "key": KEY})
    with pytest.raises(PanelError) as e:
        panel.ai_complete("s", "p")
    assert e.value.status == 429
    n = len(g.calls)
    with pytest.raises(PanelError) as e:
        panel.ai_complete("s", "p")
    assert len(g.calls) == n and e.value.extra["retry_in"] > 0                # não chamou de novo durante a espera
    assert panel.ai_settings()["limited_for"] > 0


def test_server_errors_retry_once(panel, admin, monkeypatch):
    monkeypatch.setattr(time, "sleep", lambda s: None)
    seq = iter([(503, json.dumps({"error": {"code": 503}}), {}), (200, json.dumps({"candidates": [{"content": {"parts": [{"text": "ok"}]}}]}), {})])
    panel.ai_transport = lambda m, u, h, b, timeout=15: next(seq)
    panel.ai_configure(admin, {"provider": "gemini", "key": KEY})
    assert panel.ai_complete("s", "p") == "ok"


def test_auto_explain_runs_in_background_on_failure(panel, admin, repo):
    g = Gemini(reply="auto ok")
    panel.ai_transport = g
    panel.ai_configure(admin, {"provider": "gemini", "key": KEY, "auto": True})
    d = failed_deploy(panel, admin, repo)
    end = time.time() + 5
    while time.time() < end and not (panel.deployment_view(d["id"])["diagnosis"] or {}).get("ai"):
        time.sleep(0.05)
    assert panel.deployment_view(d["id"])["diagnosis"]["ai"]["text"] == "auto ok"
