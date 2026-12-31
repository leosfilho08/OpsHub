"""Busca rápida (Ctrl+K): devolve de uma vez os nomes do que a pessoa pode abrir, e o navegador filtra enquanto ela digita.

Segurança: a lista segue o perfil e a organização de quem pede, igual às telas. De variáveis e de grupos vão só os NOMES, nunca os valores;
o endereço do repositório vai sem credencial (redact_url, em app_view)."""
from typing import Any

from .area import Area
from . import security

DEPLOYS = 200           # os pipelines mais novos; os antigos continuam na página da aplicação


class SearchMixin(Area):
    def search_index(self, user) -> dict[str, Any]:
        """O que está no banco: rápido, porque a janela espera por isto."""
        level = security.ROLES[user["role"]]
        views = self.p.apps.app_views(self.p.orgs.visible_apps(user), user)
        ids = [v["id"] for v in views]
        marks = ",".join("?" * len(ids)) or "NULL"
        keys = {}
        for r in self.db.q(f"SELECT app_id,key FROM envs WHERE app_id IN ({marks}) ORDER BY key", tuple(ids)):  # nosec B608: só interrogações
            keys.setdefault(r["app_id"], []).append(r["key"])
        out = {
            "apps": [{**{k: v[k] for k in ("id", "name", "kind", "state", "repo_url", "branch", "domain", "preview_of", "environment", "test_env", "store_item", "running_pipeline", "tags")},
                      "url": v.get("domain_url") or v["url"], "published": bool(v["current"]), "env": keys.get(v["id"], [])} for v in views],
            "deployments": self.db.q("SELECT d.id,d.app_id,a.name app,d.commit_sha sha,d.commit_msg msg,d.commit_author author,d.status FROM deployments d JOIN apps a ON a.id=d.app_id "
                                     f"WHERE d.app_id IN ({marks}) ORDER BY d.id DESC LIMIT ?", (*ids, DEPLOYS)),  # nosec B608: só interrogações
        }
        if user.get("client_id") is not None:
            return out
        groups = {}
        for r in self.db.q("SELECT group_id,key FROM env_group_vars ORDER BY key"):
            groups.setdefault(r["group_id"], []).append(r["key"])
        out.update(
            databases=self.db.q("SELECT id,name,engine FROM databases ORDER BY name"),
            servers=self.db.q("SELECT id,name,host FROM servers ORDER BY name"),
            groups=[dict(g, env=groups.get(g["id"], [])) for g in self.db.q("SELECT id,name,description FROM env_groups ORDER BY name")],
            tasks=self.db.q("SELECT id,name,description FROM ansible_tasks ORDER BY name"),
        )
        if level >= security.ROLES["dev"]:
            out.update(clients=self.db.q("SELECT id,name FROM clients ORDER BY name"), infra=self.db.q("SELECT id,name FROM infra_workspaces ORDER BY name"))
        if level >= security.ROLES["admin"]:
            out.update(users=self.db.q("SELECT username,email FROM users ORDER BY username"), vaults=self.db.q("SELECT id,name FROM secret_vaults ORDER BY name"),
                       services=self.db.q("SELECT id,name,title,domain FROM services ORDER BY name"))
        return out

    def search_containers(self) -> list[Any]:
        """À parte porque depende do Docker, que pode demorar ou estar desligado."""
        if not self.engine.available()[0]:
            return []
        owners = self.p.machines._owner_map()
        return [{"name": c["name"], "image": c["image"], "state": c["state"], "owner": (owners.get(c["name"]) or {}).get("name", "")} for c in self.engine.list_containers()]

    def search_catalog(self) -> list[Any]:
        """Só o que dá para instalar."""
        return self.db.q("SELECT i.id,i.title,i.category,i.is_db,s.name source FROM catalog_items i JOIN catalog_sources s ON s.id=i.source_id "
                         "WHERE s.enabled=1 AND i.unsupported='' ORDER BY s.builtin DESC, i.title COLLATE NOCASE")
