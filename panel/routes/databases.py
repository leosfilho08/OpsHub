"""Bancos de dados, backups e locais de armazenamento."""
from typing import Any

from .. import dbengines


def register(route, panel) -> None:
    @route("GET", "/api/apps/{id}/databases", "viewer")
    def app_dbs(ctx, id) -> list[Any]:
        return panel.db.q("SELECT d.id,d.name,d.engine,ad.env_name FROM app_databases ad JOIN databases d ON d.id=ad.database_id WHERE ad.app_id=?", (int(id),))

    @route("POST", "/api/apps/{id}/databases", "dev")
    def link_db(ctx, id) -> dict[str, Any]:
        panel.data.link_database(ctx.user, int(id), int(ctx.body.get("database_id", 0)), ctx.body.get("env_name"))
        return {"ok": True}

    @route("POST", "/api/apps/{id}/databases/needed", "dev")
    def needed_db(ctx, id) -> dict[str, Any]: return panel.apps.need_solve(ctx.user, int(id), str(ctx.body.get("engine", "")), ctx.body.get("database_id") or None)

    @route("DELETE", "/api/apps/{id}/databases/{dbid}", "dev")
    def unlink_db(ctx, id, dbid) -> dict[str, Any]:
        panel.data.unlink_database(ctx.user, int(id), int(dbid))
        return {"ok": True}

    @route("GET", "/api/databases", "viewer")
    def dbs(ctx) -> list[Any]: return panel.data.databases(ctx.user)

    @route("POST", "/api/databases", "dev")
    def dbs_create(ctx) -> dict[str, Any]: return {"id": panel.data.create_database(ctx.user, str(ctx.body.get("name", "")), str(ctx.body.get("engine", "")), ctx.body.get("storage_id") or None, version=str(ctx.body.get("version") or ""))}

    @route("GET", "/api/databases/versions", "viewer")
    def dbs_versions(ctx): return dbengines.versions_for(panel.engine.no_avx())

    @route("GET", "/api/databases/{id}/page", "viewer")
    def dbs_page(ctx, id) -> dict[str, Any]: return panel.data.database_page(ctx.user, int(id))

    @route("POST", "/api/databases/{id}/rows", "admin")
    def dbs_rows(ctx, id) -> dict[str, Any]: return panel.data.database_rows(ctx.user, int(id), str(ctx.body.get("table", "")), str(ctx.body.get("schema") or ""))

    @route("POST", "/api/databases/{id}/query", "admin")
    def dbs_query(ctx, id) -> dict[str, Any]: return panel.data.database_query(ctx.user, int(id), str(ctx.body.get("query") or ""), str(ctx.body.get("collection") or ""))

    @route("POST", "/api/databases/{id}/password", "admin")
    def dbs_password(ctx, id) -> dict[str, Any]: return panel.data.database_password(ctx.user, int(id), ctx.body.get("restart") is not False)

    @route("POST", "/api/databases/{id}/import", "admin", upload=True)
    def dbs_import(ctx, id) -> dict[str, Any]: return panel.data.database_import(ctx.user, int(id), ctx.file, ctx.query.get("confirm", ""))

    @route("POST", "/api/databases/{id}/backup", "dev")
    def dbs_backup(ctx, id) -> dict[str, Any]:
        r = panel.copies.backup_database(ctx.user, int(id))
        return {"id": r["id"], "file": r["file"], "size": r["size"]}

    @route("GET", "/api/databases/{id}", "viewer")
    def dbs_detail(ctx, id) -> dict[str, Any]: return panel.data.database_detail(ctx.user, int(id))

    @route("PUT", "/api/databases/{id}", "admin")
    def dbs_edit(ctx, id): return panel.data.database_update(ctx.user, int(id), ctx.body)

    @route("POST", "/api/databases/{id}/action", "dev")
    def dbs_action(ctx, id) -> dict[str, Any]: return panel.data.database_action(ctx.user, int(id), str(ctx.body.get("action", "")))

    @route("POST", "/api/databases/{id}/version", "admin")
    def dbs_version(ctx, id) -> dict[str, Any]: return panel.data.database_switch(ctx.user, int(id), str(ctx.body.get("version") or ""))

    @route("GET", "/api/databases/{id}/minute", "dev")
    def dbminute(ctx, id) -> dict[str, Any]: return panel.data.pitr_view(ctx.user, int(id))

    @route("PUT", "/api/databases/{id}/minute", "admin")
    def dbminute_set(ctx, id) -> dict[str, Any]: return panel.data.pitr_set(ctx.user, int(id), ctx.body)

    @route("POST", "/api/databases/{id}/minute", "admin")
    def dbminute_back(ctx, id) -> dict[str, Any]: return panel.data.pitr_back(ctx.user, int(id), ctx.body)

    @route("GET", "/api/databases/{id}/logs", "dev")
    def dbs_logs(ctx, id) -> dict[str, Any]: return panel.data.database_logs(ctx.user, int(id))

    @route("POST", "/api/databases/{id}/reveal", "admin")
    def dbs_reveal(ctx, id) -> dict[str, Any]: return panel.data.database_reveal(ctx.user, int(id))

    @route("DELETE", "/api/databases/{id}", "admin")
    def dbs_del(ctx, id) -> dict[str, Any]:
        panel.data.delete_database(ctx.user, int(id), delete_data=ctx.query.get("delete_data") == "1")
        return {"ok": True}

    @route("GET", "/api/storage", "viewer")
    def storage_list(ctx) -> list[Any]: return panel.machines.storage_locations()

    @route("GET", "/api/storage/discover", "admin")
    def storage_disc(ctx) -> list[Any]: return panel.machines.storage_discover(ctx.user)

    @route("POST", "/api/storage", "admin")
    def storage_add(ctx) -> dict[str, Any]: return {"id": panel.machines.storage_add(ctx.user, ctx.body, ctx.ip)}

    @route("POST", "/api/storage/check", "admin")
    def storage_check(ctx):
        try:
            return panel.machines.storage_check(ctx.user, ctx.body.get("path"))
        except panel.Error as e:
            if e.status != 400:
                raise
            return {"problem": str(e)}       # caminho ainda incompleto ou recusado é resposta normal enquanto a pessoa escreve

    @route("POST", "/api/storage/{id}/folder", "admin")
    def storage_folder(ctx, id) -> dict[str, Any]:
        panel.machines.storage_create_folder(ctx.user, int(id), ctx.body, ctx.ip)
        return {"ok": True}

    @route("DELETE", "/api/storage/{id}", "admin")
    def storage_del(ctx, id) -> dict[str, Any]:
        panel.machines.storage_remove(ctx.user, int(id))
        return {"ok": True}

    @route("GET", "/api/backups", "viewer")
    def backups_list(ctx) -> dict[str, Any]: return {"overview": panel.copies.backup_overview(), "items": panel.copies.backups(ctx.query.get("kind"), int(ctx.query["ref"]) if ctx.query.get("ref") else None, 200)}

    @route("POST", "/api/backups/panel", "admin")
    def backups_panel(ctx): return panel.copies.backup_panel_now(ctx.user)

    @route("PUT", "/api/backups/panel/policy", "admin")
    def backups_panel_pol(ctx) -> dict[str, Any]:
        panel.copies.set_panel_backup_policy(ctx.user, ctx.body.get("every_h"), ctx.body.get("keep"))
        return {"ok": True}

    @route("PUT", "/api/backups/volumes/policy", "admin")
    def backups_volumes_pol(ctx) -> dict[str, Any]:
        panel.copies.set_volume_backup_policy(ctx.user, ctx.body.get("every_h"), ctx.body.get("keep"))
        return {"ok": True}

    @route("POST", "/api/backups/test", "admin")
    def restore_test(ctx) -> dict[str, Any]: return panel.copies.restore_test_now(ctx.user, ctx.body)

    @route("PUT", "/api/backups/test/policy", "admin")
    def restore_test_policy(ctx) -> dict[str, Any]:
        panel.copies.restore_test_policy(ctx.user, ctx.body.get("every_d"))
        return {"ok": True}

    @route("GET", "/api/services/{id}/backup", "admin")
    def service_backup_view(ctx, id): return panel.copies.service_backup_view(ctx.user, int(id))

    @route("PUT", "/api/services/{id}/backup", "admin")
    def service_backup_policy(ctx, id) -> dict[str, Any]:
        panel.copies.service_backup_policy(ctx.user, int(id), ctx.body)
        return {"ok": True}

    @route("POST", "/api/services/{id}/backup", "admin")
    def service_backup_now(ctx, id): return panel.copies.backup_service_now(ctx.user, int(id))

    @route("GET", "/api/offsite", "admin")
    def offsite_get(ctx) -> dict[str, Any]: return panel.copies.offsite_view(ctx.user)

    @route("PUT", "/api/offsite", "admin")
    def offsite_put(ctx) -> dict[str, Any]: return panel.copies.offsite_save(ctx.user, ctx.body)

    @route("DELETE", "/api/offsite", "admin")
    def offsite_del(ctx) -> dict[str, Any]:
        panel.copies.offsite_off(ctx.user)
        return {"ok": True}

    @route("POST", "/api/offsite/send", "admin")
    def offsite_send(ctx) -> dict[str, Any]: return panel.copies.offsite_send_now(ctx.user)

    @route("POST", "/api/offsite/kit", "admin")
    def offsite_kit(ctx): return panel.copies.offsite_kit(ctx.user)

    @route("GET", "/api/offsite/files", "admin")
    def offsite_files(ctx): return panel.copies.offsite_files(ctx.user)

    @route("POST", "/api/offsite/fetch", "admin")
    def offsite_fetch(ctx): return panel.copies.offsite_fetch(ctx.user, str(ctx.body.get("file") or ""))

    @route("GET", "/api/rebuild", "admin")
    def rebuild_get(ctx) -> dict[str, Any]: return panel.copies.rebuild_status(ctx.user)

    @route("POST", "/api/rebuild", "admin")
    def rebuild_post(ctx) -> dict[str, Any]: return panel.copies.rebuild_start(ctx.user)

    @route("PUT", "/api/databases/{id}/backup-policy", "dev")
    def db_policy(ctx, id) -> dict[str, Any]:
        panel.copies.set_backup_policy(ctx.user, int(id), ctx.body.get("every_h"), ctx.body.get("keep"))
        return {"ok": True}

    @route("POST", "/api/apps/{id}/backup-volumes", "dev")
    def app_vol_backup(ctx, id) -> dict[str, Any]: return {"items": panel.copies.backup_volumes(ctx.user, int(id))}

    @route("GET", "/api/backups/{id}/download", "admin")
    def backup_dl(ctx, id) -> tuple[Any, str]:
        path, r = panel.copies.backup_file(ctx.user, int(id))
        return (path.read_bytes(), "application/octet-stream")

    @route("POST", "/api/backups/{id}/restore", "admin")
    def backup_restore(ctx, id) -> dict[str, Any]:
        body = ctx.body
        return panel.copies.restore_backup(ctx.user, int(id), str(body.get("confirm", "")), int(body.get("target") or 0))

    @route("DELETE", "/api/backups/{id}", "admin")
    def backup_del(ctx, id) -> dict[str, Any]:
        panel.copies.delete_backup(ctx.user, int(id))
        return {"ok": True}
