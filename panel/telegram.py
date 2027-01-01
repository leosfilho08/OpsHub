"""Avisos pelo Telegram, com um bot da própria equipe (Bot API). Quem recebe precisa ter falado com o bot antes: o Telegram não deixa um bot começar a conversa."""
import html
import json
import re
import time
import urllib.error
import urllib.request
from typing import Any
from urllib.parse import urlsplit

API = "https://api.telegram.org"
TOKEN = re.compile(r"\d{5,14}:[A-Za-z0-9_-]{30,}")
CHAT = re.compile(r"-?\d{1,20}|@[A-Za-z]\w{3,31}")
TOKEN_HINT = "isto não parece um token do Telegram: o do @BotFather tem números, dois-pontos e umas 35 letras (123456789:AAE…). Copie de novo e cole aqui"
MAX_TEXT, MAX_WAIT = 3500, 30
KIND = {"private": "pessoa", "group": "grupo", "supergroup": "grupo", "channel": "canal"}
SAID = [("bot was blocked", "a pessoa bloqueou o bot. Peça para ela abrir a conversa e tocar em Reiniciar"),
        ("can't initiate", "a pessoa ainda não falou com o bot. Peça para ela abrir a conversa e tocar em Iniciar"),
        ("user is deactivated", "esta conta do Telegram não existe mais"),
        ("chat not found", "conversa não encontrada. Abra o bot e toque em Iniciar ou, no caso de um grupo, coloque o bot nele"),
        ("kicked", "o bot foi retirado deste grupo ou canal. Coloque de novo"),
        ("not a member", "o bot não está neste grupo ou canal. Coloque o bot nele"),
        ("need administrator rights", "o bot precisa ser administrador do canal para publicar nele"),
        ("not enough rights", "o bot não tem permissão para escrever nesta conversa"),
        ("webhook is active", "este bot já é usado por outro programa. Crie um só para a Opsteira no @BotFather")]


class TelegramError(Exception):
    def __init__(self, code, said, params=None) -> None:
        self.code, self.params = code, params or {}
        known = next((text for part, text in SAID if part in said.lower()), "")
        super().__init__("o Telegram recusou o token. Copie de novo no @BotFather" if code in (401, 404) else known or f"o Telegram recusou a mensagem, código {code}" + (f": {said[:160]}" if said else ""))


def call(opener, token, method, **body):
    req = urllib.request.Request(f"{API}/bot{token}/{method}", data=json.dumps(body).encode(), method="POST", headers={"Content-Type": "application/json", "User-Agent": "Opsteira-Notificacoes/1.0"})
    try:
        return json.loads(opener(req)).get("result")
    except urllib.error.HTTPError as e:
        try:
            said = json.loads(e.read(4000))
        except (OSError, ValueError):
            said = {}
        raise TelegramError(e.code, str(said.get("description") or ""), said.get("parameters")) from None


def bot_name(opener, token) -> str:
    return str((call(opener, token, "getMe") or {}).get("username") or "")


def conversations(opener, token) -> list[Any]:
    """Quem falou com o bot nas últimas 24 horas (o tempo que o Telegram guarda), sem repetir: [{"id", "name", "kind"}]."""
    found = {}
    for update in call(opener, token, "getUpdates", limit=100, allowed_updates=["message", "channel_post", "my_chat_member"]) or []:
        for part in ("message", "channel_post", "my_chat_member"):
            chat = (update.get(part) or {}).get("chat")
            if chat:
                name = chat.get("title") or " ".join(filter(None, (chat.get("first_name"), chat.get("last_name")))) or chat.get("username") or str(chat["id"])
                found[str(chat["id"])] = {"id": str(chat["id"]), "name": name[:80], "kind": KIND.get(chat.get("type"), "conversa")}
    return list(found.values())


def opens_in_telegram(url) -> bool:
    """O Telegram recusa a mensagem inteira quando um botão aponta para um endereço sem ponto, como localhost."""
    return "." in (urlsplit(url).hostname or "")


def message(title, text, actions) -> dict[str, Any]:
    """Corpo da mensagem: título em negrito e as ações como botões; a que não pode ser botão vai escrita."""
    buttons = [a for a in actions if opens_in_telegram(a["url"])]
    lines = [f"<b>{html.escape(title)}</b>"] + ([html.escape(text[:MAX_TEXT])] if text else []) + [html.escape(f"{a['label']}: {a['url']}") for a in actions if a not in buttons]
    out = {"text": "\n".join(lines), "parse_mode": "HTML", "link_preview_options": {"is_disabled": True}}
    if buttons:
        out["reply_markup"] = {"inline_keyboard": [[{"text": a["label"], "url": a["url"]}] for a in buttons]}
    return out


def send(opener, token, chat, body, on_move=lambda old, new: None):
    """Envia; espera uma vez quando o Telegram pede calma e segue o grupo que mudou de número ao virar supergrupo."""
    try:
        return call(opener, token, "sendMessage", chat_id=chat, **body)
    except TelegramError as e:
        wait, moved = e.params.get("retry_after"), e.params.get("migrate_to_chat_id")
        if moved:
            on_move(chat, str(moved))
            chat = str(moved)
        elif wait and wait <= MAX_WAIT:
            time.sleep(wait)
        else:
            raise
    return call(opener, token, "sendMessage", chat_id=chat, **body)
