"""Notificações: Slack, Teams, Discord ou webhook próprio, WhatsApp (Cloud API da Meta), Telegram (bot próprio) e e-mail por SMTP."""
import json
import smtplib
import socket
import ssl
import threading
import time
import urllib.error
import urllib.request
from collections.abc import Iterator
from typing import Any
from email.message import EmailMessage

from . import inbox, telegram

# Eventos agrupados do jeito que a tela mostra: (id, título, [(código, nome)])
GROUPS = [
    ("deploy", "Publicações", [("deploy.failed", "Uma publicação falhou"), ("deploy.attention", "Passou, mas com avisos"), ("deploy.slow", "Uma etapa está demorando demais"), ("deploy.success", "Deu tudo certo"), ("approval", "Está esperando aprovação"),
                               ("rollback", "Voltou para a versão anterior"), ("preview", "Prévia de pull request"), ("canary", "Liberação aos poucos (canário)")]),
    ("health", "Aplicações e servidor", [("health.down", "Uma aplicação saiu do ar"), ("health.up", "Uma aplicação voltou"), ("alert.firing", "Uso no limite, HTTPS vencendo e outros alertas"), ("alert.resolved", "O alerta foi resolvido")]),
    ("data", "Backups e tarefas", [("backup.failed", "Um backup falhou"), ("backup.restored", "Um backup foi restaurado"), ("job.failed", "Uma tarefa agendada falhou"), ("test.failed", "Um teste agendado falhou")]),
    ("infra", "Infraestrutura", [("infra.failed", "Uma mudança de infraestrutura falhou"), ("infra.apply", "Infraestrutura atualizada"), ("ansible.failed", "O Ansible falhou"), ("check.attention", "Uma verificação precisa de atenção")]),
]
EVENTS = tuple(code for _, _, items in GROUPS for code, _ in items)
KINDS = {"slack": "Slack", "teams": "Microsoft Teams", "discord": "Discord", "generic": "Webhook"}
CHANNELS = ("webhook", "whatsapp", "telegram", "email")
ICON = {"deploy.success": "✅", "deploy.failed": "❌", "rollback": "↩️", "approval": "⏸️", "health.down": "🔴", "health.up": "🟢", "alert.firing": "🚨", "alert.resolved": "✅", "backup.failed": "💾", "backup.restored": "♻️", "test": "🔔", "job.failed": "⏱️", "test.failed": "🧪", "preview": "🔍", "canary": "🐤", "infra.apply": "🏗️", "infra.failed": "🧱", "deploy.attention": "⚠️", "deploy.slow": "⏳", "ansible.failed": "🛠️", "check.attention": "🔎"}


