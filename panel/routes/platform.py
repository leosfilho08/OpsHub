"""Configurações da plataforma, marca, atualização, IA, diagnóstico e clientes."""
import re
from typing import Any

from ..errors import PanelError


def register(route, panel) -> None:
    @route("GET", "/api/update", "admin")
    def update_status(ctx): return panel.system.update_status(ctx.user)

    @route("PUT", "/api/update/channel", "admin")
    def update_channel(ctx): return panel.system.update_channel_set(ctx.user, ctx.body)

    @route("POST", "/api/update/check", "admin")
    def update_check(ctx): return panel.system.update_check(ctx.user)

    @route("POST", "/api/update/apply", "admin")
    def update_apply(ctx): return panel.system.update_apply(ctx.user, ctx.body)

    @route("POST", "/api/update/rollback", "admin")
    def update_rollback(ctx): return panel.system.update_rollback(ctx.user, ctx.body)

    @route("GET", "/api/search", "viewer", client="list")
    def search_all(ctx) -> dict[str, Any]: return panel.system.search_index(ctx.user)

    @route("GET", "/api/search/containers", "viewer")
    def search_containers(ctx): return panel.system.search_containers()

    @route("GET", "/api/search/catalog", "admin")
    def search_catalog(ctx): return panel.system.search_catalog()

    @route("GET", "/api/doctor", "dev")
    def doctor(ctx): return panel.system.doctor(fresh=bool(ctx.query.get("fresh")))

    @route("GET", "/api/doctor/tools", "admin")
    def tools_status(ctx): return panel.system.tools_status(ctx.user)

    @route("POST", "/api/doctor/tools", "admin")
    def tools_start(ctx): return panel.system.tools_start(ctx.user, ctx.body.get("names"))

    @route("GET", "/api/about", "viewer", client="self")
    def about(ctx): return panel.system.about(ctx.user)

    @route("GET", "/api/onboarding", "viewer", client="self")
    def onboarding(ctx): return panel.system.onboarding(ctx.user)

    @route("POST", "/api/onboarding/seen", "viewer", client="self")
    def onboarding_seen(ctx): return panel.system.onboarding_seen(ctx.user)

    @route("POST", "/api/repo/inspect", "dev", client="manager")
    def repo_inspect(ctx): return panel.system.repo_inspect(ctx.user, ctx.body)

    @route("POST", "/api/projects", "dev")
    def project_create(ctx): return panel.apps.project_create(ctx.user, ctx.body)

    @route("POST", "/api/onboarding/dismiss", "admin")
    def onboarding_dismiss(ctx): return panel.system.onboarding_dismiss(ctx.user)

    @route("GET", "/api/readiness", "viewer")
    def readiness(ctx): return panel.access.readiness()

    @route("GET", "/api/clients", "dev")
    def cl_list(ctx) -> list[dict[str, Any]]: return panel.orgs.clients(ctx.user)

    @route("POST", "/api/clients", "admin")
    def cl_new(ctx) -> dict[str, Any]: return panel.orgs.client_create(ctx.user, ctx.body)

    @route("PUT", "/api/clients/{id}", "admin")
    def cl_put(ctx, id) -> dict[str, Any]: return panel.orgs.client_update(ctx.user, int(id), ctx.body)

    @route("DELETE", "/api/clients/{id}", "admin")
    def cl_del(ctx, id) -> dict[str, Any]: return panel.orgs.client_delete(ctx.user, int(id))

    @route("POST", "/api/clients/{id}/rotate", "admin")
    def cl_rot(ctx, id) -> dict[str, Any]: return panel.orgs.client_rotate_token(ctx.user, int(id))

    @route("GET", "/api/clients/{id}/network", "admin")
    def cl_net(ctx, id) -> dict[str, Any]: return panel.network.org_network_plan(int(id))

    @route("PUT", "/api/clients/{id}/network", "admin")
    def cl_net_set(ctx, id) -> dict[str, Any]: return panel.network.org_separate(ctx.user, int(id), bool(ctx.body.get("separated")), bool(ctx.body.get("force")))

    @route("POST", "/api/clients/{id}/members", "admin")
    def cl_member_add(ctx, id) -> dict[str, Any]: return panel.orgs.member_add(ctx.user, int(id), ctx.body)

    @route("PATCH", "/api/clients/{id}/members/{name}", "admin")
    def cl_member_set(ctx, id, name) -> list[Any]: return panel.orgs.member_update(ctx.user, int(id), name, ctx.body)

    @route("POST", "/api/clients/{id}/members/{name}/link", "admin")
    def cl_member_link(ctx, id, name) -> dict[Any, Any]: return panel.orgs.member_link(ctx.user, int(id), name)

    # a própria organização: o id vem sempre da sessão
    @route("GET", "/api/org", "viewer", client="org")
    def org_home(ctx): return panel.orgs.org_home(ctx.user)

    @route("POST", "/api/org/members", "dev", client="manager")
    def org_member_add(ctx) -> dict[str, Any]: return panel.orgs.member_add(ctx.user, ctx.user["client_id"], ctx.body)

    @route("PATCH", "/api/org/members/{name}", "dev", client="manager")
    def org_member_set(ctx, name) -> list[Any]: return panel.orgs.member_update(ctx.user, ctx.user["client_id"], name, ctx.body)

    @route("POST", "/api/org/members/{name}/link", "dev", client="manager")
    def org_member_link(ctx, name) -> dict[Any, Any]: return panel.orgs.member_link(ctx.user, ctx.user["client_id"], name)

    @route("GET", "/api/clients/{id}/usage", "dev")
    def cl_usage(ctx, id) -> dict[str, Any]:
        q = ctx.query
        return panel.orgs.usage_report(ctx.user, int(id), q.get("start"), q.get("end"))

    @route("GET", "/api/clients/{id}/usage.csv", "dev")
    def cl_usage_csv(ctx, id) -> tuple[Any, str]:
        q = ctx.query
        return (panel.orgs.usage_csv(ctx.user, int(id), q.get("start"), q.get("end")), "text/csv")

    @route("GET", "/api/clients/{id}/notices", "viewer")
    def notices(ctx, id) -> list[Any]: return panel.orgs.status_notices(ctx.user, int(id))

    @route("POST", "/api/clients/{id}/notices", "admin")
    def notice_add(ctx, id) -> dict[str, Any]: return panel.orgs.notice_save(ctx.user, int(id), ctx.body)

    @route("PUT", "/api/clients/{id}/notices/{nid}", "admin")
    def notice_put(ctx, id, nid) -> dict[str, Any]: return panel.orgs.notice_save(ctx.user, int(id), ctx.body, int(nid))

    @route("DELETE", "/api/clients/{id}/notices/{nid}", "admin")
    def notice_del(ctx, id, nid) -> dict[str, Any]: return panel.orgs.notice_end(ctx.user, int(id), int(nid))

    @route("GET", "/api/public/status/{key}")
    def pub_status(ctx, key) -> dict[str, Any]: return panel.orgs.public_status(key)

    @route("GET", "/api/ai", "admin")
    def ai_get(ctx) -> dict[str, Any]: return panel.assistant.ai_settings(ctx.user)

    @route("PUT", "/api/ai", "admin")
    def ai_put(ctx): return panel.assistant.ai_configure(ctx.user, ctx.body)

    @route("POST", "/api/ai/test", "admin")
    def ai_test(ctx): return panel.assistant.ai_connect(ctx.user, ctx.body) if ctx.body.get("provider") else panel.assistant.ai_test(ctx.user)

    @route("PUT", "/api/ai/use", "admin")
    def ai_use(ctx): return panel.assistant.ai_use(ctx.user, ctx.body)

    @route("PUT", "/api/ai/providers/{id}", "admin")
    def ai_provider_put(ctx, id) -> dict[str, Any]: return panel.assistant.ai_save(ctx.user, id, ctx.body)

    @route("DELETE", "/api/ai/providers/{id}/key", "admin")
    def ai_provider_del(ctx, id) -> dict[str, Any]: return panel.assistant.ai_remove_key(ctx.user, id)

    @route("POST", "/api/ai/providers/{id}/test", "admin")
    def ai_provider_test(ctx, id) -> dict[str, Any]: return panel.assistant.ai_test_provider(ctx.user, id, ctx.body)

    @route("GET", "/api/settings", "viewer")
    def settings_get(ctx) -> dict[Any, Any]:
        d = {k: panel.db.setting(k) for k in ("grafana_url", "prometheus_url", "alertmanager_url", "github_org")}
        lan = panel.network.lan_view()
        d["lan"] = {"ip": lan["ip"], "grafana": lan["grafana"]} if lan["url"] else None
        d["engine"] = dict(zip(("ok", "version"), panel.engine.available()))
        return d

    @route("PUT", "/api/settings", "admin")
    def settings_put(ctx) -> dict[str, Any]:
        for k in ("grafana_url", "prometheus_url", "alertmanager_url", "github_org"):
            if k in ctx.body:
                v = str(ctx.body[k]).strip()
                if v and not re.match(r"^https?://", v):
                    raise PanelError(f"{k}: use http:// ou https://")
                panel.db.set_setting(k, v)
        panel.db.audit(ctx.user["username"], "config.alterada", "", ",".join(ctx.body))
        return {"ok": True}

    @route("GET", "/api/clock", "viewer")
    def clock_get(ctx) -> dict[str, Any]: return panel.testing.clock()

    @route("PUT", "/api/clock", "admin")
    def clock_put(ctx) -> dict[str, Any]: return panel.testing.set_timezone(ctx.user, ctx.body.get("timezone"))

    @route("GET", "/api/brand")
    def brand_get(ctx) -> dict[str, Any]: return panel.access.brand()

    @route("PUT", "/api/brand", "admin")
    def brand_put(ctx) -> dict[str, Any]: return panel.access.brand_set(ctx.user, ctx.body)

    @route("PUT", "/api/brand/logo", "admin")
    def brand_logo_put(ctx) -> dict[str, Any]: return panel.access.brand_logo_set(ctx.user, ctx.body.get("data", ""), str(ctx.body.get("filename", "")))

    @route("DELETE", "/api/brand/logo", "admin")
    def brand_logo_del(ctx) -> dict[str, Any]: return panel.access.brand_logo_clear(ctx.user)

    @route("POST", "/api/brand/reset", "admin")
    def brand_reset(ctx): return panel.access.brand_reset(ctx.user)
