"""Acesso ao painel: captcha no login, entrada com Google (OpenID Connect), recuperação de senha e e-mail verificado.

Princípios:
- nenhuma resposta revela se um usuário/e-mail existe (recuperação de senha responde sempre igual);
- links e códigos de uso único são guardados só como hash (tabela auth_tickets) e expiram;
- o link de recuperação usa SEMPRE a URL pública configurada, nunca o cabeçalho Host (evita envenenamento de link);
- recuperar a senha não contorna a verificação em duas etapas;
- o login com Google só entra em contas já vinculadas (e-mail verificado) ou, se o administrador permitir, cria contas de
  perfil limitado para domínios autorizados; nunca cria administrador."""
import base64
import hashlib
import json
import os
import re
import secrets
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

from . import security
from .captcha import CaptchaStore, data_uri

EMAIL_RE = re.compile(r"^[^@\s]{1,64}@[A-Za-z0-9.-]{1,190}\.[A-Za-z]{2,}$")
DOMAIN_RE = re.compile(r"^[a-z0-9]([a-z0-9-]*[a-z0-9])?(\.[a-z0-9]([a-z0-9-]*[a-z0-9])?)+$")
GOOGLE_AUTH = "https://accounts.google.com/o/oauth2/v2/auth"
GOOGLE_TOKEN = "https://oauth2.googleapis.com/token"
GOOGLE_ISSUERS = ("https://accounts.google.com", "accounts.google.com")
CAPTCHA_VERIFY = {
    "turnstile": "https://challenges.cloudflare.com/turnstile/v0/siteverify",
    "hcaptcha": "https://api.hcaptcha.com/siteverify",
    "recaptcha": "https://www.google.com/recaptcha/api/siteverify",
}
EXTERNAL = tuple(CAPTCHA_VERIFY)
CSP_EXTRA = {   # origens que cada captcha externo precisa (só entram na CSP quando ele está ativo)
    "turnstile": {"script": ["https://challenges.cloudflare.com"], "connect": ["https://challenges.cloudflare.com"], "style": []},
    "hcaptcha": {"script": ["https://js.hcaptcha.com", "https://*.hcaptcha.com", "https://hcaptcha.com"], "connect": ["https://*.hcaptcha.com", "https://hcaptcha.com"], "style": ["https://*.hcaptcha.com", "https://hcaptcha.com"]},
    "recaptcha": {"script": ["https://www.google.com/recaptcha/", "https://www.gstatic.com/recaptcha/"], "connect": ["https://www.google.com"], "style": []},
}
RESET_TTL = 1800
GENERIC_FORGOT = ("Se existir uma conta com esse usuário ou e-mail e ela tiver um e-mail verificado, enviamos um link para criar uma nova senha "
                  "(vale por 30 minutos e só pode ser usado uma vez). Confira também a caixa de spam.")


