"""Acesso ao painel: captcha no login, entrada com Google (OpenID Connect), recuperação de senha e e-mail verificado.

Princípios:
- nenhuma resposta revela se um usuário/e-mail existe (recuperação de senha responde sempre igual);
- links e códigos de uso único são guardados só como hash (tabela auth_tickets) e expiram;
- o link de recuperação usa SEMPRE a URL pública configurada, nunca o cabeçalho Host (evita envenenamento de link);
- recuperar a senha não contorna a verificação em duas etapas;
- o login com Google só entra em contas já vinculadas (e-mail verificado) ou, se o administrador permitir, cria contas de
  perfil limitado para domínios autorizados; nunca cria administrador."""
import json
import os
import re
import secrets
import threading
import time
from typing import Any

from . import security
from .authbase import CAPTCHA_VERIFY, CSP_EXTRA, DOMAIN_RE, EXTERNAL, post_form, RESET_TTL
from .captcha import CaptchaStore, data_uri
from .googlelogin import GoogleLoginMixin
from .recovery import RecoveryMixin


class AuthxMixin(GoogleLoginMixin, RecoveryMixin):
    auth_transport = staticmethod(post_form)
    mail_sync = False

    def _authx_init(self) -> None:
        self.captchas = CaptchaStore()
        big = 10 ** 9
        self._cap_ip, self._cap_user = security.LoginLimiter(big, 900), security.LoginLimiter(big, 900)
        self._forgot_lim, self._reset_lim, self._mfa_lim = security.LoginLimiter(5, 900), security.LoginLimiter(10, 900), security.LoginLimiter(8, 900)
        for env, key in (("PANEL_GOOGLE_CLIENT_ID", "google_client_id"), ("PANEL_GOOGLE_CLIENT_SECRET", "google_client_secret")):
            if os.environ.get(env) and not self.db.setting(key):
                self.db.set_setting(key, os.environ[env])

    # ------------------------------------------------------------------ utilidades
    @staticmethod
    def _count(lim, key) -> int:
        lim.blocked(key)    # poda as falhas antigas
        return len(lim.fails.get(key, []))

    def _base_url(self) -> str:
        return (self.db.setting("public_url") or "").rstrip("/")

    def _ticket_new(self, kind, user_id=0, data=None, ttl=RESET_TTL, ip="") -> str:
        tok = secrets.token_urlsafe(32)
        now = time.time()
        self.db.x("DELETE FROM auth_tickets WHERE expires_at<?", (now - 3600,))
        self.db.x("INSERT INTO auth_tickets(hash,kind,user_id,data,expires_at,created_at,ip) VALUES(?,?,?,?,?,?,?)",
                  (security.token_hash(tok), kind, user_id, json.dumps(data or {}), now + ttl, now, ip))
        return tok

    def _ticket_get(self, tok, kind):
        if not tok or len(str(tok)) > 200:
            return None
        r = self.db.one("SELECT * FROM auth_tickets WHERE hash=? AND kind=? AND used=0 AND expires_at>?", (security.token_hash(str(tok)), kind, time.time()))
        if r:
            r["data"] = json.loads(r["data"] or "{}")
        return r

    def _ticket_use(self, t) -> bool:
        """Consome o ticket de forma atômica; False se alguém já o usou."""
        with self.db.lock:
            return self.db.conn.execute("UPDATE auth_tickets SET used=1 WHERE hash=? AND used=0", (t["hash"],)).rowcount == 1

    def _ticket_bump(self, t, limit=5) -> None:
        """Conta uma tentativa errada no ticket; depois de `limit`, ele é invalidado."""
        n = int(t["data"].get("n", 0)) + 1
        t["data"]["n"] = n
        self.db.x("UPDATE auth_tickets SET data=?, used=? WHERE hash=?", (json.dumps(t["data"]), 1 if n >= limit else 0, t["hash"]))

    def send_mail(self, to, subject, body) -> None:
        """Envia em segundo plano (a resposta HTTP não demora nem revela se o e-mail existe)."""
        def job() -> None:
            ok, err = self.p.notifier.mail(to, subject, body)
            if not ok:
                self.db.audit("sistema", "email.falhou", subject, err[:200])
        if self.mail_sync or getattr(self.p.notifier, "sync", False):
            job()
        else:
            threading.Thread(target=job, daemon=True).start()

    # ------------------------------------------------------------------ captcha
    def captcha_config(self) -> dict[str, Any]:
        g = self.db.setting
        mode = g("captcha_mode") or "adaptive"
        if mode not in ("off", "adaptive", "always"):
            mode = "adaptive"
        if os.environ.get("PANEL_CAPTCHA", "").lower() == "off":
            mode = "off"        # saída de emergência (provedor externo fora do ar, por exemplo)
        provider = g("captcha_provider") or "builtin"
        if provider not in ("builtin",) + EXTERNAL or (provider in EXTERNAL and not (g("captcha_site_key") and g("captcha_secret"))):
            provider = "builtin"
        try:
            after = max(1, min(4, int(g("captcha_after") or 3)))
        except ValueError:
            after = 3
        return {"mode": mode, "provider": provider, "site_key": g("captcha_site_key") if provider in EXTERNAL else "", "after": after}

    def captcha_required(self, ip, username="") -> bool:
        c = self.captcha_config()
        if c["mode"] == "off":
            return False
        if c["mode"] == "always":
            return True
        return self._count(self._cap_ip, ip) >= c["after"] or (bool(username) and self._count(self._cap_user, username.lower()) >= c["after"])

    def captcha_new(self) -> dict[str, Any]:
        if self.captcha_config()["provider"] != "builtin":
            raise self.Error("o captcha usa um provedor externo; o widget é carregado pela página de login", 400)
        cid, svg, _ = self.captchas.new()
        return {"id": cid, "image": data_uri(svg)}

    def captcha_check(self, c, ip=""):
        if not isinstance(c, dict):
            return False
        cfg = self.captcha_config()
        if cfg["provider"] == "builtin":
            return self.captchas.check(c.get("id"), c.get("answer"))
        token = str(c.get("answer") or "")[:4096]
        if not token:
            return False
        try:
            r = self.auth_transport(CAPTCHA_VERIFY[cfg["provider"]], {"secret": self.db.setting("captcha_secret"), "response": token, "remoteip": ip})
        except Exception as e:  # noqa: BLE001
            self.db.audit("sistema", "captcha.provedor_indisponivel", cfg["provider"], str(e)[:200])
            return False        # falha fechada; saída de emergência: PANEL_CAPTCHA=off
        return bool(isinstance(r, dict) and r.get("success"))

    def _login_name(self, ident):
        """Aceita o e-mail verificado no lugar do usuário no campo de login."""
        ident = str(ident or "").strip()
        if "@" in ident:
            r = self.db.one("SELECT username FROM users WHERE email=? AND email_verified=1 AND disabled=0", (ident.lower(),))
            if r:
                return r["username"]
        return ident

    def _login_failed(self, username, ip, key) -> None:
        self.p.limiter.fail(key)
        self._cap_ip.fail(ip)
        self._cap_user.fail(username.lower())

    def _login_gate(self, username, ip, captcha, key) -> None:
        """Se o captcha é exigido agora, ele vem ANTES da conferência de senha (robô sem captcha não testa senhas)."""
        if not self.captcha_required(ip, username):
            return
        if not captcha:
            reason = "confirme o captcha para continuar"
        elif not self.captcha_check(captcha, ip):
            reason = "captcha incorreto ou expirado; tente de novo com a nova imagem"
        else:
            return
        self._login_failed(username, ip, key)
        self.db.audit(username, "login.captcha_falhou", "", "", ip)
        raise self.Error(reason, 401, {"captcha_required": True})

    # ------------------------------------------------------------------ sessão (compartilhado por senha, 2FA e Google)
    def _open_session(self, u, ip, ua, how="") -> tuple[Any, dict[str, Any]]:
        tok, h = security.new_token()
        now = time.time()
        self.db.x("INSERT INTO tokens(token_hash,user_id,expires_at,kind,created_at,last_seen,ip,ua) VALUES(?,?,?, 'session',?,?,?,?)",
                  (h, u["id"], now + self.cfg.session_hours * 3600, now, now, ip, (ua or "")[:160]))
        self.db.audit(u["username"], "login.ok", "", how, ip)
        return tok, {"username": u["username"], "role": u["role"], "totp": bool(u["totp_enabled"]), "must_2fa": self._must_2fa(u), "email": u.get("email") or ""}

    def login_mfa(self, ticket, code, ip="", ua="") -> tuple[Any, dict[str, Any]]:
        """Segunda etapa com o ticket devolvido pelo login (senha ou Google já conferidos): só falta o código 2FA."""
        if self._count(self._mfa_lim, ip) >= 8:
            raise self.Error("muitas tentativas; aguarde 15 minutos", 429)
        t = self._ticket_get(ticket, "mfa")
        u = self.db.one("SELECT * FROM users WHERE id=? AND disabled=0", (t["user_id"],)) if t else None
        if not t or not u:
            self._mfa_lim.fail(ip)
            raise self.Error("a etapa de login expirou; entre de novo", 401, {"restart": True})
        if not self._check_2fa(u, code):
            self._mfa_lim.fail(ip)
            self._ticket_bump(t)
            self.db.audit(u["username"], "login.2fa_falhou", "", "", ip)
            raise self.Error("código de verificação inválido", 401, {"need_2fa": True})
        if not self._ticket_use(t):
            raise self.Error("a etapa de login expirou; entre de novo", 401, {"restart": True})
        self.p.limiter.ok((u["username"].lower(), ip))
        self._cap_user.ok(u["username"].lower())
        return self._open_session(u, ip, ua, "2fa" if not t["data"].get("google") else "google+2fa")

    # ------------------------------------------------------------------ configuração pública e do admin
    def auth_public(self, ip="") -> dict[str, Any]:
        c = self.captcha_config()
        return {"captcha": {"mode": c["mode"], "provider": c["provider"], "site_key": c["site_key"], "required": self.captcha_required(ip)},
                "google": {"enabled": self.google_enabled()},
                "reset": {"enabled": self.reset_enabled(), "captcha": c["mode"] != "off"}}

    def reset_enabled(self) -> bool:
        return self.db.setting("reset_enabled") != "0" and self.p.notifier.mail_ready() and bool(self._base_url())

    def google_enabled(self) -> bool:
        g = self.db.setting
        return g("google_enabled") == "1" and bool(g("google_client_id") and g("google_client_secret") and self._base_url())

    def auth_settings(self, actor) -> dict[str, Any]:
        self.require(actor, "admin")
        g = self.db.setting
        c = self.captcha_config()
        return {
            "captcha": {"mode": g("captcha_mode") or "adaptive", "provider": g("captcha_provider") or "builtin", "site_key": g("captcha_site_key"),
                        "has_secret": bool(g("captcha_secret")), "credential": self.credential_info("captcha", "captcha_secret"), "after": c["after"], "effective_provider": c["provider"], "env_off": os.environ.get("PANEL_CAPTCHA", "").lower() == "off"},
            "google": {"enabled": g("google_enabled") == "1", "client_id": g("google_client_id"), "has_secret": bool(g("google_client_secret")), "credential": self.credential_info("google", "google_client_secret"),
                       "domains": g("google_domains"), "auto_create": g("google_auto_create") == "1", "role": g("google_role") or "viewer",
                       "redirect_uri": (self._base_url() + "/api/auth/google/callback") if self._base_url() else "", "active": self.google_enabled()},
            "email_otp": {"mode": self.otp_mode(), "smtp_ready": self.p.notifier.mail_ready()},
            "reset": {"enabled": g("reset_enabled") != "0", "smtp_ready": self.p.notifier.mail_ready(), "public_url": self._base_url(), "active": self.reset_enabled()},
        }

    def auth_settings_set(self, actor, d) -> dict[str, Any]:
        self.require(actor, "admin")
        g, s = self.db.setting, self.db.set_setting
        cap, goo, rst = d.get("captcha") or {}, d.get("google") or {}, d.get("reset") or {}
        changes = []
        if cap:
            mode = cap.get("mode", g("captcha_mode") or "adaptive")
            prov = cap.get("provider", g("captcha_provider") or "builtin")
            if mode not in ("off", "adaptive", "always"):
                raise self.Error("modo de captcha inválido")
            if prov not in ("builtin",) + EXTERNAL:
                raise self.Error("provedor de captcha inválido")
            site = str(cap.get("site_key", g("captcha_site_key"))).strip()
            if cap.get("clear_secret"):         # sem a chave o provedor externo não funciona: volta para o captcha embutido
                prov = "builtin"
                s("captcha_secret", "")
                changes.append("chave do captcha removida")
            secret = str(cap.get("secret") or "").strip() or g("captcha_secret")
            if prov in EXTERNAL and not (site and secret):
                raise self.Error("informe a chave do site e a chave secreta do provedor de captcha")
            try:
                after = int(cap.get("after", g("captcha_after") or 3))
            except (TypeError, ValueError):
                raise self.Error("'após quantas falhas' deve ser um número de 1 a 4") from None
            if not 1 <= after <= 4:
                raise self.Error("'após quantas falhas' deve ficar entre 1 e 4 (o bloqueio por tentativas é em 5)")
            s("captcha_mode", mode), s("captcha_provider", prov), s("captcha_site_key", site), s("captcha_after", str(after))
            if cap.get("secret"):
                s("captcha_secret", secret)
            changes.append(f"captcha={mode}/{prov}")
        if goo:
            cid = str(goo.get("client_id", g("google_client_id"))).strip()
            secret = str(goo.get("secret") or "").strip() or g("google_client_secret")
            doms = [x.strip().lower().lstrip("@") for x in str(goo.get("domains", g("google_domains"))).replace(";", ",").split(",") if x.strip()]
            for x in doms:
                if not DOMAIN_RE.match(x):
                    raise self.Error(f"domínio inválido: {x}")
            role = goo.get("role", g("google_role") or "viewer")
            if role not in ("viewer", "dev"):
                raise self.Error("contas criadas pelo Google só podem ser viewer ou dev (administrador é sempre promovido manualmente)")
            auto = bool(goo.get("auto_create", g("google_auto_create") == "1"))
            enabled = bool(goo.get("enabled", g("google_enabled") == "1")) and not goo.get("clear_secret")
            if goo.get("clear_secret"):
                s("google_client_secret", "")
                changes.append("segredo do Google removido")
            if auto and not doms:
                raise self.Error("para criar contas automaticamente, informe os domínios permitidos (ex.: suaempresa.com.br)")
            if cid and not re.fullmatch(r"[\w.-]+\.apps\.googleusercontent\.com", cid):
                raise self.Error("ID do cliente inválido: ele termina em .apps.googleusercontent.com")
            if enabled:
                if not (cid and secret):
                    raise self.Error("informe o ID do cliente e o segredo do cliente OAuth do Google")
                base = self._base_url()
                if not base or not (base.startswith("https://") or re.match(r"^http://(localhost|127\.0\.0\.1)(:\d+)?$", base)):
                    raise self.Error("o Google exige HTTPS no endereço do painel (ou localhost); defina em Rede, Domínios")
            s("google_client_id", cid), s("google_domains", ",".join(doms)), s("google_role", role), s("google_auto_create", "1" if auto else "0"), s("google_enabled", "1" if enabled else "0")
            if goo.get("secret"):
                s("google_client_secret", secret)
            changes.append(f"google={'on' if enabled else 'off'}")
        if d.get("email_otp"):
            changes.append(f"email_otp={self.otp_settings_apply(actor, str(d['email_otp'].get('mode', 'off')))}")
        if rst:
            s("reset_enabled", "1" if rst.get("enabled", True) else "0")
            changes.append(f"reset={'on' if rst.get('enabled', True) else 'off'}")
        self.db.audit(actor["username"], "acesso.configuracao", "", " ".join(changes))
        return self.auth_settings(actor)

    def csp(self) -> str:
        """Política de conteúdo da página: só abre origens externas quando um captcha externo está ativo."""
        c = self.captcha_config()
        ex = CSP_EXTRA.get(c["provider"]) if c["mode"] != "off" else None
        sc, st, cn = (" " + " ".join(ex["script"])) if ex else "", (" " + " ".join(ex["style"])) if ex and ex["style"] else "", (" " + " ".join(ex["connect"])) if ex else ""
        return f"default-src 'self'; script-src 'self'{sc}; style-src 'self' 'unsafe-inline'{st}; img-src 'self' data:; frame-src http: https:; connect-src 'self'{cn}"
