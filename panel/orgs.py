"""Organizações: cada empresa cuida dos próprios membros e, se a equipe da plataforma permitir, cadastra as próprias aplicações.

Uma conta pertence a no máximo uma organização (`users.client_id`). Dentro dela há três papéis:
    manager  Responsável: publica e também adiciona, muda e desativa membros (`role=dev` + `org_admin=1`)
    dev      Desenvolvedor: publica, volta versões e edita variáveis
    viewer   Só leitura
Quem não tem organização é da equipe da plataforma e segue os perfis de sempre."""
import ipaddress
import re
import secrets
import socket
import threading
from urllib.parse import urlsplit

ORG_ROLES = ("manager", "dev", "viewer")
ROLE_NAMES = {"manager": "Responsável", "dev": "Desenvolvedor", "viewer": "Só leitura"}
APP_FIELDS = ("repo_url", "branch", "git_token", "context_dir", "dockerfile", "container_port", "health_path")
MAX_MEMBERS = 200


def org_role(u):
    return "manager" if u.get("org_admin") else u["role"]


def repo_host(url):
    """O servidor de um endereço Git: https://…, ssh://… ou git@servidor:caminho."""
    if re.match(r"^[a-z]+://", url):
        try:
            return urlsplit(url).hostname or ""
        except ValueError:
            return ""
    m = re.match(r"^[^@/:]+@([^:/]+):", url)
    return m[1] if m else ""


