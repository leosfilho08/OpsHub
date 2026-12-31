"""Política de senhas configurável pelo administrador (tamanho mínimo, símbolo obrigatório, bloqueio de senhas comuns)."""
import json
from typing import Any

from .area import Area
from . import security


class PwPolicyMixin(Area):
    def pw_policy(self):
        try:
            return security.normalize_policy(json.loads(self.db.setting("pw_policy") or "{}"))
        except ValueError:
            return dict(security.POLICY_DEFAULT)

    def pw_policy_set(self, actor, d) -> dict[str, Any]:
        self.require(actor, "admin")
        pol = security.normalize_policy(d)
        self.db.set_setting("pw_policy", json.dumps(pol))
        self.db.audit(actor["username"], "politica_senha.alterada", f"mín {pol['min_length']}", "símbolo" if pol["require_symbol"] else "")
        return {"ok": True, **pol, "note": "Vale para senhas novas; quem já tem senha continua entrando normalmente."}
