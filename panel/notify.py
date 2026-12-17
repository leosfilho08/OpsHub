"""Notificações: webhook genérico (compatível com Slack/Teams/Discord via campo "text") e e-mail SMTP."""
import json
import smtplib
import threading
import urllib.request
from email.message import EmailMessage

from . import inbox

EVENTS = ("deploy.success", "deploy.failed", "deploy.attention", "rollback", "approval", "health.down", "health.up", "alert.firing", "alert.resolved", "backup.failed", "backup.restored", "job.failed", "preview", "canary", "infra.apply", "infra.failed", "ansible.failed", "check.attention")
ICON = {"deploy.success": "✅", "deploy.failed": "❌", "rollback": "↩️", "approval": "⏸️", "health.down": "🔴", "health.up": "🟢", "alert.firing": "🚨", "alert.resolved": "✅", "backup.failed": "💾", "backup.restored": "♻️", "test": "🔔", "job.failed": "⏱️", "preview": "🔍", "canary": "🐤", "infra.apply": "🏗️", "infra.failed": "🧱", "deploy.attention": "⚠️", "ansible.failed": "🛠️", "check.attention": "🔎"}


class Notifier:
    def __init__(self, db, sync=False):
        self.db, self.sync = db, sync

    def config(self):
        g = self.db.setting
        return {"webhook": g("notify_webhook"), "smtp_host": g("smtp_host"), "smtp_port": int(g("smtp_port") or 587), "smtp_user": g("smtp_user"),
                "smtp_password": g("smtp_password"), "smtp_from": g("smtp_from"), "smtp_to": [x.strip() for x in g("smtp_to").split(",") if x.strip()],
                "events": [x for x in (g("notify_events") or ",".join(EVENTS)).split(",") if x]}

    def send(self, event, title, text="", actions=None, link="", severity="", app_id=None):
        inbox.record(self.db, event, title, text, link, severity, app_id)       # a caixa de entrada do painel sempre recebe, tenha canal externo ou não
        c = self.config()
        c["actions"] = actions or []
        if event != "test" and event not in c["events"]:
            return
        wa = self.whatsapp()
        if not (c["webhook"] or (c["smtp_host"] and c["smtp_to"]) or wa["ready"]):
            return
        job = lambda: self._deliver(c, event, title, text)  # noqa: E731
        if self.sync:
            job()
        else:
            threading.Thread(target=job, daemon=True).start()

    opener = staticmethod(lambda req: urllib.request.urlopen(req, timeout=10).read())

    @staticmethod
    def kind_of(url):
        u = url.lower()
        if "hooks.slack.com" in u:
            return "slack"
        if "webhook.office.com" in u or "office365.com/webhook" in u or ".logic.azure.com" in u or "powerautomate" in u:
            return "teams"
        if "discord.com/api/webhooks" in u or "discordapp.com/api/webhooks" in u:
            return "discord"
        return "generic"

    def whatsapp(self):
        g = self.db.setting
        to = [x.strip() for x in g("wa_to").replace(";", ",").split(",") if x.strip().isdigit()]
        return {"phone_id": g("wa_phone_id"), "token": g("wa_token"), "to": to, "ready": bool(g("wa_phone_id") and g("wa_token") and to)}

    def payload(self, url, event, title, text, actions):
        """Monta o corpo certo para cada serviço; botões de ação viram links que abrem uma confirmação no painel."""
        msg = f"{ICON.get(event, '')} {title}".strip()
        kind = self.kind_of(url)
        if kind == "slack":
            blocks = [{"type": "section", "text": {"type": "mrkdwn", "text": f"*{msg}*" + (f"\n{text}" if text else "")}}]
            if actions:
                blocks.append({"type": "actions", "elements": [{"type": "button", "text": {"type": "plain_text", "text": a["label"]}, "url": a["url"],
                                                                **({"style": a["style"]} if a.get("style") in ("primary", "danger") else {})} for a in actions[:5]]})
            return {"text": msg, "blocks": blocks}
        if kind == "teams":
            card = {"type": "AdaptiveCard", "$schema": "http://adaptivecards.io/schemas/adaptive-card.json", "version": "1.4",
                    "body": [{"type": "TextBlock", "text": msg, "weight": "Bolder", "size": "Medium", "wrap": True}] + ([{"type": "TextBlock", "text": text, "wrap": True}] if text else []),
                    "actions": [{"type": "Action.OpenUrl", "title": a["label"], "url": a["url"]} for a in actions[:5]]}
            return {"type": "message", "attachments": [{"contentType": "application/vnd.microsoft.card.adaptive", "content": card}]}
        if kind == "discord":
            return {"content": f"{msg}\n{text}".strip()[:1900] + "".join(f"\n[{a['label']}]({a['url']})" for a in actions)}
        return {"text": f"{msg}\n{text}".strip() + "".join(f"\n{a['label']}: {a['url']}" for a in actions), "event": event, "title": title, "detail": text, "actions": actions}

    def _deliver(self, c, event, title, text):
        msg = f"{ICON.get(event, '')} {title}".strip()
        for url in c["webhook"].split():
            try:
                body = json.dumps(self.payload(url, event, title, text, c.get("actions", []))).encode()
                req = urllib.request.Request(url, data=body, headers={"Content-Type": "application/json"}, method="POST")
                self.opener(req)
            except Exception as e:  # noqa: BLE001
                self.db.audit("sistema", "notificacao.falhou", "webhook", str(e)[:200])
        wa = self.whatsapp()
        if wa["ready"]:
            lines = [msg] + ([text] if text else []) + [f"{a['label']}: {a['url']}" for a in c.get("actions", [])]
            for to in wa["to"]:
                try:
                    body = json.dumps({"messaging_product": "whatsapp", "to": to, "type": "text", "text": {"preview_url": False, "body": "\n".join(lines)[:3800]}}).encode()
                    req = urllib.request.Request(f"https://graph.facebook.com/v20.0/{wa['phone_id']}/messages", data=body, method="POST",
                                                 headers={"Content-Type": "application/json", "Authorization": f"Bearer {wa['token']}"})
                    self.opener(req)
                except Exception as e:  # noqa: BLE001
                    self.db.audit("sistema", "notificacao.falhou", "whatsapp", str(e)[:200])
        if c["smtp_host"] and c["smtp_to"]:
            ok, err = self.mail(c["smtp_to"], title, f"{title}\n\n{text}\n", c)
            if not ok:
                self.db.audit("sistema", "notificacao.falhou", "email", err[:200])

    def mail_ready(self):
        c = self.config()
        return bool(c["smtp_host"] and (c["smtp_from"] or c["smtp_user"]))

    def mail(self, to, subject, text, c=None):
        """Envia um e-mail pelo SMTP configurado. Devolve (ok, erro)."""
        c = c or self.config()
        if not c["smtp_host"]:
            return False, "SMTP não configurado"
        try:
            m = EmailMessage()
            m["Subject"], m["From"], m["To"] = f"[{self.db.setting('brand_name') or 'Terabits'}] {subject}", c["smtp_from"] or c["smtp_user"] or "terabits@localhost", ", ".join(to if isinstance(to, (list, tuple)) else [to])
            m.set_content(text)
            with smtplib.SMTP(c["smtp_host"], c["smtp_port"], timeout=15) as s:
                if c["smtp_port"] != 25:
                    try:
                        s.starttls()
                    except smtplib.SMTPException:
                        pass
                if c["smtp_user"]:
                    s.login(c["smtp_user"], c["smtp_password"])
                s.send_message(m)
            return True, ""
        except Exception as e:  # noqa: BLE001
            return False, str(e)
