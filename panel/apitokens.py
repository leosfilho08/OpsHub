"""Tokens de API: por quanto tempo valem e o que podem fazer.

Um token nunca pode mais do que a conta que o criou. Além disso, ele pode nascer menor: só para ler, ou só para publicar uma aplicação. O
limite é conferido na portaria das rotas (web/app.py), pelo que está liberado: uma rota nova nasce fechada para o token que só publica."""
import time
from typing import Any

from .area import Area
from . import security

DAYS = (7, 30, 90, 365)
FULL, READ, DEPLOY = "", "read", "deploy"
# o que um token que só publica alcança, e sempre só na aplicação dele: achar, publicar e acompanhar
DEPLOY_ROUTES = {("GET", "/api/me"), ("GET", "/api/apps"), ("GET", "/api/apps/{id}"), ("GET", "/api/apps/{id}/deployments"), ("GET", "/api/deployments/{id}"),
                 ("POST", "/api/apps/{id}/deploy")}


class ApiTokensMixin(Area):
    def create_api_token(self, actor, label, days=90, scope=FULL, app_id=None):
        self.require(actor, "dev")
        label = (label or "").strip()[:60] or "api"
        if days not in DAYS:
            raise self.Error("validade inválida: escolha 7, 30, 90 ou 365 dias", 400, {"field": "days"})
        if scope not in (FULL, READ, DEPLOY):
            raise self.Error("limite inválido", 400, {"field": "scope"})
        app = None
        if scope == DEPLOY:
            app = next((a for a in self.p.orgs.visible_apps(actor) if a["id"] == app_id), None)
            if not app:
                raise self.Error("escolha a aplicação que este token publica", 400, {"field": "app_id"})
        token, digest = security.new_token()
        now = time.time()
        self.db.x("INSERT INTO tokens(token_hash,user_id,created_at,expires_at,kind,label,scope,app_id) VALUES(?,?,?,?,'api',?,?,?)",
                  (digest, actor["id"], now, now + days * 86400, label, scope, app["id"] if app else None))
        can = {FULL: "tudo da conta", READ: "só ler"}.get(scope) or f"só publicar {app['name']}"      # type: ignore[index]
        self.db.audit(actor["username"], "token_api.criado", label, f"{can}, {days} dias")
        return token

    def api_tokens(self, actor) -> list[dict[str, Any]]:
        rows = self.db.q("""SELECT t.token_hash, t.label, t.created_at, t.last_seen, t.expires_at, t.scope, t.app_id, a.name AS app_name FROM tokens t LEFT JOIN apps a ON a.id=t.app_id
                            WHERE t.user_id=? AND t.kind='api' AND t.expires_at>? ORDER BY t.expires_at""", (actor["id"], time.time()))
        return [{"id": r.pop("token_hash")[:12], **r} for r in rows]

    @staticmethod
    def shrink_to_token(user):
        """O perfil que vale para este pedido: o da conta, reduzido ao limite do token."""
        if user["scope"] == READ:
            user["role"] = "viewer"
        elif user["scope"] == DEPLOY and user["role"] == "admin":
            user["role"] = "dev"                # publicar direto na produção, pulando o teste, é decisão de administrador
        return user

    def token_guard(self, user, method, pattern, mark, params) -> None:
        scope = user.get("scope")
        if scope == READ and method != "GET":
            raise self.Error("este token só lê: crie outro em Configurações, Minha conta para mudar algo", 403)
        if scope != DEPLOY:
            return
        if (method, pattern) not in DEPLOY_ROUTES:
            raise self.Error("este token só publica uma aplicação", 403)
        if mark in ("app", "deployment") and self.p.orgs.app_of(mark, params.get("id", "")) != user["token_app"]:
            raise self.Error("não encontrado", 404)