class OrgsMixin:
    _org_apps_lock = threading.Lock()

    # ------------------------------------------------------------------ a organização de quem está usando
    def _own_org(self, user, manager=False):
        if user.get("client_id") is None:
            raise self.Error("esta conta é da equipe da plataforma e não pertence a uma organização", 404)
        if manager and not user.get("org_admin"):
            raise self.Error("só o Responsável pela organização pode fazer isto", 403)
        return self._client(user["client_id"])

    def _org_app_count(self, cid):
        return self.db.one("SELECT COUNT(*) n FROM apps WHERE client_id=? AND preview_of IS NULL", (cid,))["n"]

    def org_brief(self, user):
        """Resumo que acompanha a sessão."""
        c, n = self._own_org(user), self._org_app_count(user["client_id"])
        return {"id": c["id"], "name": c["name"], "manager": bool(user.get("org_admin")), "apps": n, "max_apps": c["max_apps"],
                "can_create": bool(user.get("org_admin")) and n < c["max_apps"]}

    def org_home(self, user):
        c = self._own_org(user)
        return {**self.org_brief(user), "separated": bool(c["net_isolated"]), "contact": c["contact"], "members": self.org_members(c["id"], full=bool(user.get("org_admin")))}

    # ------------------------------------------------------------------ membros
    def org_members(self, cid, full=True):
        rows = self.db.q("SELECT username,role,org_admin,disabled,email,totp_enabled,created_at FROM users WHERE client_id=? ORDER BY disabled, username", (cid,))
        out = [{"username": r["username"], "role": org_role(r), "disabled": bool(r["disabled"])} for r in rows]
        if full:
            for m, r in zip(out, rows):
                seen = self.db.one("SELECT MAX(last_seen) t FROM tokens t JOIN users u ON u.id=t.user_id WHERE u.username=?", (r["username"],))["t"]
                m.update(email=r["email"] or "", totp=bool(r["totp_enabled"]), last_seen=seen)
        return out

    def _org_scope(self, actor, cid):
        """Administrador da plataforma cuida de qualquer organização; o Responsável, só da dele. Devolve a organização."""
        if actor.get("client_id") is None:
            self.require(actor, "admin")
            return self._client(cid)
        org = self._own_org(actor, manager=True)
        if cid != org["id"]:
            raise self.Error("não encontrado", 404)
        return org

    def _member(self, org, username):
        u = self.db.one("SELECT * FROM users WHERE username=? AND client_id=?", (username, org["id"]))
        if not u:
            raise self.Error("não encontrado", 404)      # igual para quem não existe e para quem é de outra organização
        return u

    def _member_role(self, value):
        if value not in ORG_ROLES:
            raise self.Error("papel inválido: use manager, dev ou viewer")
        return ("dev", 1) if value == "manager" else (value, 0)

    def _password_link(self, actor, u):
        link = self._new_reset_link(actor, u)
        return {k: link[k] for k in ("link", "expires_minutes", "needs_base")}

    def member_add(self, actor, cid, d):
        """Cria a conta sem senha e devolve o link em que a própria pessoa cria a dela. O e-mail só vale depois de confirmado por ela."""
        org = self._org_scope(actor, cid)
        role, manager = self._member_role(d.get("role", "viewer"))
        if self.db.one("SELECT COUNT(*) n FROM users WHERE client_id=?", (cid,))["n"] >= MAX_MEMBERS:
            raise self.Error(f"limite de {MAX_MEMBERS} membros por organização", 409)
        username, email = str(d.get("username", "")).strip(), str(d.get("email", "") or "").strip()
        self._insert_user(username, secrets.token_urlsafe(48) + "Aa1", role, self._valid_email(email) if email else "", cid, org_admin=manager, verified=False)
        self.db.audit(actor["username"], "organizacao.membro_adicionado", username, f"{org['name']}: {ROLE_NAMES['manager' if manager else role]}")
        return {"username": username, **self._password_link(actor, self._member(org, username))}

    def member_update(self, actor, cid, username, d):
        org = self._org_scope(actor, cid)
        u = self._member(org, username)
        if username == actor["username"]:
            raise self.Error("você não pode mudar o próprio papel nem desativar a si mesmo; peça a outro Responsável")
        done = []
        if "role" in d:
            role, manager = self._member_role(d["role"])
            self.db.x("UPDATE users SET role=?, org_admin=? WHERE id=?", (role, manager, u["id"]))
            done.append(ROLE_NAMES[d["role"]])
        if "disabled" in d:
            self.db.x("UPDATE users SET disabled=? WHERE id=?", (1 if d["disabled"] else 0, u["id"]))
            if d["disabled"]:
                self.db.x("DELETE FROM tokens WHERE user_id=?", (u["id"],))
                self.db.x("DELETE FROM auth_tickets WHERE user_id=?", (u["id"],))
            done.append("desativado" if d["disabled"] else "reativado")
        self.db.audit(actor["username"], "organizacao.membro_alterado", username, f"{org['name']}: {', '.join(done)}")
        return self.org_members(cid)

    def member_link(self, actor, cid, username):
        u = self._member(self._org_scope(actor, cid), username)
        if u["disabled"]:
            raise self.Error("reative a pessoa antes de gerar o link", 409)
        return self._password_link(actor, u)

    # ------------------------------------------------------------------ aplicações cadastradas pela própria organização
    def org_repo_guard(self, user, url):
        """Quem é de uma organização não pode apontar o painel para arquivos deste computador nem para a rede interna."""
        if user.get("client_id") is None:
            return
        host = repo_host(str(url or "").strip())
        if not host:
            raise self.Error("use o endereço https://… ou git@… do repositório")
        try:
            found = {i[4][0].split("%")[0] for i in socket.getaddrinfo(host, None)}
        except (OSError, UnicodeError):
            raise self.Error(f"não encontrei o servidor {host}; confira o endereço do repositório") from None
        if not all(ipaddress.ip_address(ip).is_global for ip in found):
            raise self.Error("este endereço é da rede interna; use um repositório acessível pela internet")

    def org_app_create(self, actor, d):
        org = self._own_org(actor, manager=True)
        self.org_repo_guard(actor, d.get("repo_url"))
        body = {k: d[k] for k in APP_FIELDS if d.get(k) is not None}
        with self._org_apps_lock:
            if self._org_app_count(org["id"]) >= org["max_apps"]:
                raise self.Error("a sua organização chegou ao limite de aplicações; fale com a equipe da plataforma" if org["max_apps"] else
                                 "a equipe da plataforma cadastra as aplicações da sua organização; peça a ela", 403)
            return self.create_app(actor, {**body, "name": d.get("name"), "client_id": org["id"]})

    def org_app_update(self, actor, app_id, d):
        """O Responsável corrige a origem e a porta. Domínio, recursos, servidores e estratégia continuam com a equipe."""
        self._own_org(actor, manager=True)
        app = self.get_app(app_id)
        d = {k: v for k, v in d.items() if k != "name" or v != app["name"]}      # o guia repete o nome ao corrigir
        extra = sorted(set(d) - set(APP_FIELDS))
        if extra:
            raise self.Error("só a equipe da plataforma muda: " + ", ".join(extra), 403)
        if app["preview_of"]:
            raise self.Error("um preview segue a configuração da aplicação de origem", 409)
        if "repo_url" in d:
            self.org_repo_guard(actor, d["repo_url"])
        self.update_app(actor, app_id, d)
