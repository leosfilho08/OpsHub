"""Links de ação nas notificações (aprovar, rejeitar, voltar versão): o link abre uma tela de confirmação DENTRO do painel.
Nada é executado só por abrir o link; quem confirma precisa estar logado e ter permissão para a ação."""
import base64
import hashlib
import hmac
import json
import secrets
import time
from typing import Any

from .area import Area

TTL = 24 * 3600
LABEL = {"approve": "Aprovar deploy", "reject": "Rejeitar", "rollback": "Voltar versão anterior"}
NEEDS = {"approve": "admin", "reject": "admin", "rollback": "dev"}


def _b64(b) -> str:
    return base64.urlsafe_b64encode(b).decode().rstrip("=")


def _unb64(s):
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


class ActionsMixin(Area):
    def _action_secret(self) -> bytes:
        k = self.db.setting("action_secret")
        if not k:
            k = secrets.token_hex(32)
            self.db.set_setting("action_secret", k)
        return k.encode()

    def action_token(self, action, app_id, dep_id, ttl=TTL) -> str:
        body = _b64(json.dumps({"a": action, "app": app_id, "dep": dep_id, "exp": int(time.time()) + ttl, "j": secrets.token_hex(6)}, separators=(",", ":")).encode())
        sig = _b64(hmac.new(self._action_secret(), body.encode(), hashlib.sha256).digest())
        return f"{body}.{sig}"

    def _action_parse(self, token):
        try:
            body, sig = str(token).split(".", 1)
            good = _b64(hmac.new(self._action_secret(), body.encode(), hashlib.sha256).digest())
            if not hmac.compare_digest(sig, good):
                raise ValueError
            d = json.loads(_unb64(body))
        except Exception:  # noqa: BLE001
            raise self.Error("link de ação inválido", 400) from None
        if d["exp"] < time.time():
            raise self.Error("este link expirou (valem 24 h); abra o pipeline no painel", 410)
        if d["a"] not in LABEL:
            raise self.Error("ação desconhecida", 400)
        d["jti"] = d["j"]
        return d

    def notify_actions(self, app_id, dep_id, event) -> list[Any]:
        """Botões que acompanham a notificação (só se a URL pública do painel estiver configurada)."""
        base = self.db.setting("public_url")
        if not base:
            return []
        view = {"label": "Abrir no painel", "url": f"{base}/#/apps/{app_id}/pipelines/{dep_id}"}
        out = []
        if event == "approval":
            out = [{"label": "Aprovar", "url": f"{base}/#/action/{self.action_token('approve', app_id, dep_id)}", "style": "primary"},
                   {"label": "Rejeitar", "url": f"{base}/#/action/{self.action_token('reject', app_id, dep_id)}", "style": "danger"}]
        elif event in ("deploy.success", "health.down", "canary"):
            out = [{"label": "Voltar versão anterior", "url": f"{base}/#/action/{self.action_token('rollback', app_id, dep_id)}", "style": "danger"}]
        return out + [view]

    def action_preview(self, actor, token) -> dict[str, Any]:
        d = self._action_parse(token)
        a = self.db.one("SELECT id,name FROM apps WHERE id=?", (d["app"],))
        dep = self.db.one("SELECT id,commit_sha,commit_msg,status,approval FROM deployments WHERE id=?", (d["dep"],))
        if not a or not dep:
            raise self.Error("aplicação ou pipeline não existe mais", 404)
        used = bool(self.db.one("SELECT 1 FROM used_actions WHERE token_id=?", (d["jti"],)))
        why = None
        if used:
            why = "este link já foi usado"
        elif d["a"] in ("approve", "reject") and dep["approval"] != "pending":
            why = "esta publicação não está mais aguardando aprovação"
        elif self.require_role_ok(actor, NEEDS[d["a"]]) is False:
            why = f"seu perfil não pode executar esta ação (precisa de {NEEDS[d['a']]})"
        info = {"action": d["a"], "label": LABEL[d["a"]], "app": a["name"], "app_id": a["id"], "deployment": dep["id"], "commit": (dep["commit_sha"] or "")[:7], "message": dep["commit_msg"], "can": why is None, "reason": why}
        if d["a"] == "rollback":
            plan = None
            try:
                tgt = self.db.one("SELECT id FROM deployments WHERE app_id=? AND status='success' AND image!='' AND id<? AND trigger NOT IN ('check') ORDER BY id DESC LIMIT 1", (a["id"], dep["id"] if dep["status"] == "success" else 10 ** 12))
                if tgt:
                    plan = self.rollback_plan(a["id"], tgt["id"])
                    info["target"] = tgt["id"]
                    info["checks"] = plan["checks"]
                    if not plan["safe"] and info["can"]:
                        info["can"], info["reason"] = False, "o rollback está bloqueado pelas verificações abaixo"
                else:
                    info["can"], info["reason"] = False, "não há versão anterior para voltar"
            except Exception:  # noqa: BLE001
                pass
        return info

    def require_role_ok(self, actor, role) -> bool:
        from . import security
        return security.ROLES[actor["role"]] >= security.ROLES[role]

    def action_execute(self, actor, token) -> dict[str, Any]:
        info = self.action_preview(actor, token)
        if not info["can"]:
            raise self.Error(info["reason"], 409)
        d = self._action_parse(token)
        self.db.x("INSERT INTO used_actions(token_id,used_at,by) VALUES(?,?,?)", (d["jti"], time.time(), actor["username"]))
        self.db.audit(actor["username"], "acao.por_link", f"{info['app']}#{info['deployment']}", d["a"])
        if d["a"] in ("approve", "reject"):
            self.approve_deployment(actor, d["dep"], d["a"] == "approve")
            return {"ok": True, "message": "Publicação aprovada" if d["a"] == "approve" else "Publicação rejeitada", "app_id": d["app"], "deployment": d["dep"]}
        did = self.start_rollback(actor, d["app"], info.get("target"))
        return {"ok": True, "message": "Rollback iniciado", "app_id": d["app"], "deployment": did}