class Notifier:
    def __init__(self, db, sync=False) -> None:
        self.db, self.sync = db, sync

    def config(self) -> dict[str, Any]:
        g = self.db.setting
        return {"webhook": g("notify_webhook"), "smtp_host": g("smtp_host"), "smtp_port": int(g("smtp_port") or 587), "smtp_user": g("smtp_user"),
                "smtp_password": g("smtp_password"), "smtp_from": g("smtp_from"), "smtp_to": [x.strip() for x in g("smtp_to").split(",") if x.strip()],
                "events": [x for x in (g("notify_events") or ",".join(EVENTS)).split(",") if x]}

    def send(self, event, title, text="", actions=None, link="", severity="", app_id=None, about="", problem="", problems=None) -> None:
        """about: do que o aviso trata. Quando isso se resolve, quem avisou chama settled(about).
        problems: {código: (título, detalhes)}; na caixa de entrada cada um vira a sua própria linha (veja problems.py)."""
        for code, (head, body) in (problems or {}).items():
            inbox.record_problem(self.db, event, code, head, body, link, app_id)
        if not problems:
            inbox.record(self.db, event, title, text, link, severity, app_id, about=about, problem=problem)       # a caixa de entrada do painel sempre recebe, tenha canal externo ou não
        c = self.config()
        c["actions"] = actions or []
        if event != "test" and event not in c["events"]:
            return
        if not (c["webhook"] or (c["smtp_host"] and c["smtp_to"]) or self.whatsapp()["ready"] or self.telegram()["ready"]):
            return
        job = lambda: self._deliver(c, event, title, text)  # noqa: E731
        if self.sync:
            job()
        else:
            threading.Thread(target=job, daemon=True).start()

    def settled(self, about) -> None:
        inbox.settle(self.db, about)

    opener = staticmethod(lambda req: urllib.request.urlopen(req, timeout=10).read())

    @staticmethod
    def kind_of(url) -> str:
        u = url.lower()
        if "hooks.slack.com" in u:
            return "slack"
        if "webhook.office.com" in u or "office365.com/webhook" in u or ".logic.azure.com" in u or "powerautomate" in u:
            return "teams"
        if "discord.com/api/webhooks" in u or "discordapp.com/api/webhooks" in u:
            return "discord"
        return "generic"

    def whatsapp(self) -> dict[str, Any]:
        g = self.db.setting
        to = [x.strip() for x in g("wa_to").replace(";", ",").split(",") if x.strip().isdigit()]
        return {"phone_id": g("wa_phone_id"), "token": g("wa_token"), "to": to, "ready": bool(g("wa_phone_id") and g("wa_token") and to)}

    def telegram(self) -> dict[str, Any]:
        g = self.db.setting
        to = json.loads(g("tg_to") or "[]")
        return {"token": g("tg_token"), "bot": g("tg_bot"), "to": to, "ready": bool(g("tg_token") and to)}

    def _telegram_moved(self, old, new) -> None:
        to = [{**t, "id": new} if t["id"] == old else t for t in self.telegram()["to"]]
        self.db.set_setting("tg_to", json.dumps(to, ensure_ascii=False))

    def payload(self, url, event, title, text, actions) -> dict[str, Any]:
        """Monta o corpo certo para cada serviço; botões de ação viram links que abrem uma confirmação no painel."""
        msg = f"{ICON.get(event, '')} {title}".strip()
        kind = self.kind_of(url)
        if kind == "slack":
            blocks: list[dict[str, Any]] = [{"type": "section", "text": {"type": "mrkdwn", "text": f"*{msg}*" + (f"\n{text}" if text else "")}}]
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

    def _post(self, url, body, headers=None) -> None:
        # o Discord bloqueia o User-Agent padrão do Python
        self.opener(urllib.request.Request(url, data=json.dumps(body).encode(), method="POST", headers={"Content-Type": "application/json", "User-Agent": "Opsteira-Notificacoes/1.0", **(headers or {})}))

    def _targets(self, c, event, title, text) -> Iterator[Any]:
        """Cada destino configurado: (canal, nome do destino, função que envia)."""
        actions = c.get("actions", [])
        msg = f"{ICON.get(event, '')} {title}".strip()
        for n, url in enumerate(c["webhook"].split(), 1):
            yield "webhook", f"{KINDS[self.kind_of(url)]} (nº {n})", lambda url=url: self._post(url, self.payload(url, event, title, text, actions))
        wa = self.whatsapp()
        if wa["ready"]:
            lines = [msg] + ([text] if text else []) + [f"{a['label']}: {a['url']}" for a in actions]
            for to in wa["to"]:
                body = {"messaging_product": "whatsapp", "to": to, "type": "text", "text": {"preview_url": False, "body": "\n".join(lines)[:3800]}}
                yield "whatsapp", to, lambda body=body: self._post(f"https://graph.facebook.com/v20.0/{wa['phone_id']}/messages", body, {"Authorization": f"Bearer {wa['token']}"})
        tg = self.telegram()
        if tg["ready"]:
            body = telegram.message(msg, text, actions)
            for to in tg["to"]:
                yield "telegram", to["name"] or to["id"], lambda to=to["id"]: telegram.send(self.opener, tg["token"], to, body, self._telegram_moved)
        if c["smtp_host"] and c["smtp_to"]:
            yield "email", ", ".join(c["smtp_to"]), lambda: self._mail_or_raise(c["smtp_to"], title, f"{title}\n\n{text}\n", c)

    def _deliver(self, c, event, title, text, only="") -> list[Any]:
        """Envia para os destinos (todos ou só os de um canal), guarda o último resultado de cada canal e devolve a lista de resultados."""
        out = []
        for channel, target, send in self._targets(c, event, title, text):
            if only and channel != only:
                continue
            try:
                send()
                err = ""
            except Exception as e:  # noqa: BLE001
                err = explain(e, channel)
                for secret in (*c["webhook"].split(), self.whatsapp()["token"], self.telegram()["token"], c["smtp_password"]):
                    err = err.replace(secret, "••••") if secret else err
                self.db.audit("sistema", "notificacao.falhou", channel, err[:200])
            out.append({"channel": channel, "target": target, "ok": not err, "detail": err or "entregue"})
        for channel in {r["channel"] for r in out}:
            mine = [r for r in out if r["channel"] == channel]
            bad = next((r for r in mine if not r["ok"]), None)
            self.db.set_setting(f"notify_last_{channel}", json.dumps({"ok": bad is None, "detail": bad["detail"] if bad else "", "at": time.time()}))
        return out

    def test(self, title, text, channel="") -> list[Any]:
        """Teste de verdade: espera a resposta de cada destino."""
        return self._deliver(self.config(), "test", title, text, channel)

    def last(self, channel):
        return json.loads(self.db.setting(f"notify_last_{channel}") or "null")

    def mail_ready(self) -> bool:
        c = self.config()
        return bool(c["smtp_host"] and (c["smtp_from"] or c["smtp_user"]))

    def mail(self, to, subject, text, c=None):
        """Envia um e-mail pelo SMTP configurado. Devolve (ok, erro)."""
        try:
            self._mail_or_raise(to, subject, text, c or self.config())
            return True, ""
        except Exception as e:  # noqa: BLE001
            return False, explain(e, "email")

    def _mail_or_raise(self, to, subject, text, c) -> None:
        if not c["smtp_host"]:
            raise ValueError("SMTP não configurado")
        m = EmailMessage()
        m["Subject"], m["From"], m["To"] = f"[{self.db.setting('brand_name') or 'Opsteira'}] {subject}", c["smtp_from"] or c["smtp_user"] or "opsteira@localhost", ", ".join(to if isinstance(to, (list, tuple)) else [to])
        m.set_content(text)
        secure = c["smtp_port"] == 465          # 465 já começa cifrada; as outras portas pedem STARTTLS
        with (smtplib.SMTP_SSL(c["smtp_host"], 465, timeout=15, context=ssl.create_default_context()) if secure else smtplib.SMTP(c["smtp_host"], c["smtp_port"], timeout=15)) as s:
            if not secure and c["smtp_port"] != 25:
                try:
                    s.starttls()
                except smtplib.SMTPException:
                    pass
            if c["smtp_user"]:
                s.login(c["smtp_user"], c["smtp_password"])
            s.send_message(m)


