"""Catálogo de aplicações prontas e serviços instalados."""
from typing import Any

from . import Picture


def register(route, panel) -> None:
    @route("GET", "/api/catalog", "viewer")
    def cat_list(ctx) -> list[dict[str, Any]]: return panel.catalog.catalog_search(ctx.query.get("q", ""), ctx.query.get("category", ""), ctx.query.get("db") == "1")

    @route("GET", "/api/catalog/page", "viewer")
    def cat_page(ctx) -> dict[str, Any]:
        g = ctx.query.get
        n = {k: int(g(k)) if str(g(k) or "").isdigit() else d for k, d in (("offset", 0), ("limit", 60))}
        return panel.catalog.catalog_page(g("q", "")[:100], g("source", ""), g("db") == "1", g("blocked") == "1", **n)

    @route("GET", "/api/catalog/installed", "viewer")
    def cat_installed(ctx) -> list[Any]: return panel.catalog.installed_elsewhere(ctx.user)

    @route("GET", "/api/catalog/settings", "admin")
    def cat_settings(ctx) -> dict[str, Any]: return panel.catalog.catalog_settings(ctx.user)

    @route("PUT", "/api/catalog/settings", "admin")
    def cat_settings_put(ctx) -> dict[str, Any]: return panel.catalog.catalog_settings(ctx.user, ctx.body)

    @route("GET", "/api/catalog/sources", "admin")
    def cat_sources(ctx) -> list[dict[str, Any]]: return panel.catalog.catalog_sources(ctx.user)

    @route("POST", "/api/catalog/sources", "admin")
    def cat_source_add(ctx) -> dict[str, Any]: return {"id": panel.catalog.catalog_source_add(ctx.user, ctx.body)}

    @route("DELETE", "/api/catalog/sources/{id}", "admin")
    def cat_source_del(ctx, id) -> dict[str, Any]:
        panel.catalog.catalog_source_remove(ctx.user, int(id))
        return {"ok": True}

    @route("POST", "/api/catalog/sources/{id}/refresh", "admin")
    def cat_source_refresh(ctx, id) -> dict[str, Any]: return panel.catalog.catalog_refresh(ctx.user, int(id))

    @route("GET", "/api/catalog/items/{id}", "viewer")
    def cat_item(ctx, id) -> dict[str, Any]:
        i = panel.catalog.catalog_item(int(id))
        return dict(i, installed=panel.catalog.installed_from_store().get(f"{i['source']}/{i['key']}", []))

    @route("GET", "/api/catalog/logo/{id}", "viewer")
    def cat_logo(ctx, id): return Picture(panel.catalog.catalog_logo(int(id)) or ())

    @route("POST", "/api/catalog/items/{id}/install", "admin")
    def cat_install(ctx, id) -> dict[str, Any]: return panel.catalog.catalog_install(ctx.user, int(id), ctx.body)

    # instalações em segundo plano (é o que a tela usa)
    @route("GET", "/api/catalog/installs", "admin")
    def inst_list(ctx) -> list[dict[str, Any]]: return panel.catalog.installs_list(ctx.user)

    @route("POST", "/api/catalog/installs", "admin")
    def inst_start(ctx) -> dict[str, Any]: return {"id": panel.catalog.install_start(ctx.user, int(ctx.body.get("item_id") or 0), ctx.body)}

    @route("GET", "/api/catalog/installs/{id}", "admin")
    def inst_get(ctx, id) -> dict[str, Any]: return panel.catalog.install_get(ctx.user, int(id))

    @route("POST", "/api/catalog/installs/{id}/cancel", "admin")
    def inst_cancel(ctx, id) -> dict[str, Any]:
        panel.catalog.install_cancel(ctx.user, int(id))
        return {"ok": True}

    @route("POST", "/api/catalog/installs/{id}/retry", "admin")
    def inst_retry(ctx, id) -> dict[str, Any]:
        panel.catalog.install_retry(ctx.user, int(id))
        return {"ok": True}

    @route("DELETE", "/api/catalog/installs/{id}", "admin")
    def inst_dismiss(ctx, id) -> dict[str, Any]:
        panel.catalog.install_dismiss(ctx.user, int(id))
        return {"ok": True}

    @route("GET", "/api/services", "viewer")
    def svc_list(ctx) -> list[Any]: return panel.catalog.services_list()

    @route("GET", "/api/services/on-air", "viewer")
    def svc_on_air(ctx) -> dict[str, Any]: return panel.catalog.services_on_air()

    @route("POST", "/api/services/{id}/action", "admin")
    def svc_action(ctx, id) -> dict[str, Any]: return panel.catalog.service_action(ctx.user, int(id), str(ctx.body.get("action", "")))

    @route("POST", "/api/services/{id}/expose", "admin")
    def svc_expose(ctx, id) -> dict[str, Any]:
        panel.catalog.service_expose(ctx.user, int(id), ctx.body.get("on") is True)
        return {"ok": True}

    @route("POST", "/api/services/{id}/port", "admin")
    def svc_port(ctx, id) -> dict[str, Any]:
        panel.network.service_port(ctx.user, int(id), ctx.body.get("from"), ctx.body.get("to"), str(ctx.body.get("proto") or "tcp"))
        return {"ok": True}

    @route("POST", "/api/services/{id}/domain", "admin")
    def svc_domain(ctx, id) -> dict[str, Any]: return panel.network.service_domain(ctx.user, int(id), ctx.body.get("domain"), ctx.body.get("port"))

    @route("GET", "/api/services/{id}/domain-check", "admin")
    def svc_domain_check(ctx, id) -> dict[str, Any]: return panel.network.service_domain_check(int(id), str(ctx.query.get("domain", "")))

    @route("POST", "/api/services/{id}/move", "admin")
    def svc_move(ctx, id) -> dict[str, Any]: return {"id": panel.catalog.service_move_start(ctx.user, int(id), ctx.body.get("storage_id"))}

    @route("POST", "/api/services/updates", "admin")
    def svc_news(ctx) -> dict[str, Any]: return panel.catalog.services_check_updates(ctx.user)

    @route("POST", "/api/services/{id}/update", "admin")
    def svc_update(ctx, id) -> dict[str, Any]: return {"id": panel.catalog.service_update_start(ctx.user, int(id))}

    @route("GET", "/api/services/{id}/logs", "admin")
    def svc_logs(ctx, id) -> dict[str, Any]: return panel.catalog.service_logs(ctx.user, int(id))

    @route("POST", "/api/services/{id}/reveal", "admin")
    def svc_reveal(ctx, id) -> dict[str, Any]: return panel.catalog.service_reveal(ctx.user, int(id))

    @route("DELETE", "/api/services/{id}", "admin")
    def svc_del(ctx, id) -> dict[str, Any]:
        panel.catalog.service_remove(ctx.user, int(id), delete_data=ctx.query.get("delete_data") == "1")
        return {"ok": True}