def post_form(url, data, timeout=10):
    """POST application/x-www-form-urlencoded → JSON. Erros HTTP com corpo JSON são devolvidos (o chamador decide)."""
    req = urllib.request.Request(security.http_only(url), data=urllib.parse.urlencode(data).encode(), method="POST",
                                 headers={"Content-Type": "application/x-www-form-urlencoded", "Accept": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        try:
            return json.loads(e.read() or b"{}")
        except ValueError:
            raise OSError(f"HTTP {e.code}") from None


def _b64url(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).decode().rstrip("=")


def jwt_claims(tok: str) -> dict:
    """Lê o payload do id_token. A assinatura NÃO é conferida de propósito: o token vem direto do endpoint de token do Google
    por TLS, o que a especificação OpenID Connect (Core §3.1.3.7) aceita no lugar da verificação da assinatura."""
    try:
        p = tok.split(".")[1]
        return json.loads(base64.urlsafe_b64decode(p + "=" * (-len(p) % 4)))
    except Exception as e:  # noqa: BLE001
        raise ValueError("id_token ilegível") from e


class AuthxMixin:
    auth_transport = staticmethod(post_form)
    mail_sync = False

    def _authx_init(self):
        self.captchas = CaptchaStore()
        big = 10 ** 9
        self._cap_ip, self._cap_user = security.LoginLimiter(big, 900), security.LoginLimiter(big, 900)
        self._forgot_lim, self._reset_lim, self._mfa_lim = security.LoginLimiter(5, 900), security.LoginLimiter(10, 900), security.LoginLimiter(8, 900)
        for env, key in (("PANEL_GOOGLE_CLIENT_ID", "google_client_id"), ("PANEL_GOOGLE_CLIENT_SECRET", "google_client_secret")):
            if os.environ.get(env) and not self.db.setting(key):
                self.db.set_setting(key, os.environ[env])

    # ------------------------------------------------------------------ utilidades
    @staticmethod
    def _count(lim, key):
        lim.blocked(key)    # poda as falhas antigas
        return len(lim.fails.get(key, []))

    def _base_url(self):
        return (self.db.setting("public_url") or "").rstrip("/")

    def _ticket_new(self, kind, user_id=0, data=None, ttl=RESET_TTL, ip=""):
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

    def _ticket_use(self, t):
        """Consome o ticket de forma atômica; False se alguém já o usou."""
        with self.db.lock:
            return self.db.conn.execute("UPDATE auth_tickets SET used=1 WHERE hash=? AND used=0", (t["hash"],)).rowcount == 1

    def _ticket_bump(self, t, limit=5):
        """Conta uma tentativa errada no ticket; depois de `limit`, ele é invalidado."""
        n = int(t["data"].get("n", 0)) + 1
        t["data"]["n"] = n
        self.db.x("UPDATE auth_tickets SET data=?, used=? WHERE hash=?", (json.dumps(t["data"]), 1 if n >= limit else 0, t["hash"]))

    def send_mail(self, to, subject, body):
        """Envia em segundo plano (a resposta HTTP não demora nem revela se o e-mail existe)."""
        def job():
            ok, err = self.notifier.mail(to, subject, body)
            if not ok:
                self.db.audit("sistema", "email.falhou", subject, err[:200])
        if self.mail_sync or getattr(self.notifier, "sync", False):
            job()
        else:
            threading.Thread(target=job, daemon=True).start()

    # ------------------------------------------------------------------ captcha
    def captcha_config(self):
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

    def captcha_required(self, ip, username=""):
        c = self.captcha_config()
        if c["mode"] == "off":
            return False
        if c["mode"] == "always":
            return True
        return self._count(self._cap_ip, ip) >= c["after"] or (bool(username) and self._count(self._cap_user, username.lower()) >= c["after"])

    def captcha_new(self):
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

    def _login_failed(self, username, ip, key):
        self.limiter.fail(key)
        self._cap_ip.fail(ip)
        self._cap_user.fail(username.lower())

    def _login_gate(self, username, ip, captcha, key):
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
    def _open_session(self, u, ip, ua, how=""):
        tok, h = security.new_token()
        now = time.time()
        self.db.x("INSERT INTO tokens(token_hash,user_id,expires_at,kind,created_at,last_seen,ip,ua) VALUES(?,?,?, 'session',?,?,?,?)",
                  (h, u["id"], now + self.cfg.session_hours * 3600, now, now, ip, (ua or "")[:160]))
        self.db.audit(u["username"], "login.ok", "", how, ip)
        return tok, {"username": u["username"], "role": u["role"], "totp": bool(u["totp_enabled"]), "must_2fa": self._must_2fa(u), "email": u.get("email") or ""}

    def login_mfa(self, ticket, code, ip="", ua=""):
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
        self.limiter.ok((u["username"].lower(), ip))
        self._cap_user.ok(u["username"].lower())
        return self._open_session(u, ip, ua, "2fa" if not t["data"].get("google") else "google+2fa")

    # ------------------------------------------------------------------ configuração pública e do admin
    def auth_public(self, ip=""):
        c = self.captcha_config()
        return {"captcha": {"mode": c["mode"], "provider": c["provider"], "site_key": c["site_key"], "required": self.captcha_required(ip)},
                "google": {"enabled": self.google_enabled()},
                "reset": {"enabled": self.reset_enabled(), "captcha": c["mode"] != "off"}}

    def reset_enabled(self):
        return self.db.setting("reset_enabled") != "0" and self.notifier.mail_ready() and bool(self._base_url())

    def google_enabled(self):
        g = self.db.setting
        return g("google_enabled") == "1" and bool(g("google_client_id") and g("google_client_secret") and self._base_url())

    def auth_settings(self, actor):
        self.require(actor, "admin")
        g = self.db.setting
        c = self.captcha_config()
        return {
            "captcha": {"mode": g("captcha_mode") or "adaptive", "provider": g("captcha_provider") or "builtin", "site_key": g("captcha_site_key"),
                        "has_secret": bool(g("captcha_secret")), "after": c["after"], "effective_provider": c["provider"], "env_off": os.environ.get("PANEL_CAPTCHA", "").lower() == "off"},
            "google": {"enabled": g("google_enabled") == "1", "client_id": g("google_client_id"), "has_secret": bool(g("google_client_secret")),
                       "domains": g("google_domains"), "auto_create": g("google_auto_create") == "1", "role": g("google_role") or "viewer",
                       "redirect_uri": (self._base_url() + "/api/auth/google/callback") if self._base_url() else "", "active": self.google_enabled()},
            "email_otp": {"mode": self.otp_mode(), "smtp_ready": self.notifier.mail_ready()},
            "reset": {"enabled": g("reset_enabled") != "0", "smtp_ready": self.notifier.mail_ready(), "public_url": self._base_url(), "active": self.reset_enabled()},
        }

    def auth_settings_set(self, actor, d):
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
            enabled = bool(goo.get("enabled", g("google_enabled") == "1"))
            if auto and not doms:
                raise self.Error("para criar contas automaticamente, informe os domínios permitidos (ex.: americanobatista.com.br)")
            if cid and not re.fullmatch(r"[\w.-]+\.apps\.googleusercontent\.com", cid):
                raise self.Error("ID do cliente inválido: ele termina em .apps.googleusercontent.com")
            if enabled:
                if not (cid and secret):
                    raise self.Error("informe o ID do cliente e o segredo do cliente OAuth do Google")
                base = self._base_url()
                if not base or not (base.startswith("https://") or re.match(r"^http://(localhost|127\.0\.0\.1)(:\d+)?$", base)):
                    raise self.Error("o Google exige HTTPS na URL pública (ou localhost); defina em Configurações → Notificações → URL pública")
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

    def csp(self):
        """Política de conteúdo da página: só abre origens externas quando um captcha externo está ativo."""
        c = self.captcha_config()
        ex = CSP_EXTRA.get(c["provider"]) if c["mode"] != "off" else None
        sc, st, cn = (" " + " ".join(ex["script"])) if ex else "", (" " + " ".join(ex["style"])) if ex and ex["style"] else "", (" " + " ".join(ex["connect"])) if ex else ""
        return f"default-src 'self'; script-src 'self'{sc}; style-src 'self' 'unsafe-inline'{st}; img-src 'self' data:; frame-src http: https:; connect-src 'self'{cn}"

    # ------------------------------------------------------------------ Google (OpenID Connect, fluxo com código + PKCE)
    def google_start(self, ip=""):
        if not self.google_enabled():
            raise self.Error("o login com Google não está ativado", 400)
        g = self.db.setting
        state, nonce, verifier = secrets.token_urlsafe(24), secrets.token_urlsafe(16), secrets.token_urlsafe(48)
        # o ticket é indexado pelo próprio state (o valor que volta do Google)
        now = time.time()
        self.db.x("INSERT INTO auth_tickets(hash,kind,user_id,data,expires_at,created_at,ip) VALUES(?,?,?,?,?,?,?)",
                  (security.token_hash(state), "gstate", 0, json.dumps({"nonce": nonce, "verifier": verifier}), now + 600, now, ip))
        q = {"client_id": g("google_client_id"), "redirect_uri": self._base_url() + "/api/auth/google/callback", "response_type": "code",
             "scope": "openid email profile", "state": state, "nonce": nonce, "code_challenge": _b64url(hashlib.sha256(verifier.encode()).digest()),
             "code_challenge_method": "S256", "prompt": "select_account", "access_type": "online"}
        doms = [x for x in g("google_domains").split(",") if x]
        if len(doms) == 1:
            q["hd"] = doms[0]        # só uma dica visual para o Google; a validação real é feita no retorno
        return {"url": GOOGLE_AUTH + "?" + urllib.parse.urlencode(q), "state": state}

    def google_callback(self, code, state, error="", ip=""):
        """Devolve o caminho (fragmento) para onde o navegador deve voltar. Nunca coloca o token de sessão na URL:
        entrega um código de troca de 2 minutos e uso único, que a página converte em sessão por POST."""
        back = "/#/auth/done"
        t = self._ticket_get(state, "gstate")
        if not t or not self._ticket_use(t):
            self.db.audit("google", "login.google_falhou", "", "state inválido ou expirado", ip)
            return back + "?e=" + urllib.parse.quote("a tentativa de login expirou; comece de novo")
        if error or not code:
            self.db.audit("google", "login.google_falhou", "", f"retorno do Google: {error or 'sem código'}"[:200], ip)
            return back + "?e=" + urllib.parse.quote("o Google não autorizou o acesso" if error == "access_denied" else "o Google não concluiu o login")
        try:
            u = self._google_resolve(self._google_exchange(code, t["data"]), ip)
        except self.Error as e:
            return back + "?e=" + urllib.parse.quote(str(e))
        x = self._ticket_new("gdone", u["id"], {}, 120, ip)
        return back + "?" + urllib.parse.urlencode({"x": x, "s": state})

    def _google_exchange(self, code, st):
        g = self.db.setting
        try:
            r = self.auth_transport(GOOGLE_TOKEN, {"code": code, "client_id": g("google_client_id"), "client_secret": g("google_client_secret"),
                                                   "redirect_uri": self._base_url() + "/api/auth/google/callback", "grant_type": "authorization_code", "code_verifier": st["verifier"]})
        except Exception as e:  # noqa: BLE001
            self.db.audit("google", "login.google_falhou", "", f"troca de código: {e}"[:200])
            raise self.Error("não consegui falar com o Google agora; tente de novo") from e
        if not isinstance(r, dict) or not r.get("id_token"):
            self.db.audit("google", "login.google_falhou", "", f"sem id_token: {str(r.get('error') if isinstance(r, dict) else r)[:120]}")
            raise self.Error("o Google recusou o login; tente de novo")
        try:
            cl = jwt_claims(r["id_token"])
        except ValueError:
            raise self.Error("resposta inválida do Google") from None
        problems = []
        if cl.get("iss") not in GOOGLE_ISSUERS:
            problems.append("emissor")
        aud = cl.get("aud")
        if g("google_client_id") not in ([aud] if isinstance(aud, str) else (aud or [])):
            problems.append("destinatário")
        if not isinstance(cl.get("exp"), (int, float)) or cl["exp"] < time.time() - 60:
            problems.append("validade")
        if not secrets.compare_digest(str(cl.get("nonce") or ""), st["nonce"]):
            problems.append("nonce")
        if not cl.get("sub") or not cl.get("email"):
            problems.append("identidade")
        if cl.get("email_verified") not in (True, "true"):
            problems.append("e-mail não verificado")
        if problems:
            self.db.audit("google", "login.google_falhou", "", "token recusado: " + ", ".join(problems))
            raise self.Error("o Google devolveu uma identidade que não pode ser aceita")
        return cl

    def _google_domain_ok(self, cl):
        doms = [x for x in self.db.setting("google_domains").split(",") if x]
        if not doms:
            return True
        email = cl["email"].lower()
        dom = email.rsplit("@", 1)[-1]
        if dom not in doms:
            return False
        # em domínio próprio, só vale conta Google Workspace desse domínio (claim hd); gmail.com não tem hd
        return dom in ("gmail.com", "googlemail.com") or str(cl.get("hd", "")).lower() == dom

    def _google_resolve(self, cl, ip=""):
        sub, email = str(cl["sub"]), cl["email"].lower()
        u = self.db.one("SELECT * FROM users WHERE google_sub=?", (sub,))
        if not u:
            u = self.db.one("SELECT * FROM users WHERE email=? AND email_verified=1", (email,))
            if u and u["google_sub"] and u["google_sub"] != sub:
                self.db.audit(u["username"], "login.google_falhou", "", "e-mail já vinculado a outra conta Google", ip)
                raise self.Error("este usuário já está vinculado a outra conta Google")
            if u:
                if not self._google_domain_ok(cl):
                    self.db.audit(u["username"], "login.google_falhou", "", "domínio não permitido", ip)
                    raise self.Error("o domínio desta conta Google não é permitido neste painel")
                self.db.x("UPDATE users SET google_sub=? WHERE id=?", (sub, u["id"]))
                self.db.audit(u["username"], "google.vinculado", email, "", ip)
        if not u:
            inv = self.db.one("SELECT * FROM access_invites WHERE email=? AND used_at IS NULL", (email,))
            if inv:       # convite = autorização explícita de um administrador (vale mesmo fora dos domínios permitidos)
                u = self._google_create(cl, inv["role"])
                self.db.x("UPDATE access_invites SET used_at=? WHERE email=?", (time.time(), email))
                self.db.audit(u["username"], "google.conta_criada", email, f"convite de {inv['created_by']}, perfil {u['role']}", ip)
            elif self.db.setting("google_auto_create") == "1" and self._google_domain_ok(cl):
                u = self._google_create(cl)
                self.db.audit(u["username"], "google.conta_criada", email, f"perfil {u['role']}", ip)
            else:
                self.db.audit("google", "login.google_falhou", email, "sem conta vinculada", ip)
                raise self.Error("esta conta Google não tem acesso ao painel; peça a um administrador para convidar o seu e-mail")
        if u["disabled"]:
            self.db.audit(u["username"], "login.google_falhou", "", "usuário desativado", ip)
            raise self.Error("este usuário está desativado")
        return u

    def _google_create(self, cl, role=None):
        email = cl["email"].lower()
        base = re.sub(r"[^a-z0-9_.-]", "", email.split("@")[0].lower())[:28] or "usuario"
        if len(base) < 3:
            base = (base + "user")[:6]
        name, i = base, 1
        while self.db.one("SELECT 1 FROM users WHERE username=?", (name,)):
            i += 1
            name = f"{base[:28]}{i}"
        role = role or self.db.setting("google_role") or "viewer"
        if role not in ("viewer", "dev"):
            role = "viewer"
        uid = self.db.x("INSERT INTO users(username,pass_hash,role,created_at,email,email_verified,google_sub) VALUES(?,?,?,?,?,1,?)",
                        (name, security.hash_password(secrets.token_urlsafe(24) + "Aa1"), role, time.time(), email, str(cl["sub"])))
        return self.db.one("SELECT * FROM users WHERE id=?", (uid,))

    def google_finish(self, x, ip="", ua=""):
        t = self._ticket_get(x, "gdone")
        u = self.db.one("SELECT * FROM users WHERE id=? AND disabled=0", (t["user_id"],)) if t else None
        if not t or not u or not self._ticket_use(t):
            raise self.Error("a tentativa de login expirou; comece de novo", 401)
        if u["totp_enabled"]:
            return {"need_2fa": True, "mfa_ticket": self._ticket_new("mfa", u["id"], {"google": True}, 300, ip)}
        if self._otp_needed(u, True):
            return self.otp_challenge(u, ip, True)
        tok, user = self._open_session(u, ip, ua, "google")
        return {"token": tok, "user": user}

    def google_unlink(self, actor, password):
        u = self.db.one("SELECT * FROM users WHERE id=?", (actor["id"],))
        if not security.verify_password(password or "", u["pass_hash"]):
            raise self.Error("senha incorreta", 401)
        self.db.x("UPDATE users SET google_sub='' WHERE id=?", (u["id"],))
        self.db.audit(u["username"], "google.desvinculado")
        return {"ok": True}

    # ------------------------------------------------------------------ esqueci minha senha
    def forgot_password(self, identifier, ip="", captcha=None):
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
        elif not (self.notifier.mail_ready() and self._base_url()):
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

    def reset_check(self, token):
        t = self._ticket_get(token, "reset")
        u = self.db.one("SELECT totp_enabled FROM users WHERE id=? AND disabled=0", (t["user_id"],)) if t else None
        return {"valid": bool(t and u), "needs_code": bool(u and u["totp_enabled"])}

    def reset_password(self, token, password, code="", ip=""):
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
        self.limiter.ok((u["username"].lower(), ip))
        self._cap_user.ok(u["username"].lower())
        self.db.audit(u["username"], "senha.redefinida", "", "por link de recuperação; sessões encerradas", ip)
        if u["email"] and u["email_verified"] and self.notifier.mail_ready():
            self.send_mail(u["email"], "Sua senha foi alterada", f"Olá, {u['username']}.\n\nA senha da sua conta foi alterada agora (IP {ip or 'desconhecido'}). "
                           f"Se não foi você, avise um administrador imediatamente.\n")
        return {"ok": True}

    def admin_reset_link(self, actor, username):
        """Para quando o e-mail não está configurado: o administrador gera um link de uso único e entrega por outro canal."""
        self.require(actor, "admin")
        u = self.db.one("SELECT * FROM users WHERE username=? AND disabled=0", (username,))
        if not u:
            raise self.Error("usuário não encontrado ou desativado", 404)
        tok = self._ticket_new("reset", u["id"], {"by": actor["username"]}, RESET_TTL, "")
        self.db.audit(actor["username"], "senha.link_gerado", username, "link de redefinição gerado pelo administrador")
        base = self._base_url()
        return {"link": f"{base}/#/reset?token={tok}" if base else f"#/reset?token={tok}", "token": tok, "expires_minutes": RESET_TTL // 60, "needs_base": not base}

    def reset_password_local(self, username):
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
    def my_profile(self, actor):
        u = self.db.one("SELECT username, email, email_verified, google_sub FROM users WHERE id=?", (actor["id"],))
        return {"username": u["username"], "email": u["email"] or "", "email_verified": bool(u["email_verified"]), "google_linked": bool(u["google_sub"]),
                "google_enabled": self.google_enabled(), "mail_ready": self.notifier.mail_ready() and bool(self._base_url())}

    def set_my_email(self, actor, password, email):
        u = self.db.one("SELECT * FROM users WHERE id=?", (actor["id"],))
        if not security.verify_password(password or "", u["pass_hash"]):
            raise self.Error("senha incorreta", 401)
        email = self._valid_email(email, u["id"])
        if email == u["email"] and u["email_verified"]:
            return {"email": email, "verified": True, "sent": False}
        self.db.x("UPDATE users SET email=?, email_verified=0 WHERE id=?", (email, u["id"]))
        sent = False
        if self.notifier.mail_ready() and self._base_url():
            tok = self._ticket_new("verify", u["id"], {"email": email}, 86400, "")
            self.send_mail(email, "Confirme seu e-mail", f"Olá, {u['username']}.\n\nConfirme que este e-mail é seu abrindo o link (vale por 24 horas):\n\n{self._base_url()}/#/verify-email?token={tok}\n\n"
                           f"Depois disso você poderá recuperar a senha por e-mail e entrar com o Google.\n")
            sent = True
        self.db.audit(u["username"], "email.alterado", "", "aguardando confirmação" if sent else "sem envio (SMTP/URL pública ausentes)")
        return {"email": email, "verified": False, "sent": sent}

    def verify_email(self, token):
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
            raise self.Error("e-mail inválido")
        other = self.db.one("SELECT id FROM users WHERE email=? AND id<>?", (email, user_id))
        if other:
            raise self.Error("este e-mail já está em uso por outro usuário", 409)
        return email
