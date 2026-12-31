"""Acesso por organização (tabela `clients`): quem é de uma organização só enxerga as aplicações dela.

Funciona por negação: nas rotas, só o que está marcado com `client=` fica aberto para esse usuário, e todo o resto responde 403.
Assim, uma rota nova esquecida nasce fechada. O valor da marca diz como conferir o pedido:

    "self"        dados da própria pessoa ou do painel (sem as versões), sem relação com aplicações
    "list"        a própria função devolve só o que o cliente pode ver (usa `visible_apps`)
    "app"         o {id} do caminho é de uma aplicação
    "deployment"  o {id} do caminho é de um pipeline
    "job"         o {id} do caminho é de uma execução de tarefa agendada
    "org"         dados da própria organização; a função usa só o client_id da sessão, nunca um id que veio no pedido
    "manager"     como "org", mas só para o Responsável pela organização
"""
from typing import Any

from .area import Area


# O preview de um PR pertence ao cliente da aplicação de origem, mesmo que ela tenha mudado de cliente depois.
OWNER = "CASE WHEN a.preview_of IS NULL THEN a.client_id ELSE (SELECT o.client_id FROM apps o WHERE o.id=a.preview_of) END"
APP_OF = {
    "app": "SELECT ? AS app_id",
    "deployment": "SELECT app_id FROM deployments WHERE id=?",
    "job": "SELECT app_id FROM cron_runs WHERE id=?",
}


class ClientAccessMixin(Area):
    def visible_apps(self, user) -> list[Any]:
        """As aplicações que a pessoa pode ver, em ordem de nome."""
        cid, only = (user or {}).get("client_id"), (user or {}).get("token_app")
        if only:                        # token que só publica uma aplicação
            return [a for a in self.visible_apps({"client_id": cid}) if a["id"] == only]
        if cid is None:
            return self.db.q("SELECT * FROM apps ORDER BY name")
        return self.db.q(f"SELECT a.* FROM apps a WHERE {OWNER}=? ORDER BY a.name", (cid,))  # nosec B608: OWNER é constante

    def client_guard(self, user, mark, params) -> None:
        """Chamado antes de cada rota. Não faz nada para quem é da equipe."""
        cid = user.get("client_id")
        if cid is None:
            return
        if mark in ("self", "list", "org"):
            return
        if mark == "manager":
            self._own_org(user, manager=True)
            return
        if mark not in APP_OF:
            raise self.Error("esta área é só da equipe que administra a plataforma", 403)
        app_id = self.app_of(mark, params.get("id", ""))
        app = app_id and self.db.one(f"SELECT 1 FROM apps a WHERE a.id=? AND {OWNER}=?", (app_id, cid))  # nosec B608: OWNER é constante
        if not app:
            raise self.Error("não encontrado", 404)       # igual ao que não existe: não revela o que há em outros clientes

    def app_of(self, mark, ref):
        """A aplicação de que o {id} do caminho trata, ou None."""
        row = self.db.one(APP_OF[mark], (int(ref),)) if ref.isascii() and ref.isdigit() else None
        return row and int(row["app_id"])

    def user_client(self, value, role) -> int | None:
        """Valida a organização escolhida para um usuário ou convite. Vazio = pessoa da equipe, sem restrição."""
        if value in ("", None, 0):
            return None
        try:
            cid = int(value)
        except (TypeError, ValueError):
            raise self.Error("organização inválida") from None
        self._client(cid)
        if role == "admin":
            raise self.Error("um administrador enxerga tudo: para ligar a uma organização, use o perfil viewer ou dev")
        return cid

    def client_people(self, cid):
        """Quantas contas e convites em aberto dependem deste cliente."""
        return (self.db.one("SELECT COUNT(*) n FROM users WHERE client_id=?", (cid,))["n"]
                + self.db.one("SELECT COUNT(*) n FROM access_invites WHERE client_id=? AND used_at IS NULL", (cid,))["n"])
