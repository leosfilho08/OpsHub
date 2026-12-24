"""Catálogo de aplicações prontas e serviços instalados."""


def register(route, panel):
    @route("GET", "/api/catalog", "viewer")
    def cat_list(ctx): return panel.catalog_search(ctx.query.get("q", ""), ctx.query.get("category", ""), ctx.query.get("db") == "1")

    @route("GET", "/api/catalog/page", "viewer")
    def cat_page(ctx):
        g = ctx.query.get
        n = {k: int(g(k)) if str(g(k) or "").isdigit() else d for k, d in (("offset", 0), ("limit", 60))}
        return panel.catalog_page(g("q", "")[:100], g("source", ""), g("db") == "1", g("blocked") == "1", **n)

    @route("GET", "/api/catalog/settings", "admin")
    def cat_settings(ctx): return panel.catalog_settings(ctx.user)

    @route("PUT", "/api/catalog/settings", "admin")
    def cat_settings_put(ctx): return panel.catalog_settings(ctx.user, ctx.body)

    @route("GET", "/api/catalog/sources", "admin")
    def cat_sources(ctx): return panel.catalog_sources(ctx.user)

    @route("POST", "/api/catalog/sources", "admin")
    def cat_source_add(ctx): return {"id": panel.catalog_source_add(ctx.user, ctx.body)}

    @route("DELETE", "/api/catalog/sources/{id}", "admin")
    def cat_source_del(ctx, id):
        panel.catalog_source_remove(ctx.user, int(id))
        return {"ok": True}

    @route("POST", "/api/catalog/sources/{id}/refresh", "admin")
    def cat_source_refresh(ctx, id): return panel.catalog_refresh(ctx.user, int(id))

    @route("GET", "/api/catalog/items/{id}", "viewer")
    def cat_item(ctx, id): return panel.catalog_item(int(id))

    @route("POST", "/api/catalog/items/{id}/install", "admin")
    def cat_install(ctx, id): return panel.catalog_install(ctx.user, int(id), ctx.body)

    @route("GET", "/api/services", "viewer")
    def svc_list(ctx): return panel.services_list()

    @route("POST", "/api/services/{id}/action", "admin")
    def svc_action(ctx, id): return panel.service_action(ctx.user, int(id), str(ctx.body.get("action", "")))

    @route("GET", "/api/services/{id}/logs", "admin")
    def svc_logs(ctx, id): return panel.service_logs(ctx.user, int(id))

    @route("POST", "/api/services/{id}/reveal", "admin")
    def svc_reveal(ctx, id): return panel.service_reveal(ctx.user, int(id))

    @route("DELETE", "/api/services/{id}", "admin")
    def svc_del(ctx, id):
        panel.service_remove(ctx.user, int(id), delete_data=ctx.query.get("delete_data") == "1")
        return {"ok": True}
