"""Login, sessões, usuários e tokens de API."""
import re
import secrets
import time

from . import security
from .errors import PanelError


class UsersMixin:
    def bootstrap_admin(self):
        if self.db.one("SELECT id FROM users LIMIT 1"):
            return
        pw = self.cfg.admin_password or secrets.token_urlsafe(12) + "Aa1"
        self.db.x("INSERT INTO users(username,pass_hash,role,created_at) VALUES(?,?,?,?)",
                  (self.cfg.admin_user, security.hash_password(pw), "admin", time.time()))
        self.generated_admin_password = None if self.cfg.admin_password else pw
        self.db.audit("sistema", "usuario.admin_criado", self.cfg.admin_user)

    def login(self, username, password, ip="", code="", ua="", captcha=None):
        username = self._login_name(username)
        key = (username.lower(), ip)
        if self.limiter.blocked(key):
            raise PanelError("muitas tentativas; aguarde 15 minutos", 429)
        self._login_gate(username, ip, captcha, key)
        u = self.db.one("SELECT * FROM users WHERE username=? AND disabled=0", (username,))
        if not u or not security.verify_password(password, u["pass_hash"]):
            self._login_failed(username, ip, key)
            self.db.audit(username, "login.falhou", "", "", ip)
            raise PanelError("usuário ou senha inválidos", 401)
        if u["totp_enabled"]:
            # a senha já foi conferida (e o captcha, se exigido, consumido): o ticket permite mandar só o código na etapa seguinte
            if not code:
                raise PanelError("informe o código de verificação em duas etapas", 401, {"need_2fa": True, "mfa_ticket": self._ticket_new("mfa", u["id"], {}, 300, ip)})
            if not self._check_2fa(u, code):
                self._login_failed(username, ip, key)
                self.db.audit(username, "login.2fa_falhou", "", "", ip)
                raise PanelError("código de verificação inválido", 401, {"need_2fa": True, "mfa_ticket": self._ticket_new("mfa", u["id"], {}, 300, ip)})
        self.limiter.ok(key)
        self._cap_user.ok(username.lower())
        if self._otp_needed(u, False):
            raise PanelError(f"enviamos um código de 6 dígitos para {self.otp_hint(u)}", 401, self.otp_challenge(u, ip, False))
        return self._open_session(u, ip, ua, "2fa" if u["totp_enabled"] else "")

    def auth(self, token):
        if not token:
            return None
        th = security.token_hash(token)
        r = self.db.one("SELECT u.username, u.role, u.id, u.client_id, u.org_admin, u.totp_enabled, t.expires_at, t.token_hash, t.last_seen, t.kind FROM tokens t JOIN users u ON u.id=t.user_id WHERE t.token_hash=? AND u.disabled=0", (th,))
        now = time.time()
        if not r or r["expires_at"] < now:
            return None
        if r["kind"] == "session":
            idle = self.cfg.idle_minutes * 60
            if idle and r["last_seen"] and now - r["last_seen"] > idle:
                self.db.x("DELETE FROM tokens WHERE token_hash=?", (th,))
                return None
            if not r["last_seen"] or now - r["last_seen"] > 60:
                self.db.x("UPDATE tokens SET last_seen=? WHERE token_hash=?", (now, th))
        r["must_2fa"] = r["kind"] == "session" and self._must_2fa(r)
        return r

    def logout(self, token):
        self.db.x("DELETE FROM tokens WHERE token_hash=?", (security.token_hash(token),))

    @staticmethod
    def require(user, role):
        if security.ROLES[user["role"]] < security.ROLES[role]:
            raise PanelError("sem permissão para esta ação", 403)

    def _insert_user(self, username, password, role, email="", client_id=None, org_admin=0, verified=True):
        """Confere e grava uma conta nova. Quem chama já conferiu a permissão."""
        if not re.match(r"^[a-zA-Z0-9_.-]{3,32}$", username):
            raise PanelError("usuário: 3 a 32 caracteres (letras, números, . _ -)", 400, {"field": "username"})
        if role not in security.ROLES:
            raise PanelError("perfil inválido")
        err = security.check_password_policy(password, self.pw_policy(), username)
        if err:
            raise PanelError(err, 400, {"field": "password"})
        if self.db.one("SELECT id FROM users WHERE username=?", (username,)):
            raise PanelError("usuário já existe", 409, {"field": "username"})
        self.db.x("INSERT INTO users(username,pass_hash,role,created_at,email,email_verified,client_id,org_admin) VALUES(?,?,?,?,?,?,?,?)",
                  (username, security.hash_password(password), role, time.time(), email, 1 if email and verified else 0, client_id, org_admin))

    def create_user(self, actor, username, password, role, email="", client_id=None, org_admin=False):
        self.require(actor, "admin")
        if role not in security.ROLES:
            raise PanelError("perfil inválido")
        client_id = self.user_client(client_id, role)
        org_admin = self._org_admin_flag(org_admin, client_id, role)
        email = self._valid_email(email) if email else ""
        if not password and email:
            password = secrets.token_urlsafe(48) + "Aa1"      # sem senha definida: a pessoa entra pelo Google ou usa "Esqueci minha senha"
        self._insert_user(username, password, role, email, client_id, org_admin)
        self.db.audit(actor["username"], "usuario.criado", username, f"perfil {role}{' com e-mail' if email else ''}{f' organização {client_id}' if client_id else ''}{' responsável' if org_admin else ''}")

    @staticmethod
    def _org_admin_flag(value, client_id, role):
        if value and (client_id is None or role != "dev"):
            raise PanelError("o Responsável precisa ser de uma organização e ter o perfil Desenvolvedor")
        return 1 if value else 0

    def set_user(self, actor, username, role=None, disabled=None, password=None, email=None, client_id=False, org_admin=None):
        """`client_id`: False = não muda; None = pessoa da equipe; número = só as aplicações daquela organização."""
        self.require(actor, "admin")
        u = self.db.one("SELECT * FROM users WHERE username=?", (username,))
        if not u:
            raise PanelError("usuário não encontrado", 404)
        if username == actor["username"] and (disabled or (role and role != "admin")):
            raise PanelError("você não pode rebaixar nem desativar a si mesmo")
        if role and role not in security.ROLES:
            raise PanelError("perfil inválido")
        if role or client_id is not False or org_admin is not None:        # confere antes de gravar: ninguém de uma organização pode virar administrador sem querer
            cid = self.user_client(u["client_id"] if client_id is False else client_id, role or u["role"])
            stays = cid is not None and cid == u["client_id"] and (role or u["role"]) == "dev"        # mudou de organização ou de perfil: deixa de ser Responsável
            manager = self._org_admin_flag(org_admin if org_admin is not None else u["org_admin"] and stays, cid, role or u["role"])
            self.db.x("UPDATE users SET client_id=?, org_admin=? WHERE id=?", (cid, manager, u["id"]))
        if role:
            self.db.x("UPDATE users SET role=? WHERE id=?", (role, u["id"]))
        if disabled is not None:
            self.db.x("UPDATE users SET disabled=? WHERE id=?", (1 if disabled else 0, u["id"]))
            if disabled:
                self.db.x("DELETE FROM tokens WHERE user_id=?", (u["id"],))
        if password:
            err = security.check_password_policy(password, self.pw_policy(), username)
            if err:
                raise PanelError(err, 400, {"field": "password"})
            self.db.x("UPDATE users SET pass_hash=?, pw_changed_at=? WHERE id=?", (security.hash_password(password), time.time(), u["id"]))
            self.db.x("DELETE FROM tokens WHERE user_id=?", (u["id"],))
        if email is not None:
            em = self._valid_email(email, u["id"]) if str(email).strip() else ""
            self.db.x("UPDATE users SET email=?, email_verified=? WHERE id=?", (em, 1 if em else 0, u["id"]))   # cadastrado pelo administrador = confirmado
        self.db.audit(actor["username"], "usuario.alterado", username, f"role={role} disabled={disabled} senha={'sim' if password else 'não'}{' email' if email is not None else ''}{f' organização={client_id}' if client_id is not False else ''}{f' responsável={bool(org_admin)}' if org_admin is not None else ''}")

    def change_own_password(self, actor, old, new):
        u = self.db.one("SELECT * FROM users WHERE id=?", (actor["id"],))
        if not security.verify_password(old, u["pass_hash"]):
            raise PanelError("senha atual incorreta", 401, {"field": "old"})
        err = security.check_password_policy(new, self.pw_policy(), actor["username"])
        if err:
            raise PanelError(err, 400, {"field": "new"})
        self.db.x("UPDATE users SET pass_hash=? WHERE id=?", (security.hash_password(new), u["id"]))
        self.db.x("DELETE FROM tokens WHERE user_id=? AND kind='session' AND token_hash<>?", (u["id"], actor.get("token_hash", "")))
        self.db.audit(actor["username"], "senha.alterada", "", "outras sessões encerradas")

    def create_api_token(self, actor, label):
        self.require(actor, "dev")
        tok, h = security.new_token()
        self.db.x("INSERT INTO tokens(token_hash,user_id,expires_at,kind,label) VALUES(?,?,?, 'api', ?)", (h, actor["id"], time.time() + 90 * 86400, label[:60]))
        self.db.audit(actor["username"], "token_api.criado", label[:60])
        return tok
