"""Entrar com o Google: OpenID Connect, fluxo com código e PKCE."""
import hashlib
import json
import re
import secrets
import time
import urllib.parse
import urllib.request
from typing import Any

from . import security
from .area import Area
from .authbase import _b64url, GOOGLE_AUTH, GOOGLE_ISSUERS, GOOGLE_TOKEN, jwt_claims


class GoogleLoginMixin(Area):
    # ------------------------------------------------------------------ Google (OpenID Connect, fluxo com código + PKCE)
    def google_start(self, ip="") -> dict[str, Any]:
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

    def google_callback(self, code, state, error="", ip="") -> str:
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

    def _google_exchange(self, code, st) -> dict:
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

    def _google_domain_ok(self, cl) -> bool:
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
                u = self._google_create(cl, inv["role"], inv["client_id"])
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

    def _google_create(self, cl, role=None, client_id=None):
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
        uid = self.db.x("INSERT INTO users(username,pass_hash,role,created_at,email,email_verified,google_sub,client_id) VALUES(?,?,?,?,?,1,?,?)",
                        (name, security.hash_password(secrets.token_urlsafe(24) + "Aa1"), role, time.time(), email, str(cl["sub"]), client_id))
        return self.db.one("SELECT * FROM users WHERE id=?", (uid,))

    def google_finish(self, x, ip="", ua="") -> dict[str, Any]:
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

    def google_unlink(self, actor, password) -> dict[str, Any]:
        u = self.db.one("SELECT * FROM users WHERE id=?", (actor["id"],))
        if not security.verify_password(password or "", u["pass_hash"]):
            raise self.Error("senha incorreta", 401)
        self.db.x("UPDATE users SET google_sub='' WHERE id=?", (u["id"],))
        self.db.audit(u["username"], "google.desvinculado")
        return {"ok": True}