def explain(e, channel):
    """Erro de entrega em português, com o que a própria plataforma respondeu."""
    if isinstance(e, urllib.error.HTTPError):
        try:
            raw = e.read(2000).decode("utf-8", "replace")
        except (OSError, ValueError):
            raw = ""
        try:
            err = json.loads(raw).get("error")
            said = err.get("message", "") if isinstance(err, dict) else str(err or json.loads(raw).get("message", ""))
        except (ValueError, AttributeError):
            said = raw.strip()
        why = {400: "recusou a mensagem", 401: "recusou o acesso (token errado ou vencido)", 403: "não deu permissão", 404: "não encontrou este endereço (ele foi apagado ou copiado pela metade)", 429: "pediu para esperar (muitas mensagens)"}.get(e.code, "respondeu com erro")
        return f"o serviço {why}, código {e.code}" + (f": {said[:160]}" if said else "")
    if isinstance(e, smtplib.SMTPAuthenticationError):
        return "o servidor de e-mail recusou o usuário ou a senha (Gmail e Outlook pedem uma “senha de app”, não a senha normal)"
    if isinstance(e, (smtplib.SMTPServerDisconnected, ssl.SSLError)) and channel == "email":
        return "o servidor de e-mail fechou a conexão: confira a porta (587 ou 465)"
    if isinstance(e, smtplib.SMTPRecipientsRefused):
        return "o servidor de e-mail recusou os destinatários"
    cause = getattr(e, "reason", e)
    if isinstance(cause, socket.gaierror):
        return "endereço do servidor não encontrado: confira se foi digitado certo e se há internet"
    if isinstance(cause, TimeoutError):
        return "o servidor não respondeu a tempo: confira o endereço, a porta e o firewall"
    if isinstance(cause, ConnectionRefusedError):
        return "a conexão foi recusada: confira o endereço e a porta"
    return str(e) or type(e).__name__
