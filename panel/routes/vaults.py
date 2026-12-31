"""Cofres externos de segredos: conexões, busca de itens e o cofre hospedado pelo painel."""
from typing import Any



def register(route, panel) -> None:
    @route("GET", "/api/vaults", "viewer")
    def vaults(ctx) -> list[Any]: return panel.vaults.vault_list(ctx.user)

    @route("POST", "/api/vaults", "admin")
    def vault_create(ctx): return panel.vaults.vault_create(ctx.user, ctx.body)

    @route("POST", "/api/vaults/install", "admin")
    def vault_install(ctx) -> dict[str, Any]: return panel.vaults.hosted_vault_install(ctx.user, ctx.body)

    @route("PUT", "/api/vaults/{id}", "admin")
    def vault_update(ctx, id): return panel.vaults.vault_update(ctx.user, int(id), ctx.body)

    @route("DELETE", "/api/vaults/{id}", "admin")
    def vault_delete(ctx, id) -> dict[str, Any]:
        panel.vaults.vault_delete(ctx.user, int(id), delete_data=ctx.query.get("delete_data") == "1")
        return {"ok": True}

    @route("POST", "/api/vaults/{id}/check", "admin")
    def vault_check(ctx, id): return panel.vaults.vault_check(ctx.user, int(id))

    @route("GET", "/api/vaults/{id}/items", "dev")
    def vault_items(ctx, id): return panel.vaults.vault_items(ctx.user, int(id), ctx.query.get("q", ""))

    @route("GET", "/api/vaults/{id}/fields", "dev")
    def vault_fields(ctx, id): return panel.vaults.vault_fields(ctx.user, int(id), ctx.query.get("item", ""))

    @route("POST", "/api/vaults/{id}/hosted/{action}", "admin")
    def vault_hosted(ctx, id, action) -> dict[str, Any]: return panel.vaults.hosted_vault_action(ctx.user, int(id), action, ctx.body)

    @route("POST", "/api/apps/{id}/vault/move", "dev")
    def vault_move(ctx, id): return panel.vaults.vault_move(ctx.user, int(id), int(ctx.body.get("vault_id") or 0), ctx.body.get("keys") or [])

    @route("GET", "/api/apps/{id}/vault/check", "dev")
    def vault_refs(ctx, id) -> list[Any]: return panel.vaults.check_vault_refs(ctx.user, int(id))
