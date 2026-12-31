"""O que já foi instalado pelo Catálogo, seja qual for o tipo.

Um item da loja vira um serviço (um container só), um banco integrado ou uma aplicação Docker Compose (vários serviços). Cada um guarda de
que loja e item veio: `services.source` e `item_key`; `apps.store_item` e `databases.store_item`, no formato `loja/item`."""
from typing import Any

from .area import Area
from .catalogart import logo_url


class CatalogInstalledMixin(Area):
    def installed_from_store(self) -> dict[Any, Any]:
        """{"loja/item": [{kind, id, name, ok}]}, para o Catálogo saber o que já está instalado. `ok` é falso quando a instalação falhou e nada chegou a ficar no ar."""
        out = {}
        for r in self.db.q("SELECT 'service' kind, id, name, source || '/' || item_key item, status<>'error' ok FROM services WHERE COALESCE(item_key,'')<>'' "
                           "UNION ALL SELECT 'app', id, name, store_item, current_deployment_id IS NOT NULL FROM apps WHERE COALESCE(store_item,'')<>'' AND preview_of IS NULL "
                           "UNION ALL SELECT 'database', id, name, store_item, status<>'error' FROM databases WHERE COALESCE(store_item,'')<>'' ORDER BY 3"):
            out.setdefault(r["item"], []).append({"kind": r["kind"], "id": r["id"], "name": r["name"], "ok": bool(r["ok"])})
        return out

    def installed_elsewhere(self, actor) -> list[Any]:
        """Aplicações e bancos que vieram do Catálogo. Os serviços estão em `services_list`, que traz o que só eles têm."""
        items = {f"{r['source']}/{r['key']}": r for r in self.db.q(
            "SELECT i.id,i.key,i.title,i.logo,s.name source FROM catalog_items i JOIN catalog_sources s ON s.id=i.source_id "
            "WHERE s.name || '/' || i.key IN (SELECT store_item FROM apps UNION SELECT store_item FROM databases)")}

        def view(kind, r, **more) -> dict[str, Any]:
            i = items.get(r["store_item"])          # a loja pode ter sido removida: o que foi instalado continua na lista
            return {"kind": kind, "id": r["id"], "name": r["name"], "title": i["title"] if i else r["name"], "logo": logo_url(i["id"], i["logo"]) if i else "", **more}
        apps = [a for a in self.p.orgs.visible_apps(actor) if a["store_item"] and not a["preview_of"]]
        out = [view("app", v, state=v["state"], services=len(v["compose_services"]), url=(v.get("domain_url") or v["url"]) if v["current"] else "") for v in self.p.apps.app_views(apps, actor)]
        for d in self.db.q("SELECT * FROM databases WHERE COALESCE(store_item,'')<>'' ORDER BY name"):
            out.append(view("database", d, engine=d["engine"], state=self.engine.status(d["container"]) if d["status"] != "error" else "error"))
        return sorted(out, key=lambda x: x["title"].lower())
