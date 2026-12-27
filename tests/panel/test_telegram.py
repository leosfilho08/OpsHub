"""Canal Telegram: token, quem recebe, envio, botões e erros do serviço explicados."""
import io
import json
import urllib.error

import pytest

from panel import telegram
from panel.db import SEALED_SETTINGS
from panel.errors import PanelError

TOKEN = "123456789:" + "AbC-dEf_" * 4 + "xyz"          # montado em partes: é só um exemplo
OTHER = "987654321:" + "ZzYy-Xx_" * 4 + "abc"
ACTIONS = [{"label": "Voltar versão", "url": "https://painel.exemplo.com/#/action/y", "style": "danger"}]


class FakeTelegram:
    """Responde como a Bot API: {"ok": true, "result": …} ou erro HTTP com "description"."""
    def __init__(self):
        self.calls, self.errors = [], {}
        self.updates = [{"update_id": 1, "message": {"chat": {"id": 555, "type": "private", "first_name": "Ana", "last_name": "Souza"}, "text": "/start"}},
                        {"update_id": 2, "my_chat_member": {"chat": {"id": -1001, "type": "supergroup", "title": "Equipe de TI"}}},
                        {"update_id": 3, "message": {"chat": {"id": 555, "type": "private", "first_name": "Ana", "last_name": "Souza"}}},
                        {"update_id": 4, "channel_post": {"chat": {"id": -1002, "type": "channel", "title": "Avisos"}}}]

    def __call__(self, req):
        _, _, _, bot, method = req.full_url.split("/")
        body = json.loads(req.data)
        self.calls.append((bot, method, body))
        fail = self.errors.get(body.get("chat_id")) or self.errors.get(method)
        if fail:
            code, said, params = fail
            if params:
                self.errors.clear()
            raise urllib.error.HTTPError(req.full_url, code, "x", {}, io.BytesIO(json.dumps({"ok": False, "error_code": code, "description": said, "parameters": params}).encode()))
        return json.dumps({"ok": True, "result": {"getMe": {"username": "avisos_bot"}, "getUpdates": self.updates}.get(method, {})}).encode()

    def sent(self):
        return [body for _, method, body in self.calls if method == "sendMessage"]


@pytest.fixture
def tg(panel, admin):
    fake = panel.notifier.opener = FakeTelegram()
    panel.notifier.sync = True
    panel.notify_configure(admin, {"telegram": {"token": TOKEN}})
    return fake


def add(panel, admin, chat="555", name="Ana"):
    panel.notify_configure(admin, {"telegram": {"add": {"id": chat, "name": name}}})


def test_token_is_checked_sealed_and_never_shown(panel, admin, tg):
    s = panel.notify_settings(admin)
    assert s["telegram"]["bot"] == "avisos_bot" and s["telegram"]["has_token"] and not s["telegram"]["ready"]
    assert TOKEN not in json.dumps(s)
    assert "tg_token" in SEALED_SETTINGS
    with pytest.raises(PanelError, match="BotFather"):
        panel.notify_configure(admin, {"telegram": {"token": "minhasenha1"}})
    tg.errors["getMe"] = (401, "Unauthorized", None)
    with pytest.raises(PanelError, match="recusou o token"):
        panel.notify_configure(admin, {"telegram": {"token": OTHER}})
    assert panel.db.setting("tg_token") == TOKEN                       # o que funcionava continua


def test_conversations_are_found_once_and_chosen_ones_leave_the_list(panel, admin, tg):
    r = panel.telegram_chats(admin)
    assert r["bot"] == "avisos_bot"
    assert r["chats"] == [{"id": "555", "name": "Ana Souza", "kind": "pessoa"}, {"id": "-1001", "name": "Equipe de TI", "kind": "grupo"}, {"id": "-1002", "name": "Avisos", "kind": "canal"}]
    add(panel, admin)
    assert "555" not in [c["id"] for c in panel.telegram_chats(admin)["chats"]]
    with pytest.raises(PanelError, match="já recebe"):
        add(panel, admin)
    with pytest.raises(PanelError, match="inválida"):
        add(panel, admin, "abc def")
    tg.errors["getUpdates"] = (409, "Conflict: can't use getUpdates method while webhook is active", None)
    with pytest.raises(PanelError, match="outro programa"):
        panel.telegram_chats(admin)


