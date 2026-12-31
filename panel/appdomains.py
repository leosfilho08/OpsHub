"""Os endereços de uma aplicação: o principal, os outros (que abrem o mesmo site ou levam ao principal) e a senha pedida para abrir.

A senha é conferida pelo proxy, antes de o acesso chegar à aplicação. O painel guarda só o resumo dela (bcrypt), cifrado."""
import json
from typing import Any

from . import proxy as proxymod
from .area import Area
from .errors import PanelError

MAX_EXTRA = 20


def extras(a):
    """[{domain, redirect}] dos endereços além do principal."""
    return json.loads(a["extra_domains"] or "[]") if a["domain"] else []


class AppDomainsMixin(Area):
    def domain_owner(self, domain, app_id=0, service_id=0):
        """Quem já usa este endereço, sem contar a aplicação ou o serviço dado."""
        for a in self.db.q("SELECT id,name,domain,extra_domains FROM apps WHERE id<>? AND (domain<>'' OR extra_domains<>'')", (app_id,)):
            if domain == a["domain"] or domain in {x["domain"] for x in json.loads(a["extra_domains"] or "[]")}:
                return a["name"]
        s = self.db.one("SELECT name FROM services WHERE domain=? AND id<>?", (domain, service_id))
        return s["name"] if s else ""

    def app_domains(self, a):
        """[(endereço, "" ou o principal para onde leva)], o principal primeiro."""
        return [(a["domain"], "")] * bool(a["domain"]) + [(x["domain"], a["domain"] if x["redirect"] else "") for x in extras(a)]

    def _checked_domains(self, a, main, others) -> tuple[Any, list[Any]]:
        main, seen, out = str(main or "").strip().lower(), set(), []
        if not isinstance(others, list) or len(others) > MAX_EXTRA:
            raise PanelError(f"no máximo {MAX_EXTRA} endereços além do principal")
        for x in [{"domain": main}, *others]:
            d = str((x or {}).get("domain") or "").strip().lower() if isinstance(x, dict) else ""
            if not d:
                continue
            if not proxymod.valid_domain(d):
                raise PanelError(f"endereço inválido: {d[:80]} (ex.: app.exemplo.com.br)", 400, {"field": "domain"})
            if d in seen:
                raise PanelError(f"{d} está repetido", 400)
            owner = self.domain_owner(d, a["id"])
            if owner:
                raise PanelError(f"{d} já está em uso por {owner}", 409)
            seen.add(d)
            if d != main:
                out.append({"domain": d, "redirect": bool(x.get("redirect"))})
        if out and not main:
            raise PanelError("escreva o domínio principal antes de acrescentar outros", 400, {"field": "domain"})
        return main, out

    def _no_cluster(self, a) -> None:
        if (self.p.machines.placements(a, persist=False)[0] or [{}])[0].get("k8s"):
            raise PanelError("em um cluster Kubernetes, só o domínio principal é configurado pelo painel; o resto fica no Ingress do cluster", 409)

    def set_app_domains(self, actor, app_id, d):
        self.require(actor, "dev")
        a = self.p.apps.get_app(app_id)
        main, others = self._checked_domains(a, d.get("domain"), d.get("others") or [])
        if others:
            self._no_cluster(a)
        self._save_or_undo(a, lambda: (self.p.apps.update_app(actor, app_id, {"domain": main}) if main != a["domain"] else None,
                                       self.db.x("UPDATE apps SET extra_domains=? WHERE id=?", (json.dumps(others) if others else "", app_id))))
        self.db.audit(actor["username"], "app.dominios", a["name"], ", ".join([main, *(x["domain"] + (" (leva ao principal)" if x["redirect"] else "") for x in others)]) if main else "sem domínio")
        return self.app_access(app_id)

    def set_app_password(self, actor, app_id, user, password):
        """Usuário e senha para abrir o site. Usuário vazio tira a senha."""
        self.require(actor, "dev")
        a = self.p.apps.get_app(app_id)
        user, password = str(user or "").strip(), str(password or "")
        if user:
            if not proxymod.ACCESS_USER.match(user):
                raise PanelError("usuário: até 40 letras, números, ponto, hífen e sublinhado", 400, {"field": "user"})
            if not 8 <= len(password.encode()) <= 72 or any(ord(c) < 32 for c in password):
                raise PanelError("a senha precisa ter de 8 a 72 caracteres", 400, {"field": "password"})
            if not a["domain"]:
                raise PanelError("a senha é pedida no endereço da aplicação: cadastre um domínio antes", 409)
            self._no_cluster(a)
        made = self.engine.hash_password(password) if user else ""
        if user and not proxymod.ACCESS_HASH.match(made):
            raise PanelError("não consegui preparar a senha: o servidor precisa alcançar o Docker Hub para baixar o proxy (caddy)", 502)
        self._save_or_undo(a, lambda: self.db.x("UPDATE apps SET access_user=?, access_hash=? WHERE id=?", (user, self.db.seal(made) if made else "", app_id)))
        self.lan_sync()         # com senha, a porta na rede local fecha na hora
        self.db.audit(actor["username"], "app.senha_de_acesso", a["name"], f"pede a senha de {user}" if user else "não pede mais senha")
        return self.app_access(app_id)

    def _save_or_undo(self, a, save) -> None:
        """Se o proxy recusar a mudança, os endereços de antes continuam valendo."""
        save()
        ok, why = self.p.machines.sync_proxy()
        if not ok:
            self.db.x("UPDATE apps SET domain=?, extra_domains=?, access_user=?, access_hash=? WHERE id=?", (a["domain"], a["extra_domains"], a["access_user"], self.db.seal(a["access_hash"]) if a["access_hash"] else "", a["id"]))
            self.p.machines.sync_proxy(force=True)
            raise PanelError(f"o proxy recusou a mudança, então nada mudou: {str(why)[-200:]}", 500)

    def app_access(self, app_id) -> dict[str, Any]:
        a = self.p.apps.get_app(app_id)
        return {"domain": a["domain"], "others": extras(a), "user": a["access_user"]}
