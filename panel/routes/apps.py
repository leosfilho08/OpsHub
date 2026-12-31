"""Aplicações: cadastro, deploys, variáveis, versões, jobs, previews e terminal."""
from typing import Any

from . import Picture


def register(route, panel) -> None:
    @route("GET", "/api/apps", "viewer", client="list")
    def apps(ctx) -> list[Any]: return panel.apps.apps_with_faces(ctx.user)

    @route("POST", "/api/apps", "dev")
    def create_app(ctx) -> dict[str, Any]:
        aid = panel.apps.create_app(ctx.user, ctx.body)
        return {"id": aid}

    @route("GET", "/api/tags", "viewer")
    def tags(ctx) -> list[Any]: return panel.apps.known_tags()

    @route("GET", "/api/apps/{id}/duplicate-plan", "dev")
    def duplicate_plan(ctx, id): return panel.apps.duplicate_plan(int(id))

    @route("POST", "/api/apps/{id}/duplicate", "dev")
    def duplicate(ctx, id) -> dict[str, Any]: return panel.apps.duplicate_app(ctx.user, int(id), ctx.body)

    @route("POST", "/api/org/apps", "dev", client="manager")
    def org_app_create(ctx) -> dict[str, Any]: return {"id": panel.orgs.org_app_create(ctx.user, ctx.body)}

    @route("GET", "/api/apps/{id}", "viewer", client="app")
    def app_get(ctx, id) -> dict[Any, Any]: return panel.apps.app_with_face(ctx.user, int(id))

    @route("GET", "/api/apps/{id}/logo", "viewer", client="app")
    def app_logo(ctx, id): return Picture(panel.apps.app_logo(int(id)) or ())

    @route("PUT", "/api/apps/{id}/logo", "dev", client="app")
    def app_logo_put(ctx, id) -> dict[str, Any]: return panel.apps.app_logo_set(ctx.user, int(id), ctx.body.get("data", ""))

    @route("DELETE", "/api/apps/{id}/logo", "dev", client="app")
    def app_logo_delete(ctx, id) -> dict[str, Any]: return panel.apps.app_logo_clear(ctx.user, int(id))

    @route("PATCH", "/api/apps/{id}", "dev", client="app")
    def app_patch(ctx, id) -> dict[str, Any]:
        if ctx.user.get("client_id") is not None:
            panel.orgs.org_app_update(ctx.user, int(id), ctx.body)
        else:
            panel.apps.update_app(ctx.user, int(id), ctx.body)
        return {"ok": True}

    @route("DELETE", "/api/apps/{id}", "admin")
    def app_del(ctx, id) -> dict[str, Any]:
        panel.apps.delete_app(ctx.user, int(id))
        return {"ok": True}

    @route("POST", "/api/apps/{id}/deploy", "dev", client="app")
    def deploy(ctx, id) -> dict[str, Any]:
        body = ctx.body
        return panel.deploys.request_deploy(ctx.user, int(id), direct=bool(body.get("direct")), now=bool(body.get("now")), queue=bool(body.get("queue")))

    @route("POST", "/api/apps/{id}/base-update", "dev", client="app")
    def base_update(ctx, id): return panel.deploys.base_update(ctx.user, int(id))

    @route("DELETE", "/api/apps/{id}/queue", "dev", client="app")
    def queue_cancel(ctx, id): return panel.deploys.queue_cancel(ctx.user, int(id))

    @route("POST", "/api/apps/{id}/queue/now", "dev", client="app")
    def queue_now(ctx, id): return panel.deploys.queue_now(ctx.user, int(id))

    @route("POST", "/api/apps/{id}/rollback", "dev", client="app")
    def rollback(ctx, id) -> dict[str, Any]: return {"deployment": panel.deploys.start_rollback(ctx.user, int(id), ctx.body.get("deployment_id"), bool(ctx.body.get("backup_first")))}

    @route("PUT", "/api/apps/{id}/lan", "admin")
    def app_lan(ctx, id) -> dict[str, Any]: return panel.network.app_lan_save(ctx.user, id, str(ctx.body.get("choice") or ""))

    @route("POST", "/api/apps/{id}/deployments/{did}/cancel", "dev", client="app")
    def deploy_cancel(ctx, id, did) -> dict[str, Any]:
        panel.deploys.deploy_cancel(ctx.user, int(id), int(did))
        return {"ok": True}

    @route("POST", "/api/apps/{id}/restart", "dev", client="app")
    def restart(ctx, id) -> dict[str, Any]:
        panel.deploys.restart_app(ctx.user, int(id))
        return {"ok": True}

    @route("POST", "/api/apps/{id}/stop", "dev", client="app")
    def stop(ctx, id) -> dict[str, Any]:
        panel.apps.stop_app(ctx.user, int(id))
        return {"ok": True}

    @route("POST", "/api/apps/{id}/start", "dev", client="app")
    def start(ctx, id) -> dict[str, Any]:
        panel.apps.start_app(ctx.user, int(id))
        return {"ok": True}

    @route("GET", "/api/apps/{id}/services", "viewer", client="app")
    def services(ctx, id) -> dict[str, Any]: return panel.apps.compose_status(int(id))

    @route("POST", "/api/apps/{id}/scale", "dev")
    def scale(ctx, id) -> dict[str, Any]:
        b = ctx.body
        return {"deployment": panel.deploys.start_scale(ctx.user, int(id), b.get("replicas"), b.get("server_ids"))}

    @route("POST", "/api/deployments/{id}/approve", "admin")
    def approve(ctx, id) -> dict[str, Any]:
        panel.deploys.approve_deployment(ctx.user, int(id), True)
        return {"ok": True}

    @route("POST", "/api/deployments/{id}/reject", "admin")
    def reject(ctx, id) -> dict[str, Any]:
        panel.deploys.approve_deployment(ctx.user, int(id), False)
        return {"ok": True}

    @route("GET", "/api/apps/{id}/summary", "viewer", client="app")
    def app_summary(ctx, id): return panel.system.app_summary(ctx.user, int(id))

    @route("GET", "/api/apps/{id}/deployments", "viewer", client="app")
    def deployments(ctx, id): return panel.deploys.deployments(int(id))

    @route("GET", "/api/deployments/{id}/history", "viewer", client="deployment")
    def dep_commits(ctx, id) -> dict[str, Any]: return panel.deploys.deployment_history(int(id), ctx.user)

    @route("GET", "/api/deployments/{id}", "viewer", client="deployment")
    def dep(ctx, id) -> dict[str, Any]:
        d = panel.deploys.deployment_view(int(id))
        return {**d, "fix": panel.assistant.fix_for(ctx.user, d), "ai_fix": panel.assistant.ai_fix_ready(ctx.user, d), "need": panel.apps.need_for(ctx.user, d)}

    @route("POST", "/api/deployments/{id}/fix", "dev", client="deployment")
    def dep_fix(ctx, id) -> dict[str, Any]: return panel.assistant.fix_apply(ctx.user, int(id))

    @route("POST", "/api/deployments/{id}/ai-fix", "dev")
    def dep_ai_fix(ctx, id) -> dict[str, Any]: return panel.assistant.ai_fix_start(ctx.user, int(id))

    @route("GET", "/api/apps/{id}/changes", "viewer")
    def changes_get(ctx, id) -> dict[str, Any]: return panel.git.changes(int(id))

    @route("POST", "/api/apps/{id}/dependencies", "dev")
    def deps_start(ctx, id): return panel.assistant.deps_start(ctx.user, int(id))

    @route("PUT", "/api/apps/{id}/dependencies", "dev")
    def deps_auto(ctx, id): return panel.assistant.deps_auto(ctx.user, int(id), bool(ctx.body.get("auto")))

    @route("GET", "/api/apps/{id}/env", "viewer", client="app")
    def env_get(ctx, id) -> list[dict[str, Any]]: return panel.apps.get_env(ctx.user, int(id), reveal=ctx.query.get("reveal") == "1")

    @route("PUT", "/api/apps/{id}/env", "dev", client="app")
    def env_put(ctx, id) -> dict[str, Any]:
        panel.apps.set_env(ctx.user, int(id), ctx.body.get("set", []), ctx.body.get("delete", []), ctx.body.get("seen"))
        return {"ok": True}

    @route("GET", "/api/apps/{id}/env/history", "viewer", client="app")
    def env_history(ctx, id): return panel.apps.env_history(ctx.user, int(id))

    @route("GET", "/api/apps/{id}/logs", "dev", client="app")
    def logs(ctx, id) -> dict[str, Any]: return {"logs": panel.machines.app_logs(int(id))}

    @route("PUT", "/api/apps/{id}/domains", "dev")
    def app_domains(ctx, id): return panel.network.set_app_domains(ctx.user, int(id), ctx.body)

    @route("PUT", "/api/apps/{id}/maintenance", "dev", client="app")
    def app_maintenance(ctx, id) -> dict[str, Any]: return panel.network.set_maintenance(ctx.user, int(id), bool(ctx.body.get("on")), ctx.body.get("text"))

    @route("GET", "/api/apps/{id}/visits", "viewer", client="app")
    def app_visits(ctx, id): return panel.network.app_visits(int(id), ctx.query.get("hours"))

    @route("PUT", "/api/apps/{id}/access", "dev")
    def app_access(ctx, id): return panel.network.set_app_password(ctx.user, int(id), ctx.body.get("user"), ctx.body.get("password"))

    @route("GET", "/api/apps/{id}/domain-check", "dev")
    def app_domain_check(ctx, id) -> dict[str, Any]: return panel.git.domain_check(int(id), str(ctx.query.get("domain", "")))

    @route("GET", "/api/apps/{id}/versions", "viewer", client="app")
    def versions_get(ctx, id) -> dict[str, Any]: return panel.deploys.rollback_overview(int(id))

    @route("GET", "/api/apps/{id}/rollback-plan", "viewer", client="app")
    def rb_plan(ctx, id) -> dict[str, Any]: return panel.deploys.rollback_plan(int(id), int(ctx.query.get("deployment", 0)))

    @route("POST", "/api/apps/{id}/commit-deploy", "dev", client="app")
    def commit_deploy(ctx, id) -> dict[str, Any]: return panel.deploys.start_commit(ctx.user, int(id), ctx.body.get("sha"), bool(ctx.body.get("validate_only")), bool(ctx.body.get("now")), bool(ctx.body.get("queue")))

    @route("POST", "/api/apps/{id}/check", "dev", client="app")
    def app_check(ctx, id) -> dict[str, Any]: return {"deployment": panel.deploys.start_deploy(ctx.user["username"], int(id), "check")}

    @route("GET", "/api/apps/{id}/pipeline-code", "viewer")
    def pc_get(ctx, id) -> dict[str, Any]: return panel.deploys.pipeline_code_get(int(id))

    @route("POST", "/api/pipeline-code/check", "viewer")
    def pc_check(ctx) -> dict[str, Any]: return panel.deploys.pipeline_code_check(ctx.body.get("code", ""))

    @route("PUT", "/api/apps/{id}/pipeline-code", "dev")
    def pc_put(ctx, id) -> dict[str, Any]: return panel.deploys.pipeline_code_set(ctx.user, int(id), ctx.body.get("code", ""), ctx.body.get("seen"))

    @route("GET", "/api/pipeline-defaults", "viewer")
    def pd_get(ctx) -> dict[str, Any]: return panel.deploys.pipeline_defaults_view()

    @route("PUT", "/api/pipeline-defaults", "admin")
    def pd_put(ctx) -> dict[str, Any]: return panel.deploys.pipeline_defaults_set(ctx.user, ctx.body)

    @route("POST", "/api/pipeline-defaults/code", "viewer")
    def pd_code(ctx) -> dict[str, Any]: return panel.deploys.pipeline_defaults_code(ctx.body)

    @route("POST", "/api/pipeline-defaults/preview", "admin")
    def pd_preview(ctx) -> dict[str, Any]: return panel.deploys.pipeline_defaults_preview(ctx.user, ctx.body)

    @route("POST", "/api/pipeline-defaults/follow", "admin")
    def pd_follow(ctx) -> dict[str, Any]: return panel.deploys.pipeline_follow_all(ctx.user, ctx.body.get("app_ids"), bool(ctx.body.get("dry_run")))

    @route("GET", "/api/deployments/{id}/diagnosis", "viewer", client="deployment")
    def diag_get(ctx, id) -> dict[str, Any]: return {"diagnosis": panel.assistant.diagnosis_for(int(id))}

    @route("POST", "/api/deployments/{id}/diagnosis", "dev")
    def diag_ai(ctx, id) -> dict[str, Any]: return {"diagnosis": panel.assistant.ai_explain(ctx.user, int(id))}

    @route("GET", "/api/apps/{id}/jobs", "viewer", client="app")
    def jobs_list(ctx, id) -> dict[str, Any]: return panel.testing.job_runs(int(id))

    @route("POST", "/api/apps/{id}/jobs/run", "dev", client="app")
    def jobs_run(ctx, id) -> dict[str, Any]:
        return {"run_id": panel.testing.run_job(int(id), "manual", ctx.user)}

    @route("GET", "/api/jobs/runs/{id}", "viewer", client="job")
    def jobs_log(ctx, id): return panel.testing.job_run_log(int(id))

    @route("POST", "/api/cron/preview", "viewer")
    def cron_prev(ctx) -> dict[str, Any]: return panel.testing.cron_preview(str(ctx.body.get("expr", "")))

    @route("GET", "/api/apps/{id}/tests", "viewer", client="app")
    def tests_list(ctx, id) -> dict[str, Any]: return panel.testing.tests_overview(int(id), ctx.user)

    @route("POST", "/api/apps/{id}/tests", "dev")
    def tests_create(ctx, id) -> dict[str, Any]: return {"id": panel.testing.test_save(ctx.user, int(id), ctx.body)}

    @route("PUT", "/api/apps/{id}/tests/{tid}", "dev")
    def tests_update(ctx, id, tid) -> dict[str, Any]: return {"id": panel.testing.test_save(ctx.user, int(id), ctx.body, int(tid))}

    @route("DELETE", "/api/apps/{id}/tests/{tid}", "dev")
    def tests_delete(ctx, id, tid) -> dict[str, Any]:
        panel.testing.test_remove(ctx.user, int(id), int(tid))
        return {"ok": True}

    @route("POST", "/api/apps/{id}/tests/found", "dev")
    def tests_search(ctx, id) -> dict[str, Any]: return panel.testing.tests_found(ctx.user, int(id), ctx.body)

    @route("POST", "/api/apps/{id}/tests/adopt", "dev")
    def tests_adopt(ctx, id) -> dict[str, Any]: return panel.testing.adopt_tests(ctx.user, int(id))

    @route("POST", "/api/apps/{id}/tests/run", "dev")
    def tests_run_all(ctx, id) -> dict[str, Any]: return panel.testing.start_tests(ctx.user, int(id))

    @route("POST", "/api/apps/{id}/tests/{tid}/run", "dev")
    def tests_run(ctx, id, tid) -> dict[str, Any]: return {"run": panel.testing.start_test(ctx.user["username"], int(id), int(tid))}

    @route("GET", "/api/apps/{id}/test-runs/{rid}", "viewer", client="app")
    def tests_result(ctx, id, rid) -> dict[str, Any]: return panel.testing.test_run_view(int(id), int(rid), ctx.user)

    @route("POST", "/api/apps/{id}/test-runs/{rid}/cancel", "dev")
    def tests_cancel(ctx, id, rid) -> dict[str, Any]:
        panel.testing.test_cancel(ctx.user, int(id), int(rid))
        return {"ok": True}

    @route("GET", "/api/apps/{id}/environments", "viewer", client="app")
    def env_view(ctx, id) -> dict[str, Any]: return panel.apps.environments_view(ctx.user, int(id))

    @route("POST", "/api/apps/{id}/environments/test", "dev")
    def env_test_create(ctx, id) -> dict[str, Any]: return panel.apps.test_env_create(ctx.user, int(id), ctx.body)

    @route("PATCH", "/api/apps/{id}/environments/test", "dev")
    def env_test_update(ctx, id) -> dict[str, Any]: return panel.apps.test_env_update(ctx.user, int(id), ctx.body)

    @route("DELETE", "/api/apps/{id}/environments/test", "admin")
    def env_test_remove(ctx, id) -> dict[str, Any]:
        panel.apps.test_env_remove(ctx.user, int(id))
        return {"ok": True}

    @route("GET", "/api/apps/{id}/promote-plan", "viewer", client="app")
    def promote_plan(ctx, id): return panel.apps.promote_plan(int(id))

    @route("POST", "/api/apps/{id}/promote", "dev", client="app")
    def promote(ctx, id) -> dict[str, Any]:
        body = ctx.body
        return panel.deploys.request_promotion(ctx.user, int(id), backup_first=bool(body.get("backup_first")), now=bool(body.get("now")), queue=bool(body.get("queue")))

    @route("GET", "/api/apps/{id}/previews", "viewer")
    def prev_list(ctx, id) -> dict[str, Any]: return {"settings": panel.apps.preview_settings(int(id)), "previews": panel.apps.previews_list(int(id))}

    @route("PUT", "/api/apps/{id}/previews", "dev")
    def prev_cfg(ctx, id) -> dict[str, Any]: return panel.apps.previews_configure(ctx.user, int(id), ctx.body)

    @route("POST", "/api/apps/{id}/previews/sync", "dev")
    def prev_sync(ctx, id) -> dict[str, Any]: return panel.apps.previews_sync(int(id))

    @route("DELETE", "/api/previews/{id}", "dev")
    def prev_del(ctx, id) -> dict[str, Any]: return panel.apps.previews_remove(ctx.user, int(id))

    @route("GET", "/api/starters", "viewer")
    def stp_list(ctx) -> list[dict[str, Any]]: return panel.apps.starters()

    @route("GET", "/api/starters/{id}/files", "viewer")
    def stp_files(ctx, id): return panel.apps.starter_files(id)

    @route("GET", "/api/starters/{id}/zip", "viewer")
    def stp_zip(ctx, id) -> tuple[Any, str]: return (panel.apps.starter_zip(id), "application/zip")

    @route("POST", "/api/starters/{id}/create", "dev")
    def stp_create(ctx, id) -> dict[str, Any]: return panel.apps.starter_create(ctx.user, id, ctx.body)

    @route("GET", "/api/actions/preview", "viewer")
    def act_prev(ctx) -> dict[str, Any]: return panel.deploys.action_preview(ctx.user, ctx.query.get("token", ""))

    @route("POST", "/api/actions/execute", "viewer")
    def act_exec(ctx) -> dict[str, Any]: return panel.deploys.action_execute(ctx.user, ctx.body.get("token", ""))

    @route("GET", "/api/deployments/{id}/sbom", "viewer")
    def sec_sbom(ctx, id): return panel.security.sbom_get(ctx.user, int(id))

    @route("POST", "/api/apps/{id}/net-check", "dev")
    def app_net_check(ctx, id) -> dict[str, Any]: return panel.assistant.net_check(ctx.user, int(id))

    @route("GET", "/api/templates", "viewer")
    def templates(ctx): return panel.apps.templates()

    @route("GET", "/api/env-groups", "viewer")
    def groups(ctx) -> list[Any]: return panel.apps.env_groups(ctx.user, reveal=ctx.query.get("reveal") == "1")

    @route("POST", "/api/env-groups", "dev")
    def groups_create(ctx) -> dict[str, Any]: return {"id": panel.apps.create_env_group(ctx.user, str(ctx.body.get("name", "")), str(ctx.body.get("description", "")))}

    @route("PUT", "/api/env-groups/{id}", "dev")
    def groups_put(ctx, id) -> dict[str, Any]:
        panel.apps.set_group_vars(ctx.user, int(id), ctx.body.get("vars", []), ctx.body.get("delete", []))
        return {"ok": True}

    @route("DELETE", "/api/env-groups/{id}", "admin")
    def groups_del(ctx, id) -> dict[str, Any]:
        panel.apps.delete_env_group(ctx.user, int(id))
        return {"ok": True}

    @route("POST", "/api/apps/{id}/env-groups/{gid}", "dev")
    def app_group_add(ctx, id, gid) -> dict[str, Any]:
        panel.apps.attach_env_group(ctx.user, int(id), int(gid), True)
        return {"ok": True}

    @route("DELETE", "/api/apps/{id}/env-groups/{gid}", "dev")
    def app_group_del(ctx, id, gid) -> dict[str, Any]:
        panel.apps.attach_env_group(ctx.user, int(id), int(gid), False)
        return {"ok": True}

    @route("GET", "/api/apps/{id}/env-sources", "viewer")
    def env_src(ctx, id) -> dict[Any, Any]: return panel.apps.env_sources(int(id))

    @route("PUT", "/api/apps/{id}/volumes", "dev")
    def vols_put(ctx, id) -> dict[str, Any]:
        panel.apps.set_volumes(ctx.user, int(id), ctx.body.get("volumes", []))
        return {"ok": True}

    @route("GET", "/api/apps/{id}/export", "dev")
    def app_export(ctx, id) -> dict[str, Any]: return panel.apps.export_app(ctx.user, int(id))

    @route("POST", "/api/apps/import", "dev")
    def app_import(ctx) -> dict[str, Any]: return panel.apps.import_app(ctx.user, ctx.body.get("data"), ctx.body.get("repo_url"), ctx.body.get("name"))

    @route("GET", "/api/export", "admin")
    def export_all(ctx): return panel.apps.export_all(ctx.user)

    @route("GET", "/api/terminal", "admin")
    def term_sessions(ctx) -> dict[str, Any]: return panel.machines.terminal_sessions(ctx.user)

    @route("PUT", "/api/terminal", "admin")
    def term_policy(ctx) -> dict[str, Any]: return panel.machines.terminal_policy_set(ctx.user, ctx.body)

    @route("POST", "/api/terminal/sessions/{sid}/kill", "admin")
    def term_kill(ctx, sid) -> dict[str, Any]: return panel.machines.terminal_kill(ctx.user, sid)

    @route("GET", "/api/terminal/sessions/{sid}/text", "admin")
    def term_text(ctx, sid) -> dict[str, Any]: return panel.machines.terminal_recording(ctx.user, sid)

    @route("GET", "/api/terminal/sessions/{sid}/cast", "admin")
    def term_cast(ctx, sid) -> tuple[Any, str]:
        data, name = panel.machines.terminal_cast_file(ctx.user, sid)
        return data, "application/x-asciicast"

    @route("GET", "/api/apps/{id}/terminal", "viewer")
    def term_info(ctx, id) -> dict[str, Any]: return panel.machines.terminal_info(ctx.user, int(id))

    @route("PUT", "/api/apps/{id}/terminal", "admin")
    def term_app(ctx, id) -> dict[str, Any]: return panel.machines.terminal_app_set(ctx.user, int(id), bool(ctx.body.get("enabled")))

    @route("POST", "/api/apps/{id}/terminal/ticket", "admin")
    def term_ticket(ctx, id) -> dict[str, Any]: return panel.machines.terminal_ticket(ctx.user, int(id), ctx.body, ctx.ip)
