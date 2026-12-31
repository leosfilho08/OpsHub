"""Ansible, infraestrutura como código e migração para a AWS."""
from typing import Any



def register(route, panel) -> None:
    @route("GET", "/api/infra", "dev")
    def infra_l(ctx) -> dict[str, Any]: return {"status": panel.cloud.infra_status(), "workspaces": panel.cloud.infra_list(ctx.user), "available": panel.cloud.infra_discover(ctx.user)}

    @route("POST", "/api/infra", "admin")
    def infra_c(ctx) -> dict[str, Any]: return panel.cloud.infra_create(ctx.user, ctx.body)

    @route("GET", "/api/infra/{id}", "dev")
    def infra_g(ctx, id) -> dict[str, Any]: return panel.cloud.infra_view(int(id))

    @route("DELETE", "/api/infra/{id}", "admin")
    def infra_d(ctx, id) -> dict[str, Any]: return panel.cloud.infra_delete(ctx.user, int(id))

    @route("PUT", "/api/infra/{id}/vars", "admin")
    def infra_v(ctx, id) -> dict[str, Any]: return panel.cloud.infra_set_vars(ctx.user, int(id), ctx.body)

    @route("POST", "/api/infra/{id}/action", "dev")
    def infra_a(ctx, id) -> dict[str, Any]:
        b = ctx.body
        return panel.cloud.infra_action(ctx.user, int(id), str(b.get("action", "")), b)

    @route("GET", "/api/infra/{id}/runs", "dev")
    def infra_r(ctx, id) -> list[dict[Any, Any] | None]: return panel.cloud.infra_runs(ctx.user, int(id))

    @route("GET", "/api/infra/runs/{id}", "dev")
    def infra_run(ctx, id): return panel.cloud.infra_run(ctx.user, int(id))

    @route("GET", "/api/infra/{id}/file", "dev")
    def infra_f(ctx, id) -> dict[str, Any]:
        return panel.cloud.infra_file(ctx.user, int(id), ctx.query.get("name", ""))

    @route("GET", "/api/infra/{id}/resources", "dev")
    def infra_res(ctx, id) -> dict[str, Any]: return panel.cloud.infra_resources(ctx.user, int(id))

    @route("GET", "/api/ansible", "viewer")
    def ans_get(ctx) -> dict[str, Any]: return panel.ansible.ansible_overview()

    @route("POST", "/api/ansible/runs", "dev")
    def ans_post(ctx) -> dict[str, Any]: return panel.ansible.ansible_report(ctx.user, ctx.body)

    @route("GET", "/api/ansible/config", "viewer")
    def anc_get(ctx) -> dict[str, Any]: return panel.ansible.ansible_config(ctx.user)

    @route("PUT", "/api/ansible/config", "admin")
    def anc_put(ctx) -> dict[str, Any]: return panel.ansible.ansible_save_config(ctx.user, ctx.body)

    @route("POST", "/api/ansible/config/validate", "viewer")
    def anc_validate(ctx) -> dict[str, Any]: return panel.ansible.ansible_validate(ctx.user, ctx.body)

    @route("POST", "/api/ansible/config/preset", "admin")
    def anc_preset(ctx) -> dict[str, Any]: return panel.ansible.ansible_apply_preset(ctx.user, ctx.body)

    @route("GET", "/api/ansible/preview", "viewer")
    def anc_preview(ctx) -> dict[str, Any]: return panel.ansible.ansible_preview(ctx.user)

    @route("GET", "/api/ansible/versions", "viewer")
    def anc_versions(ctx) -> list[Any]: return panel.ansible.ansible_versions(ctx.user)

    @route("POST", "/api/ansible/versions/{id}/restore", "admin")
    def anc_restore(ctx, id) -> dict[str, Any]: return panel.ansible.ansible_restore_version(ctx.user, int(id))

    @route("POST", "/api/ansible/import-servers", "admin")
    def anc_import(ctx) -> dict[str, Any]: return panel.ansible.ansible_import_servers(ctx.user)

    @route("PUT", "/api/ansible/secrets", "admin")
    def anc_secrets(ctx) -> dict[str, Any]: return panel.ansible.ansible_set_secrets(ctx.user, ctx.body)

    @route("POST", "/api/ansible/secrets/generate", "admin")
    def anc_gen(ctx) -> dict[str, Any]: return panel.ansible.ansible_generate_secret(ctx.user, ctx.body)

    @route("GET", "/api/ansible/secrets/{key}", "admin")
    def anc_reveal(ctx, key) -> dict[str, Any]: return panel.ansible.ansible_reveal_secret(ctx.user, key)

    @route("POST", "/api/ansible/start", "dev")
    def anc_start(ctx) -> dict[str, Any]: return panel.ansible.ansible_start(ctx.user, ctx.body)

    @route("GET", "/api/ansible/jobs", "viewer")
    def anc_jobs(ctx) -> dict[str, Any]: return panel.ansible.ansible_jobs(ctx.user)

    @route("GET", "/api/ansible/jobs/{id}", "viewer")
    def anc_job(ctx, id) -> dict[str, Any]: return panel.ansible.ansible_jobs(ctx.user, int(id), int(ctx.query.get("offset", 0) or 0))

    @route("POST", "/api/ansible/jobs/{id}/cancel", "dev")
    def anc_cancel(ctx, id) -> dict[str, Any]: return panel.ansible.ansible_cancel(ctx.user, int(id))

    @route("GET", "/api/ansible/repos", "viewer")
    def anr_list(ctx) -> list[Any]: return panel.ansible.ansible_repos(ctx.user)

    @route("POST", "/api/ansible/repos", "admin")
    def anr_add(ctx) -> dict[str, Any]: return panel.ansible.ansible_repo_add(ctx.user, ctx.body)

    @route("PUT", "/api/ansible/repos/{id}", "admin")
    def anr_put(ctx, id) -> dict[str, Any]: return panel.ansible.ansible_repo_update(ctx.user, int(id), ctx.body)

    @route("DELETE", "/api/ansible/repos/{id}", "admin")
    def anr_del(ctx, id) -> dict[str, Any]: return panel.ansible.ansible_repo_delete(ctx.user, int(id))

    @route("GET", "/api/ansible/repos/{id}/news", "admin")
    def anr_news(ctx, id) -> dict[str, Any]: return panel.ansible.ansible_repo_news(ctx.user, int(id))

    @route("POST", "/api/ansible/repos/{id}/sync", "admin")
    def anr_sync(ctx, id) -> dict[str, Any]: return panel.ansible.ansible_repo_sync(ctx.user, int(id), ctx.body)

    @route("GET", "/api/ansible/repos/{id}/file", "dev")
    def anr_file(ctx, id) -> dict[str, Any]: return panel.ansible.ansible_file(ctx.user, int(id), ctx.query.get("path", ""))

    @route("PUT", "/api/ansible/repos/{id}/file", "admin")
    def anr_file_put(ctx, id) -> dict[str, Any]: return panel.ansible.ansible_file_save(ctx.user, int(id), ctx.body)

    @route("DELETE", "/api/ansible/repos/{id}/file", "admin")
    def anr_file_del(ctx, id) -> dict[str, Any]: return panel.ansible.ansible_file_delete(ctx.user, int(id), ctx.query.get("path", ""), ctx.query.get("seen", ""))

    @route("POST", "/api/ansible/check", "dev")
    def anr_check(ctx) -> dict[str, Any]: return panel.ansible.ansible_file_check(ctx.user, ctx.body)

    @route("GET", "/api/ansible/tasks", "viewer")
    def ant_list(ctx) -> dict[str, Any]: return panel.ansible.ansible_tasks(ctx.user)

    @route("POST", "/api/ansible/tasks", "admin")
    def ant_add(ctx) -> dict[str, Any]: return panel.ansible.ansible_task_save(ctx.user, None, ctx.body)

    @route("PUT", "/api/ansible/tasks/{id}", "admin")
    def ant_put(ctx, id) -> dict[str, Any]: return panel.ansible.ansible_task_save(ctx.user, int(id), ctx.body)

    @route("DELETE", "/api/ansible/tasks/{id}", "admin")
    def ant_del(ctx, id) -> dict[str, Any]: return panel.ansible.ansible_task_delete(ctx.user, int(id))

    @route("POST", "/api/ansible/tasks/{id}/run", "dev")
    def ant_run(ctx, id) -> dict[str, Any]: return panel.ansible.ansible_task_run(ctx.user, int(id))

    @route("POST", "/api/ansible/tasks/{id}/schedule", "admin")
    def ant_sched(ctx, id) -> dict[str, Any]: return panel.ansible.ansible_task_schedule(ctx.user, int(id), ctx.body.get("on") is True)

    @route("GET", "/api/migration", "admin")
    def mig_overview(ctx) -> dict[str, Any]: return {"settings": panel.cloud.migration_settings(), "runs": panel.cloud.migration_runs(ctx.user)}

    @route("PUT", "/api/migration/settings", "admin")
    def mig_settings(ctx) -> dict[str, Any]: return panel.cloud.migration_settings_set(ctx.user, ctx.body)

    @route("POST", "/api/migration/probe", "admin")
    def mig_probe(ctx) -> dict[str, Any]: return panel.cloud.migration_probe(ctx.user)

    @route("GET", "/api/migration/inventory", "admin")
    def mig_inv(ctx) -> dict[str, Any]: return panel.cloud.migration_inventory(ctx.user)

    @route("GET", "/api/migration/estimate", "admin")
    def mig_estimate(ctx) -> dict[str, Any]: return panel.cloud.migration_estimate(ctx.user)

    @route("POST", "/api/migration/plans", "admin")
    def mig_plan(ctx) -> dict[str, Any]: return panel.cloud.migration_plan(ctx.user, ctx.body)

    @route("GET", "/api/migration/runs/{id}", "admin")
    def mig_view(ctx, id) -> dict[str, Any]: return panel.cloud.migration_view(int(id))

    @route("POST", "/api/migration/runs/{id}/execute", "admin")
    def mig_exec(ctx, id) -> dict[str, Any]: return panel.cloud.migration_execute(ctx.user, int(id), bool(ctx.body.get("dry_run")))

    @route("POST", "/api/migration/runs/{id}/verify", "admin")
    def mig_verify(ctx, id) -> dict[str, Any]: return panel.cloud.migration_verify(ctx.user, int(id))

    @route("POST", "/api/migration/runs/{id}/cutover", "admin")
    def mig_cutover(ctx, id) -> dict[str, Any]: return panel.cloud.migration_cutover(ctx.user, int(id), bool(ctx.body.get("fail")))

    @route("POST", "/api/migration/runs/{id}/rollback", "admin")
    def mig_rollback(ctx, id) -> dict[str, Any]: return panel.cloud.migration_rollback(ctx.user, int(id))

    @route("DELETE", "/api/migration/runs/{id}", "admin")
    def mig_del(ctx, id) -> dict[str, Any]: return panel.cloud.migration_delete(ctx.user, int(id))

    @route("GET", "/api/migration/runs/{id}/report", "admin")
    def mig_report(ctx, id) -> tuple[Any, str]: return panel.cloud.migration_report(ctx.user, int(id)), "text/markdown"
