"""Política de segurança, verificações e auditoria."""
from typing import Any



def register(route, panel) -> None:
    @route("GET", "/api/security/policy", "admin")
    def policy_get(ctx) -> dict[str, Any]: return panel.access.security_policy()

    @route("PUT", "/api/security/policy", "admin")
    def policy_put(ctx) -> dict[str, Any]: return panel.access.security_policy_set(ctx.user, ctx.body)

    @route("GET", "/api/security/password-policy", "viewer", client="self")
    def pw_policy(ctx): return panel.access.pw_policy()

    @route("POST", "/api/security/password-policy", "admin")
    def pw_policy_set(ctx): return panel.access.pw_policy_set(ctx.user, ctx.body)

    @route("GET", "/api/secops/overview", "viewer")
    def sec_overview(ctx) -> dict[str, Any]: return panel.security.devsecops_overview(ctx.user)

    @route("GET", "/api/secops/policy", "viewer")
    def sec_policy(ctx) -> dict[str, Any]: return panel.security.sec_policy_view()

    @route("PUT", "/api/secops/policy", "admin")
    def sec_policy_put(ctx) -> dict[str, Any]: return panel.security.set_sec_policy_global(ctx.user, ctx.body)

    @route("GET", "/api/apps/{id}/security-policy", "viewer")
    def sec_policy_app(ctx, id) -> dict[str, Any]: return panel.security.sec_policy_view(int(id))

    @route("PUT", "/api/apps/{id}/security-policy", "admin")
    def sec_policy_app_put(ctx, id) -> dict[str, Any]: return panel.security.set_sec_policy_app(ctx.user, int(id), ctx.body)

    @route("GET", "/api/secops/waivers", "viewer")
    def sec_waivers(ctx) -> list[Any]: return panel.security.waivers_list(ctx.user, ctx.query.get("app_id") or None, ctx.query.get("all") == "1")

    @route("POST", "/api/secops/waivers", "admin")
    def sec_waiver_add(ctx): return panel.security.waiver_add(ctx.user, ctx.body)

    @route("DELETE", "/api/secops/waivers/{id}", "admin")
    def sec_waiver_del(ctx, id) -> dict[str, Any]:
        panel.security.waiver_revoke(ctx.user, int(id))
        return {"ok": True}

    @route("GET", "/api/secops/registries", "admin")
    def sec_regs(ctx) -> list[dict[str, Any]]: return panel.security.registries_list(ctx.user)

    @route("POST", "/api/secops/registries", "admin")
    def sec_reg_add(ctx) -> dict[str, Any]: return panel.security.registry_add(ctx.user, ctx.body)

    @route("PATCH", "/api/secops/registries/{id}", "admin")
    def sec_reg_patch(ctx, id) -> dict[str, Any]: return panel.security.registry_update(ctx.user, int(id), ctx.body)

    @route("POST", "/api/secops/registries/{id}/test", "admin")
    def sec_reg_test(ctx, id) -> dict[str, Any]: return panel.security.registry_test(ctx.user, int(id))

    @route("DELETE", "/api/secops/registries/{id}", "admin")
    def sec_reg_del(ctx, id) -> dict[str, Any]:
        panel.security.registry_delete(ctx.user, int(id))
        return {"ok": True}

    @route("GET", "/api/secops/seccomp", "admin")
    def sec_seccomp(ctx) -> list[Any]: return panel.security.seccomp_list(ctx.user)

    @route("PUT", "/api/secops/seccomp/{name}", "admin")
    def sec_seccomp_put(ctx, name) -> dict[str, Any]: return panel.security.seccomp_put(ctx.user, name, ctx.body.get("content", ""))

    @route("DELETE", "/api/secops/seccomp/{name}", "admin")
    def sec_seccomp_del(ctx, name) -> dict[str, Any]:
        panel.security.seccomp_delete(ctx.user, name)
        return {"ok": True}

    @route("GET", "/api/apps/{id}/artifacts", "viewer")
    def sec_artifacts(ctx, id) -> list[Any]: return panel.security.artifacts_list(ctx.user, int(id))

    @route("POST", "/api/apps/{id}/artifacts/verify", "dev")
    def sec_artifact_verify(ctx, id) -> dict[str, Any]: return panel.security.artifact_verify_now(ctx.user, int(id))

    @route("GET", "/api/secops/host", "admin")
    def sec_host(ctx) -> list[Any]: return panel.security.host_posture()

    @route("GET", "/api/secops/runtime", "admin")
    def sec_runtime(ctx) -> list[Any]: return panel.security.runtime_audit(apply_response=False)

    @route("POST", "/api/secops/rotate-master-key", "admin")
    def sec_rotate(ctx) -> dict[str, Any]: return panel.security.rotate_master_key(ctx.user)

    @route("GET", "/api/security", "viewer")
    def sec(ctx) -> dict[str, Any]: return panel.system.security_overview()

    @route("GET", "/api/audit", "admin")
    def audit(ctx) -> list[Any]: return panel.access.audit_page(ctx.query)

    @route("GET", "/api/audit/info", "admin")
    def audit_info(ctx): return panel.access.audit_info()

    @route("GET", "/api/audit/export", "admin")
    def audit_export(ctx): return panel.access.audit_export(ctx.user, ctx.query.get("format") or "csv", ctx.query)

    @route("GET", "/api/audit/retention", "admin")
    def audit_retention(ctx) -> dict[str, Any]: return panel.access.audit_retention_preview(ctx.query.get("days"))

    @route("PUT", "/api/audit/retention", "admin")
    def audit_retention_set(ctx) -> dict[str, Any]: return panel.access.set_audit_retention(ctx.user, ctx.body.get("days"), ctx.body.get("confirm"))

    @route("GET", "/api/checks", "viewer")
    def checks_get(ctx) -> dict[str, Any]: return panel.monitoring.checks_overview() if ctx.query.get("cached") else panel.monitoring.run_checks()

    @route("POST", "/api/checks/run", "dev")
    def checks_run(ctx) -> dict[str, Any]: return panel.monitoring.run_checks()

    @route("POST", "/api/checks/rescan", "dev")
    def checks_rescan(ctx) -> dict[str, Any]: return panel.monitoring.rescan_start(ctx.user)

    @route("PUT", "/api/checks/allowed-ports", "admin")
    def checks_ports(ctx) -> dict[str, Any]:
        panel.monitoring.set_allowed_ports(ctx.user, ctx.body.get("ports", ""))
        return {"ok": True}
