"""Canais de aviso (Slack, Teams, Discord, webhook, WhatsApp, Telegram e e-mail) e o teste de cada um."""
import json
import re
from typing import Any
from urllib.parse import urlsplit

from . import telegram
from .area import Area
from .errors import PanelError
from .notify import CHANNELS, EVENTS, GROUPS, KINDS, explain

LOCAL = re.compile(r"^(localhost|.*\.localhost|127\..*|0\.0\.0\.0|\[::1\])$")
WHATSAPP_HINT = ("isto não parece um token do WhatsApp: o da Meta começa com “EAA” e tem mais de 100 letras. "
                 "Pode ser uma senha que o navegador preencheu sozinho; copie o token no painel da Meta e cole de novo")


def local_address(url) -> bool:
    """O endereço só abre no próprio computador do painel."""
    return bool(url and LOCAL.match(urlsplit(url).hostname or ""))


def whatsapp_token_ok(token) -> bool:
    return bool(re.fullmatch(r"EAA\S+|\S{40,}", token))


class NotifyConfigMixin(Area):
    def notify_settings(self, actor) -> dict[str, Any]:
        self.require(actor, "admin")
        c = self.p.notifier.config()
        hook = c["webhook"]
        wa, tg = self.p.notifier.whatsapp(), self.p.notifier.telegram()
        urls = hook.split()
        base = self.db.setting("public_url")
        return {"webhook": ("\n".join((u[:28] + "••••") for u in urls)), "has_webhook": bool(hook), "channels": [self.p.notifier.kind_of(u) for u in urls],
                "webhooks": [{"kind": self.p.notifier.kind_of(u), "label": KINDS[self.p.notifier.kind_of(u)], "host": urlsplit(u).hostname or "", "tail": u[-4:]} for u in urls],
                "whatsapp": {"phone_id": wa["phone_id"], "has_token": bool(wa["token"]), "credential": self.p.access.credential_info("notify:whatsapp", "wa_token"), "to": ",".join(wa["to"]), "ready": wa["ready"],
                             "token_problem": WHATSAPP_HINT if wa["token"] and not whatsapp_token_ok(wa["token"]) else ""},
                "telegram": {"bot": tg["bot"], "has_token": bool(tg["token"]), "credential": self.p.access.credential_info("notify:telegram", "tg_token"), "to": tg["to"], "ready": tg["ready"]},
                "public_url": base, "public_url_local": local_address(base), "smtp_host": c["smtp_host"], "smtp_port": c["smtp_port"],
                "smtp_user": c["smtp_user"], "has_smtp_password": bool(c["smtp_password"]), "smtp_credential": self.p.access.credential_info("notify:email", "smtp_password", tail=False), "smtp_from": c["smtp_from"], "smtp_to": ",".join(c["smtp_to"]),
                "events": c["events"], "all_events": list(EVENTS), "last": {ch: self.p.notifier.last(ch) for ch in CHANNELS},
                "event_groups": [{"id": i, "label": label, "events": [{"id": e, "label": name} for e, name in items]} for i, label, items in GROUPS]}

    @staticmethod
    def _webhook_url(u):
        if not re.match(r"^https?://[^\s]+$", u):
            raise PanelError("cada webhook deve começar com http:// ou https:// (um por linha)")
        return u

    def _notify_webhooks(self, d) -> None:
        urls = self.db.setting("notify_webhook").split()
        hook = d.get("webhook")
        if hook is not None and "••••" not in hook:
            urls = [self._webhook_url(u) for u in hook.split()]
        if d.get("webhook_add"):
            new = self._webhook_url(str(d["webhook_add"]).strip())
            if new in urls:
                raise PanelError("este endereço já está na lista")
            urls.append(new)
        if d.get("webhook_remove") is not None:
            i = d["webhook_remove"]
            if not isinstance(i, int) or not 0 <= i < len(urls):
                raise PanelError("webhook não encontrado", 404)
            urls.pop(i)
        self._save_channel("webhook", {"notify_webhook": " ".join(urls)})

    def _save_channel(self, channel, values) -> None:
        """Grava só o que mudou; se algo mudou, o resultado do último envio deixa de valer."""
        changed = {k: v for k, v in values.items() if v != self.db.setting(k)}
        for k, v in changed.items():
            self.db.set_setting(k, v)
        if changed:
            self.db.set_setting(f"notify_last_{channel}", "")

    def _notify_whatsapp(self, w) -> None:
        out = {}
        if w.get("phone_id") is not None:
            if w["phone_id"] and not str(w["phone_id"]).isdigit():
                raise PanelError("ID do número do WhatsApp deve ter só dígitos")
            out["wa_phone_id"] = str(w["phone_id"])
        if w.get("to") is not None:
            nums = [x.strip() for x in str(w["to"]).replace(";", ",").split(",") if x.strip()]
            if any(not n.isdigit() or not 8 <= len(n) <= 15 for n in nums):
                raise PanelError("números do WhatsApp: só dígitos com DDI e DDD, ex.: 5581999990000")
            out["wa_to"] = ",".join(nums)
        token = str(w.get("token") or "").strip()
        if token and token != "••••":
            if not whatsapp_token_ok(token):
                raise PanelError(WHATSAPP_HINT)
            out["wa_token"] = token
        if w.get("clear"):
            out = {"wa_phone_id": "", "wa_to": "", "wa_token": ""}
        self._save_channel("whatsapp", out)

    def _notify_telegram(self, t) -> None:
        if t.get("clear"):
            return self._save_channel("telegram", {"tg_token": "", "tg_bot": "", "tg_to": ""})
        out, now = {}, self.p.notifier.telegram()
        token = str(t.get("token") or "").strip()
        if token:
            if not telegram.TOKEN.fullmatch(token):
                raise PanelError(telegram.TOKEN_HINT)
            out = {"tg_token": token, "tg_bot": self._telegram_bot(token)}
        to = now["to"]
        if isinstance(t.get("add"), dict):
            chat = str(t["add"].get("id") or "").strip()
            if not telegram.CHAT.fullmatch(chat):
                raise PanelError("conversa inválida: use o número dela ou o @nome de um canal público")
            if chat in [x["id"] for x in to]:
                raise PanelError("esta conversa já recebe os avisos", 409)
            to = [*to, {"id": chat, "name": str(t["add"].get("name") or chat).strip()[:80]}]
        if t.get("remove"):
            to = [x for x in to if x["id"] != str(t["remove"])]
        if to != now["to"]:
            out["tg_to"] = json.dumps(to, ensure_ascii=False)
        self._save_channel("telegram", out)

    def _telegram_bot(self, token):
        """Nome do bot. Token recusado não é salvo; sem internet, salva e o teste mostra o motivo depois."""
        try:
            return telegram.bot_name(self.p.notifier.opener, token)
        except telegram.TelegramError as e:
            raise PanelError(str(e))
        except (OSError, ValueError):
            return ""

    def telegram_chats(self, actor) -> dict[str, Any]:
        """Conversas que o bot já conhece, para escolher sem procurar o número."""
        self.require(actor, "admin")
        tg = self.p.notifier.telegram()
        if not tg["token"]:
            raise PanelError("salve o token do bot primeiro", 409)
        try:
            bot = tg["bot"] or telegram.bot_name(self.p.notifier.opener, tg["token"])
            found = telegram.conversations(self.p.notifier.opener, tg["token"])
        except telegram.TelegramError as e:
            raise PanelError(str(e), 502)
        except (OSError, ValueError) as e:
            raise PanelError("não consegui falar com o Telegram: " + explain(e, "telegram"), 502)
        self.db.set_setting("tg_bot", bot)
        have = {t["id"] for t in tg["to"]}
        return {"bot": bot, "chats": [c for c in found if c["id"] not in have]}

    def _notify_email(self, d) -> None:
        out = {k: str(d[k]).strip() for k in ("smtp_host", "smtp_user", "smtp_from", "smtp_to") if d.get(k) is not None}
        for m in [x.strip() for x in out.get("smtp_to", "").split(",") if x.strip()]:
            if not re.match(r"^[^@\s]+@[^@\s]+\.[^@\s]+$", m):
                raise PanelError(f"e-mail inválido: {m}")
        if d.get("smtp_port") not in (None, ""):
            try:
                out["smtp_port"] = str(int(d["smtp_port"]))
            except (TypeError, ValueError):
                raise PanelError("porta SMTP inválida")
        if d.get("smtp_password"):
            out["smtp_password"] = str(d["smtp_password"])
        if d.get("smtp_clear"):
            out = {k: "" for k in ("smtp_host", "smtp_port", "smtp_user", "smtp_from", "smtp_to", "smtp_password")}
        self._save_channel("email", out)

    def notify_configure(self, actor, d) -> None:
        """Só mexe no que veio no pedido: cada canal da tela salva a sua parte."""
        self.require(actor, "admin")
        self._notify_webhooks(d)
        if isinstance(d.get("whatsapp"), dict):
            self._notify_whatsapp(d["whatsapp"])
        if isinstance(d.get("telegram"), dict):
            self._notify_telegram(d["telegram"])
        pu = d.get("public_url")
        if pu is not None:
            pu = str(pu).strip().rstrip("/")
            if pu and not re.match(r"^https?://[^\s/]+(:\d+)?$", pu):
                raise PanelError("URL pública do painel: ex. https://painel.exemplo.com.br")
            self.db.set_setting("public_url", pu)
        self._notify_email(d)
        if d.get("events") is not None:
            ev = [e for e in d["events"] if e in EVENTS]
            self.db.set_setting("notify_events", ",".join(ev) if ev else "-")
        self.db.audit(actor["username"], "notificacoes.configuradas")

    def notify_test(self, actor, channel="") -> dict[str, Any]:
        """Envia uma mensagem de teste e espera a resposta: a tela mostra se chegou ou o motivo de não ter chegado."""
        self.require(actor, "admin")
        if channel and channel not in CHANNELS:
            raise PanelError("canal desconhecido")
        results = self.p.notifier.test("Teste da Opsteira", f"Mensagem de teste enviada por {actor['username']}.", channel)
        if not results:
            raise PanelError("nenhum canal pronto para testar: preencha e salve um canal primeiro", 409)
        for ch in {r["channel"] for r in results}:
            mine = [r for r in results if r["channel"] == ch]
            bad = "; ".join((f"{r['target']}: " if len(mine) > 1 else "") + r["detail"] for r in mine if not r["ok"])
            self.p.access.credential_record(actor["username"], f"notify:{ch}", not bad, "other" if bad else "ok", bad or "mensagem de teste entregue")
        return {"ok": all(r["ok"] for r in results), "results": results}