def test_alert_goes_to_every_conversation_with_buttons(panel, admin, tg):
    add(panel, admin)
    add(panel, admin, "-1001", "Equipe de TI")
    panel.notifier.send("deploy.failed", "Loja <b>não</b> publicou", "erro & detalhe", actions=ACTIONS)
    first, second = tg.sent()
    assert [first["chat_id"], second["chat_id"]] == ["555", "-1001"]
    assert "&lt;b&gt;não&lt;/b&gt;" in first["text"] and "erro &amp; detalhe" in first["text"] and first["parse_mode"] == "HTML"
    assert first["reply_markup"]["inline_keyboard"] == [[{"text": "Voltar versão", "url": ACTIONS[0]["url"]}]]
    assert panel.notify_settings(admin)["last"]["telegram"]["ok"]
    panel.notify_configure(admin, {"telegram": {"remove": "555"}})
    assert [t["id"] for t in panel.notify_settings(admin)["telegram"]["to"]] == ["-1001"]


def test_local_address_becomes_text_because_telegram_refuses_the_button():
    body = telegram.message("t", "d", [{"label": "Aprovar", "url": "http://localhost:8090/#/action/x"}])
    assert "reply_markup" not in body and "Aprovar: http://localhost:8090/#/action/x" in body["text"]
    assert len(telegram.message("t", "x" * 9000, [])["text"]) < 4096


def test_one_refused_conversation_does_not_stop_the_others(panel, admin, tg):
    add(panel, admin)
    add(panel, admin, "-1001", "Equipe de TI")
    tg.errors["555"] = (403, "Forbidden: bot was blocked by the user", None)
    r = panel.notify_test(admin, "telegram")
    assert [x["ok"] for x in r["results"]] == [False, True] and [x["target"] for x in r["results"]] == ["Ana", "Equipe de TI"]
    assert "Reiniciar" in r["results"][0]["detail"] and TOKEN not in json.dumps(r)


def test_group_that_changed_number_is_followed(panel, admin, tg):
    add(panel, admin, "-77", "Equipe")
    tg.errors["-77"] = (400, "Bad Request: group chat was upgraded to a supergroup chat", {"migrate_to_chat_id": -10077})
    assert panel.notify_test(admin, "telegram")["ok"]
    assert tg.sent()[-1]["chat_id"] == "-10077" and panel.notify_settings(admin)["telegram"]["to"] == [{"id": "-10077", "name": "Equipe"}]


def test_waits_once_when_asked_to_slow_down(panel, admin, tg, monkeypatch):
    slept = []
    monkeypatch.setattr(telegram.time, "sleep", slept.append)
    add(panel, admin)
    tg.errors["555"] = (429, "Too Many Requests: retry after 3", {"retry_after": 3})
    assert panel.notify_test(admin, "telegram")["ok"] and slept == [3]
    tg.errors["555"] = (429, "Too Many Requests: retry after 900", {"retry_after": 900})
    assert not panel.notify_test(admin, "telegram")["ok"] and slept == [3]


def test_removing_the_channel_erases_everything(panel, admin, tg):
    add(panel, admin)
    panel.notify_configure(admin, {"telegram": {"clear": True}})
    assert not any(panel.db.setting(k) for k in ("tg_token", "tg_bot", "tg_to"))
    with pytest.raises(PanelError, match="token do bot primeiro"):
        panel.telegram_chats(admin)


def test_only_admin_touches_the_channel(panel, admin):
    panel.create_user(admin, "leitor", "Senha-forte-123", "viewer")
    viewer = panel.db.one("SELECT * FROM users WHERE username='leitor'")
    with pytest.raises(PanelError):
        panel.telegram_chats(viewer)
