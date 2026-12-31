"""Esqueci minha senha e e-mail verificado da conta."""
import secrets
import time
from typing import Any

from . import security
from .area import Area
from .authbase import EMAIL_RE, GENERIC_FORGOT, RESET_TTL


class RecoveryMixin(Area):
    # ------------------------------------------------------------------ esqueci minha senha
    def forgot_password(self, identifier, ip="", captcha=None) -> dict[str, Any]:
        if self.db.setting("reset_enabled") == "0":
            raise self.Error("a recuperação de senha por e-mail está desativada; peça a um administrador", 403)
        if self._count(self._forgot_lim, ip) >= 5:
            raise self.Error("muitos pedidos; aguarde 15 minutos", 429)
        if self.captcha_config()["mode"] != "off" and not self.captcha_check(captcha, ip):
            raise self.Error("confirme o captcha para continuar", 400, {"captcha_required": True})
        self._forgot_lim.fail(ip)       # cada pedido conta, mesmo para contas inexistentes
        ident = str(identifier or "").strip().lower()[:200]
        if not ident:
            raise self.Error("informe seu usuário ou e-mail")
        u = self.db.one("SELECT * FROM users WHERE disabled=0 AND email<>'' AND email_verified=1 AND (lower(username)=? OR email=?)", (ident, ident))
        if not u:
            self.db.audit("sistema", "senha.recuperacao_sem_conta", "", "sem conta com e-mail verificado", ip)
        elif not (self.p.notifier.mail_ready() and self._base_url()):
            self.db.audit(u["username"], "senha.recuperacao_sem_envio", "", "SMTP ou URL pública não configurados", ip)
        elif self.db.one("SELECT COUNT(*) AS n FROM auth_tickets WHERE kind='reset' AND user_id=? AND created_at>?", (u["id"], time.time() - 3600))["n"] >= 3:
            self.db.audit(u["username"], "senha.recuperacao_limitada", "", "3 pedidos na última hora", ip)
        else:
            tok = self._ticket_new("reset", u["id"], {}, RESET_TTL, ip)
            link = f"{self._base_url()}/#/reset?token={tok}"
            brand = self.brand()["name"]
            self.send_mail(u["email"], "Redefinição de senha",
                           f"Olá, {u['username']}.\n\nRecebemos um pedido para criar uma nova senha no {brand}. Para continuar, abra o link abaixo "
                           f"(vale por 30 minutos e só funciona uma vez):\n\n{link}\n\nSe não foi você, ignore este e-mail: sua senha continua a mesma. "
                           f"O pedido veio do IP {ip or 'desconhecido'}.\n")
            self.db.audit(u["username"], "senha.recuperacao_solicitada", "", "link enviado por e-mail", ip)
        return {"ok": True, "message": GENERIC_FORGOT}

    def reset_check(self, token) -> dict[str, Any]:
        t = self._ticket_get(token, "reset")
        u = self.db.one("SELECT totp_enabled FROM users WHERE id=? AND disabled=0", (t["user_id"],)) if t else None
        return {"valid": bool(t and u), "needs_code": bool(u and u["totp_enabled"])}

    def reset_password(self, token, password, code="", ip="") -> dict[str, Any]:
        if self._count(self._reset_lim, ip) >= 10:
            raise self.Error("muitas tentativas; aguarde 15 minutos", 429)
        t = self._ticket_get(token, "reset")
        u = self.db.one("SELECT * FROM users WHERE id=? AND disabled=0", (t["user_id"],)) if t else None
        if not t or not u:
            self._reset_lim.fail(ip)
            raise self.Error("este link é inválido ou expirou; peça um novo em 'Esqueci minha senha'", 400, {"invalid_link": True})
        if u["totp_enabled"]:
            if not code:
                raise self.Error("informe o código de verificação em duas etapas", 401, {"need_2fa": True})
            if not self._check_2fa(u, code):
                self._reset_lim.fail(ip)
                self._ticket_bump(t)
                self.db.audit(u["username"], "senha.redefinicao_2fa_falhou", "", "", ip)
                raise self.Error("código de verificação inválido", 401, {"need_2fa": True})
        err = security.check_password_policy(str(password or ""), self.pw_policy(), u["username"])
        if err:
            raise self.Error(err)
        if not self._ticket_use(t):
            raise self.Error("este link já foi usado; peça um novo", 400, {"invalid_link": True})
        self.db.x("UPDATE users SET pass_hash=?, pw_changed_at=? WHERE id=?", (security.hash_password(password), time.time(), u["id"]))
        self.db.x("DELETE FROM tokens WHERE user_id=?", (u["id"],))                        # encerra todas as sessões e tokens de API
        self.db.x("UPDATE auth_tickets SET used=1 WHERE user_id=? AND kind IN ('reset','mfa')", (u["id"],))
        self.p.limiter.ok((u["username"].lower(), ip))
        self._cap_user.ok(u["username"].lower())
        self.db.audit(u["username"], "senha.redefinida", "", "por link de recuperação; sessões encerradas", ip)
        if u["email"] and u["email_verified"] and self.p.notifier.mail_ready():
            self.send_mail(u["email"], "Sua senha foi alterada", f"Olá, {u['username']}.\n\nA senha da sua conta foi alterada agora (IP {ip or 'desconhecido'}). "
                           f"Se não foi você, avise um administrador imediatamente.\n")
        return {"ok": True}

    def admin_reset_link(self, actor, username) -> dict[str, Any]:
        """Para quando o e-mail não está configurado: o administrador gera um link de uso único e entrega por outro canal."""
        self.require(actor, "admin")
        u = self.db.one("SELECT * FROM users WHERE username=? AND disabled=0", (username,))
        if not u:
            raise self.Error("usuário não encontrado ou desativado", 404)
        return self._new_reset_link(actor, u)

    def _new_reset_link(self, actor, u) -> dict[str, Any]:
        tok = self._ticket_new("reset", u["id"], {"by": actor["username"]}, RESET_TTL, "")
        self.db.audit(actor["username"], "senha.link_gerado", u["username"], "link de redefinição gerado pelo administrador")
        base = self._base_url()
        return {"link": f"{base}/#/reset?token={tok}" if base else f"#/reset?token={tok}", "token": tok, "expires_minutes": RESET_TTL // 60, "needs_base": not base}

    def reset_password_local(self, username) -> str:
        """Linha de comando (python -m panel reset-password USUARIO): para quem perdeu o acesso e não tem e-mail configurado."""
        u = self.db.one("SELECT * FROM users WHERE username=?", (username,))
        if not u:
            raise self.Error("usuário não encontrado", 404)
        pw = secrets.token_urlsafe(12) + "Aa1"
        self.db.x("UPDATE users SET pass_hash=?, pw_changed_at=?, disabled=0 WHERE id=?", (security.hash_password(pw), time.time(), u["id"]))
        self.db.x("DELETE FROM tokens WHERE user_id=?", (u["id"],))
        self.db.audit("sistema", "senha.redefinida_cli", username, "pela linha de comando do servidor")
        return pw

    # ------------------------------------------------------------------ e-mail da conta
    def my_profile(self, actor) -> dict[str, Any]:
        u = self.db.one("SELECT username, email, email_verified, google_sub FROM users WHERE id=?", (actor["id"],))
        return {"username": u["username"], "email": u["email"] or "", "email_verified": bool(u["email_verified"]), "google_linked": bool(u["google_sub"]),
                "google_enabled": self.google_enabled(), "mail_ready": self.p.notifier.mail_ready() and bool(self._base_url())}

    def set_my_email(self, actor, password, email) -> dict[str, Any]:
        u = self.db.one("SELECT * FROM users WHERE id=?", (actor["id"],))
        if not security.verify_password(password or "", u["pass_hash"]):
            raise self.Error("senha incorreta", 401)
        email = self._valid_email(email, u["id"])
        if email == u["email"] and u["email_verified"]:
            return {"email": email, "verified": True, "sent": False}
        self.db.x("UPDATE users SET email=?, email_verified=0 WHERE id=?", (email, u["id"]))
        sent = False
        if self.p.notifier.mail_ready() and self._base_url():
            tok = self._ticket_new("verify", u["id"], {"email": email}, 86400, "")
            self.send_mail(email, "Confirme seu e-mail", f"Olá, {u['username']}.\n\nConfirme que este e-mail é seu abrindo o link (vale por 24 horas):\n\n{self._base_url()}/#/verify-email?token={tok}\n\n"
                           f"Depois disso você poderá recuperar a senha por e-mail e entrar com o Google.\n")
            sent = True
        self.db.audit(u["username"], "email.alterado", "", "aguardando confirmação" if sent else "sem envio (SMTP/URL pública ausentes)")
        return {"email": email, "verified": False, "sent": sent}

    def verify_email(self, token) -> dict[str, Any]:
        t = self._ticket_get(token, "verify")
        u = self.db.one("SELECT * FROM users WHERE id=?", (t["user_id"],)) if t else None
        if not t or not u or u["email"] != t["data"].get("email") or not self._ticket_use(t):
            raise self.Error("este link de confirmação é inválido ou expirou", 400)
        self.db.x("UPDATE users SET email_verified=1 WHERE id=?", (u["id"],))
        self.db.audit(u["username"], "email.confirmado", "")
        return {"ok": True}

    def _valid_email(self, email, user_id=0):
        email = str(email or "").strip().lower()
        if not EMAIL_RE.match(email):
            raise self.Error("e-mail inválido", 400, {"field": "email"})
        other = self.db.one("SELECT id FROM users WHERE email=? AND id<>?", (email, user_id))
        if other:
            raise self.Error("este e-mail já está em uso por outro usuário", 409, {"field": "email"})
        return email
