"""Variáveis: o que já foi salvo e a aplicação ainda não usa, e quem mudou o quê.

A cada publicação ou reinício o painel guarda o resumo de cada valor que o container recebeu. Comparar com o que está salvo agora diz quais
variáveis ainda não valem, venham elas da aplicação, de um grupo, do opsteira.toml ou de um banco vinculado."""
import hashlib
import json
from typing import Any

from .area import Area

CHANGES = ("env.alterada", "cofre.variaveis_movidas", "grupo_env.vinculado", "grupo_env.desvinculado", "grupo_env.alterado", "banco.vinculado", "banco.desvinculado", "app.reiniciada")
HISTORY = 60
TEAM = "equipe da plataforma"


class EnvChangesMixin(Area):
    def env_marks(self, app_id) -> dict[Any, Any]:
        """{variável: resumo do valor}. Uma referência a um cofre externo conta como está escrita, sem abrir o cofre."""
        return {k: hashlib.sha256(f"{k}\0{v}".encode()).hexdigest()[:16] for k, v in self.effective_env(app_id).items()}

    def env_applied(self, app_id, marks) -> None:
        self.db.x("UPDATE apps SET env_applied=? WHERE id=?", (self.db.seal(json.dumps(marks)), app_id))

    def env_waiting(self, a) -> list[Any]:
        """Nomes das variáveis salvas que o container ainda não recebeu. Tarefa agendada lê as variáveis a cada execução, então nunca espera."""
        if not a["env_applied"] or not a["current_deployment_id"] or a["kind"] == "cron" or a["stopped_at"]:
            return []
        now, then = self.env_marks(a["id"]), json.loads(a["env_applied"])
        return sorted(k for k in {*now, *then} if now.get(k) != then.get(k))

    @staticmethod
    def env_diff(old, new, gone) -> str:
        """O que mudou, em palavras e sem valores: vai para a auditoria e para o histórico da aplicação."""
        parts = (("criou", [k for k in new if k not in old]), ("mudou", [k for k in new if k in old and old[k] != new[k]]), ("removeu", [k for k in gone if k in old]))
        return "; ".join(f"{verb} {', '.join(keys)}" for verb, keys in parts if keys)

    def env_history(self, actor, app_id) -> list[dict[str, Any]]:
        """Quem mudou o quê, do mais novo para o mais antigo. Quem é de uma organização vê o nome só de quem também é dela."""
        a = self.get_app(app_id)
        groups = [g["name"] for g in self.db.q("SELECT g.name FROM app_env_groups x JOIN env_groups g ON g.id=x.group_id WHERE x.app_id=?", (app_id,))]
        marks = ",".join("?" * len(CHANGES))
        rows = self.db.q(f"SELECT ts,user,action,target,detail FROM audit WHERE action IN ({marks}) ORDER BY id DESC LIMIT 4000", CHANGES)  # nosec B608: só interrogações
        mine = [r for r in rows if self._is_about(a, groups, r)][:HISTORY]
        if actor.get("client_id") is not None:
            colleagues = {u["username"] for u in self.db.q("SELECT username FROM users WHERE client_id=?", (actor["client_id"],))}
            mine = [{**r, "user": r["user"] if r["user"] in colleagues else TEAM} for r in mine]
        return [{"at": r["ts"], "user": r["user"], "action": r["action"], "about": self._about(r), "detail": r["detail"] or ""} for r in mine]

    @staticmethod
    def _about(r):
        """O grupo ou o banco de que a linha fala."""
        if r["action"] == "grupo_env.alterado":
            return r["target"]
        name = r["target"].partition("↔")[2]
        return "" if name.isdigit() else name

    @staticmethod
    def _is_about(a, groups, r) -> bool:
        if r["action"] == "env.alterada":
            return r["target"] == str(a["id"])
        if r["action"] == "grupo_env.alterado":
            return r["target"] in groups
        return r["target"].split("↔")[0] in (a["name"], str(a["id"]))
