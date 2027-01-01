"""Código por e-mail no login (OTP) e convites de acesso (lista de e-mails autorizados a entrar com o Google).

Princípios:
- o código tem 6 dígitos, vale 5 minutos, é guardado só como hash (com sal) e some depois de usado;
- no máximo 5 tentativas por código, 3 reenvios (com 45 s de intervalo) e limite por IP;
- se o envio falhar, o login NÃO é liberado (falha fechada): ninguém entra sem receber o código;
- quem já tem verificação em duas etapas por aplicativo (TOTP) não recebe o código por e-mail: o TOTP já é o 2º fator;
- só contas com e-mail verificado participam (o código vai para um e-mail que a pessoa já provou ser dela);
- convite = autorização explícita de um administrador para um e-mail; o perfil é só viewer ou dev, nunca administrador."""
import hashlib
import hmac
import json
import re
import secrets
import time
from typing import Any

from .area import Area
from .authbase import EMAIL_RE
from .words import count

OTP_TTL = 300
OTP_LIFE = 900          # um ticket (com reenvios) nunca passa de 15 minutos
OTP_TRIES = 5
OTP_WAIT = 45
OTP_RESENDS = 3
MODES = ("off", "google", "all")
MAX_INVITES = 200


def _digest(salt, code) -> str:
    return hashlib.sha256(f"{salt}:{code}".encode()).hexdigest()


def hint(email) -> str:
    """l***@dominio.com — mostra só o suficiente para a pessoa reconhecer o e-mail."""
    name, _, dom = (email or "").partition("@")
    return (name[:1] + "***@" + dom) if name and dom else ""


