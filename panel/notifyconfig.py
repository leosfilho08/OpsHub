"""Configuração dos canais de notificação."""
import re

from .errors import PanelError
from .notify import EVENTS


class NotifyConfigMixin:
    def notify_settings(self, actor):
        self.require(actor, "admin")
        c = self.notifier.config()
        hook = c["webhook"]
        wa = self.notifier.whatsapp()
        urls = hook.split()
        return {"webhook": ("\n".join((u[:28] + "••••") for u in urls)), "has_webhook": bool(hook), "channels": [self.notifier.kind_of(u) for u in urls],
                "whatsapp": {"phone_id": wa["phone_id"], "has_token": bool(wa["token"]), "to": ",".join(wa["to"]), "ready": wa["ready"]}, "public_url": self.db.setting("public_url"), "smtp_host": c["smtp_host"], "smtp_port": c["smtp_port"],
                "smtp_user": c["smtp_user"], "has_smtp_password": bool(c["smtp_password"]), "smtp_from": c["smtp_from"], "smtp_to": ",".join(c["smtp_to"]),
                "events": c["events"], "all_events": list(EVENTS)}

    def notify_configure(self, actor, d):
        self.require(actor, "admin")
        hook = d.get("webhook")
        if hook is not None and "••••" not in hook:
            urls = hook.split()
            for u in urls:
                if not re.match(r"^https?://[^\s]+$", u):
                    raise PanelError("cada webhook deve começar com http:// ou https:// (um por linha)")
            self.db.set_setting("notify_webhook", " ".join(urls))
        w = d.get("whatsapp")
        if isinstance(w, dict):
            if w.get("phone_id") is not None:
                if w["phone_id"] and not str(w["phone_id"]).isdigit():
                    raise PanelError("ID do número do WhatsApp deve ter só dígitos")
                self.db.set_setting("wa_phone_id", str(w["phone_id"]))
            if w.get("to") is not None:
                nums = [x.strip() for x in str(w["to"]).replace(";", ",").split(",") if x.strip()]
                if any(not n.isdigit() or not 8 <= len(n) <= 15 for n in nums):
                    raise PanelError("números do WhatsApp: só dígitos com DDI e DDD, ex.: 5581999990000")
                self.db.set_setting("wa_to", ",".join(nums))
            if w.get("token") and w["token"] != "••••":
                self.db.set_setting("wa_token", str(w["token"]).strip())
        pu = d.get("public_url")
        if pu is not None:
            pu = str(pu).strip().rstrip("/")
            if pu and not re.match(r"^https?://[^\s/]+(:\d+)?$", pu):
                raise PanelError("URL pública do painel: ex. https://painel.exemplo.com.br")
            self.db.set_setting("public_url", pu)
        for k in ("smtp_host", "smtp_user", "smtp_from", "smtp_to"):
            if d.get(k) is not None:
                if k == "smtp_to":
                    for m in [x.strip() for x in str(d[k]).split(",") if x.strip()]:
                        if not re.match(r"^[^@\s]+@[^@\s]+\.[^@\s]+$", m):
                            raise PanelError(f"e-mail inválido: {m}")
                self.db.set_setting(k, str(d[k]).strip())
        if d.get("smtp_port") not in (None, ""):
            try:
                self.db.set_setting("smtp_port", str(int(d["smtp_port"])))
            except (TypeError, ValueError):
                raise PanelError("porta SMTP inválida")
        if d.get("smtp_password"):
            self.db.set_setting("smtp_password", str(d["smtp_password"]))
        if d.get("events") is not None:
            ev = [e for e in d["events"] if e in EVENTS]
            self.db.set_setting("notify_events", ",".join(ev) if ev else "-")
        self.db.audit(actor["username"], "notificacoes.configuradas")

    def notify_test(self, actor):
        self.require(actor, "admin")
        self.notifier.send("test", "Teste do OpsHub", f"Mensagem de teste enviada por {actor['username']}.")