class OtpMixin(Area):
    # ------------------------------------------------------------------ política
    def otp_mode(self) -> str:
        m = self.db.setting("email_otp_mode") or "off"
        return m if m in MODES else "off"

    def _otp_needed(self, u, google) -> bool:
        mode = self.otp_mode()
        if mode == "off" or u["totp_enabled"]:
            return False
        if mode == "google" and not google:
            return False
        return bool(u.get("email") and u.get("email_verified"))

    @staticmethod
    def otp_hint(u) -> str:
        return hint(u.get("email"))

    def _otp_mail(self, u, code):
        brand = self.db.setting("brand_name") or "Opsteira"
        ok, err = self.p.notifier.mail(u["email"], "Seu código de acesso",
                                     f"Seu código de acesso ao {brand}: {code}\n\nEle vale por 5 minutos e só pode ser usado uma vez.\n"
                                     "Se não foi você quem tentou entrar, ignore este e-mail e troque a sua senha.")
        if not ok:
            self.db.audit("sistema", "login.otp_envio_falhou", u["username"], str(err)[:200])
        return ok

    # ------------------------------------------------------------------ etapa de login
    def otp_challenge(self, u, ip="", google=False) -> dict[str, Any]:
        """Cria o desafio, envia o código e devolve o que a tela precisa. Falha fechada se o e-mail não sair."""
        code, salt = "%06d" % secrets.randbelow(10 ** 6), secrets.token_hex(8)
        ticket = self._ticket_new("otp", u["id"], {"salt": salt, "h": _digest(salt, code), "n": 0, "resends": 0, "sent": time.time(), "google": bool(google)}, OTP_TTL, ip)
        if not self._otp_mail(u, code):
            t = self._ticket_get(ticket, "otp")
            if t:
                self._ticket_use(t)
            raise self.Error("não foi possível enviar o código por e-mail; tente de novo ou avise um administrador", 503)
        self.db.audit(u["username"], "login.otp_enviado", "", "google" if google else "senha", ip)
        return {"need_email_otp": True, "otp_ticket": ticket, "hint": hint(u["email"]), "expires_in": OTP_TTL, "resend_in": OTP_WAIT}

    def login_otp(self, ticket, code, ip="", ua="") -> tuple[Any, dict[str, Any]]:
        if self._count(self._mfa_lim, ip) >= 8:
            raise self.Error("muitas tentativas; aguarde 15 minutos", 429)
        t = self._ticket_get(ticket, "otp")
        u = self.db.one("SELECT * FROM users WHERE id=? AND disabled=0", (t["user_id"],)) if t else None
        if not t or not u:
            self._mfa_lim.fail(ip)
            raise self.Error("o código expirou; entre de novo", 401, {"restart": True})
        code = re.sub(r"\s", "", str(code or ""))
        if not (re.fullmatch(r"\d{6}", code) and hmac.compare_digest(_digest(t["data"]["salt"], code), t["data"]["h"])):
            self._mfa_lim.fail(ip)
            self._ticket_bump(t, OTP_TRIES)
            left = OTP_TRIES - int(t["data"].get("n", 0))
            self.db.audit(u["username"], "login.otp_falhou", "", f"restam {max(left, 0)}", ip)
            if left <= 0:
                raise self.Error("muitas tentativas erradas; entre de novo para receber outro código", 401, {"restart": True})
            raise self.Error(f"código incorreto ({count(left, 'tentativa restante', 'tentativas restantes')})", 401, {"need_email_otp": True, "left": left})
        if not self._ticket_use(t):
            raise self.Error("o código expirou; entre de novo", 401, {"restart": True})
        self.p.limiter.ok((u["username"].lower(), ip))
        self._cap_user.ok(u["username"].lower())
        return self._open_session(u, ip, ua, "google+email" if t["data"].get("google") else "senha+email")

    def login_otp_resend(self, ticket, ip="") -> dict[str, Any]:
        if self._count(self._forgot_lim, ip) >= 5:
            raise self.Error("muitos pedidos de código; aguarde 15 minutos", 429)
        t = self._ticket_get(ticket, "otp")
        u = self.db.one("SELECT * FROM users WHERE id=? AND disabled=0", (t["user_id"],)) if t else None
        now = time.time()
        if not t or not u or now - t["created_at"] > OTP_LIFE:
            raise self.Error("a etapa de login expirou; entre de novo", 401, {"restart": True})
        d = t["data"]
        if now - d["sent"] < OTP_WAIT:
            raise self.Error(f"aguarde {int(OTP_WAIT - (now - d['sent'])) + 1} s para pedir outro código", 429)
        if d["resends"] >= OTP_RESENDS:
            raise self.Error("limite de reenvios atingido; entre de novo", 429, {"restart": True})
        self._forgot_lim.fail(ip)
        code, salt = "%06d" % secrets.randbelow(10 ** 6), secrets.token_hex(8)
        d.update(salt=salt, h=_digest(salt, code), n=0, resends=d["resends"] + 1, sent=now)
        self.db.x("UPDATE auth_tickets SET data=?, expires_at=? WHERE hash=?", (json.dumps(d), now + OTP_TTL, t["hash"]))
        if not self._otp_mail(u, code):
            raise self.Error("não foi possível enviar o código por e-mail; tente de novo", 503)
        self.db.audit(u["username"], "login.otp_reenviado", "", "", ip)
        return {"resend_in": OTP_WAIT, "left_resends": OTP_RESENDS - d["resends"], "expires_in": OTP_TTL}

    # ------------------------------------------------------------------ configuração (admin)
    def otp_settings_apply(self, actor, mode):
        if mode not in MODES:
            raise self.Error("modo inválido: use off, google ou all")
        if mode != "off":
            if not self.p.notifier.mail_ready():
                raise self.Error("configure o e-mail (Integrações, Canais de aviso) antes de exigir o código por e-mail")
            me = self.db.one("SELECT email, email_verified FROM users WHERE id=?", (actor["id"],))
            if me and me["email"] and me["email_verified"]:
                ok, err = self.p.notifier.mail(me["email"], "Teste do código por e-mail", "Se você recebeu esta mensagem, o envio de códigos de acesso está funcionando.")
                if not ok:
                    raise self.Error(f"o SMTP não conseguiu enviar o e-mail de teste ({str(err)[:120]}); corrija antes de ativar")
            elif mode == "all":
                raise self.Error("para exigir o código em todo login, confirme primeiro o seu próprio e-mail (Minha conta) — assim você testa o envio e não se tranca fora")
        self.db.set_setting("email_otp_mode", mode)
        return mode

    # ------------------------------------------------------------------ convites (lista de e-mails autorizados)
    def invites_list(self, actor) -> dict[str, Any]:
        self.require(actor, "admin")
        return {"invites": self.db.q("SELECT email, role, note, created_by, created_at, used_at, client_id FROM access_invites ORDER BY created_at DESC"),
                "smtp_ready": self.p.notifier.mail_ready(), "google_active": self.google_enabled()}

    def invite_add(self, actor, d) -> dict[str, Any]:
        self.require(actor, "admin")
        email = str(d.get("email", "")).strip().lower()
        role = d.get("role", "viewer")
        note = re.sub(r"[\r\n\t]", " ", str(d.get("note", ""))).strip()[:80]
        if not EMAIL_RE.match(email) or len(email) > 254:
            raise self.Error("e-mail inválido")
        if role not in ("viewer", "dev"):
            raise self.Error("convites só podem dar o perfil viewer ou dev (administrador é sempre promovido manualmente)")
        client_id = self.p.orgs.user_client(d.get("client_id"), role)
        if self.db.one("SELECT 1 FROM users WHERE email=? AND email_verified=1", (email,)):
            raise self.Error("já existe um usuário com este e-mail confirmado: ele já pode entrar com o Google sem convite")
        cur = self.db.one("SELECT 1 FROM access_invites WHERE email=?", (email,))
        if not cur and self.db.one("SELECT COUNT(*) AS n FROM access_invites")["n"] >= MAX_INVITES:
            raise self.Error(f"limite de {MAX_INVITES} convites; remova os antigos")
        now = time.time()
        if cur:
            self.db.x("UPDATE access_invites SET role=?, note=?, created_by=?, created_at=?, used_at=NULL, client_id=? WHERE email=?", (role, note, actor["username"], now, client_id, email))
        else:
            self.db.x("INSERT INTO access_invites(email,role,note,created_by,created_at,client_id) VALUES(?,?,?,?,?,?)", (email, role, note, actor["username"], now, client_id))
        self.db.audit(actor["username"], "convite.criado", email, role)
        sent = False
        if d.get("send") and self.p.notifier.mail_ready() and self._base_url():
            brand = self.db.setting("brand_name") or "Opsteira"
            self.send_mail(email, f"Você foi convidado para o {brand}", f"{actor['username']} autorizou o seu e-mail a acessar o {brand}.\n\nEntre em {self._base_url()} e use “Entrar com o Google” com esta conta.\n\nSe você não esperava este convite, ignore a mensagem.")
            sent = True
        return {"ok": True, "email": email, "role": role, "mail_sent": sent}

    def invite_remove(self, actor, email) -> dict[str, Any]:
        self.require(actor, "admin")
        email = str(email or "").strip().lower()
        if not self.db.one("SELECT 1 FROM access_invites WHERE email=?", (email,)):
            raise self.Error("convite não encontrado", 404)
        self.db.x("DELETE FROM access_invites WHERE email=?", (email,))
        self.db.audit(actor["username"], "convite.removido", email)
        return {"ok": True}
