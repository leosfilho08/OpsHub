"""Visão geral, métricas, alertas, saúde e notificações."""

from typing import Any

from ..errors import PanelError


def register(route, panel) -> None:
    @route("GET", "/api/overview", "viewer", client="list")
    def overview(ctx): return panel.system.overview(ctx.user)

    @route("GET", "/api/notifications", "admin")
    def notif_get(ctx) -> dict[str, Any]: return panel.monitoring.notify_settings(ctx.user)

    @route("PUT", "/api/notifications", "admin")
    def notif_put(ctx) -> dict[str, Any]:
        panel.monitoring.notify_configure(ctx.user, ctx.body)
        return {"ok": True}

    @route("POST", "/api/notifications/test", "admin")
    def notif_test(ctx) -> dict[str, Any]:
        return panel.monitoring.notify_test(ctx.user, str(ctx.body.get("channel", "")))

    @route("POST", "/api/notifications/telegram/chats", "admin")
    def notif_telegram_chats(ctx) -> dict[str, Any]: return panel.monitoring.telegram_chats(ctx.user)

    @route("GET", "/api/apps/{id}/usage", "viewer", client="app")
    def app_usage(ctx, id): return panel.monitoring.app_usage(int(id), int(ctx.query.get("days", 7) or 7))

    @route("PUT", "/api/apps/{id}/alert-limits", "dev")
    def app_alert_limits(ctx, id) -> dict[str, Any]:
        panel.monitoring.set_app_alert_limits(ctx.user, int(id), ctx.body)
        return {"ok": True}

    @route("GET", "/api/usage", "viewer")
    def usage_all(ctx) -> dict[str, Any]: return panel.monitoring.usage_overview(int(ctx.query.get("days", 7) or 7))

    @route("GET", "/api/apps/{id}/metrics", "viewer", client="app")
    def metrics(ctx, id): return panel.system.metrics(int(id), float(ctx.query.get("hours", 6)))

    @route("GET", "/healthz")
    def healthz(ctx) -> dict[str, Any]: return {"ok": True}

    @route("GET", "/readyz")
    def readyz(ctx):
        r = panel.access.ready()
        if not r["ready"]:
            raise PanelError("não está pronto", 503, r)
        return r

    @route("GET", "/metrics")
    def prom(ctx) -> tuple[Any, str]:
        tok = ctx.headers.get("Authorization", "")[7:]
        import hmac
        who = None if not tok or hmac.compare_digest(tok.encode(), panel.monitoring.metrics_token().encode()) else panel.access.auth(tok)
        if who and who.get("client_id") is not None:        # as métricas trazem o nome de todas as aplicações
            raise PanelError("esta área é só da equipe que administra a plataforma", 403)
        if not tok or (who is None and not hmac.compare_digest(tok.encode(), panel.monitoring.metrics_token().encode())):
            raise PanelError("não autenticado (use o token de métricas)", 401)
        return (panel.monitoring.prometheus_text(ctx.query.get("names") == "opsteira"), "text/plain; version=0.0.4")

    @route("GET", "/api/monitoring", "viewer")
    def mon(ctx) -> dict[str, Any]: return panel.monitoring.monitoring_overview(min(float(ctx.query.get("hours", 6)), 72))

    @route("GET", "/api/monitoring/visits", "viewer")
    def mon_visits(ctx) -> dict[str, Any]: return panel.network.visits_map(ctx.query.get("days"), ctx.query.get("app"))

    @route("GET", "/api/monitoring/stack", "viewer")
    def mon_stack(ctx): return panel.monitoring.monitoring_stack()

    @route("GET", "/api/monitoring/versions", "admin")
    def mon_versions(ctx) -> dict[str, Any]: return panel.monitoring.monitoring_versions(ctx.user)

    @route("POST", "/api/monitoring/versions", "admin")
    def mon_update(ctx) -> dict[str, Any]: return panel.monitoring.monitoring_update(ctx.user)

    @route("GET", "/api/monitoring/power", "dev")
    def mon_state(ctx) -> dict[str, Any]: return panel.monitoring.monitoring_state(ctx.user)

    @route("POST", "/api/monitoring/power", "admin")
    def mon_on(ctx) -> dict[str, Any]: return panel.monitoring.monitoring_on(ctx.user)

    @route("DELETE", "/api/monitoring/power", "admin")
    def mon_off(ctx) -> dict[str, Any]: return panel.monitoring.monitoring_off(ctx.user)

    @route("GET", "/api/monitoring/grafana-password", "admin")
    def mon_password(ctx) -> dict[str, Any]: return panel.monitoring.grafana_password(ctx.user)

    @route("GET", "/api/logs/search", "dev")
    def logs_search(ctx):
        q = ctx.query
        return panel.machines.logs_search(ctx.user, q.get("q", ""), q.get("hours", 1), q.get("in", ""), q.get("errors") == "1")

    @route("GET", "/api/logs/around", "dev")
    def logs_around(ctx): return panel.machines.logs_around(ctx.user, str(ctx.query.get("container", "")), ctx.query.get("at", ""))

    @route("GET", "/api/heartbeat", "admin")
    def heartbeat_get(ctx) -> dict[str, Any]: return panel.monitoring.heartbeat_view(ctx.user)

    @route("PUT", "/api/heartbeat", "admin")
    def heartbeat_put(ctx) -> dict[str, Any]:
        panel.monitoring.heartbeat_save(ctx.user, ctx.body)
        return {"ok": True}

    @route("DELETE", "/api/heartbeat", "admin")
    def heartbeat_delete(ctx) -> dict[str, Any]:
        panel.monitoring.heartbeat_off(ctx.user)
        return {"ok": True}

    @route("GET", "/api/alerts", "viewer")
    def alerts_get(ctx): return panel.monitoring.alerts()

    @route("PUT", "/api/alerts/thresholds", "admin")
    def alerts_put(ctx) -> dict[str, Any]:
        panel.monitoring.set_thresholds(ctx.user, ctx.body)
        return {"ok": True}

    @route("POST", "/api/alertmanager/webhook")
    def am_hook(ctx) -> dict[str, Any]:
        import hmac
        tok = ctx.headers.get("Authorization", "")[7:]
        if not tok or not hmac.compare_digest(tok, panel.monitoring.metrics_token()):
            raise PanelError("token de métricas inválido", 401)
        return panel.monitoring.alertmanager_webhook(ctx.body)

    @route("GET", "/api/inbox", "viewer", client="list")
    def inbox_list(ctx): return panel.monitoring.inbox_list(ctx.user, ctx.query.get("filter", "all"), ctx.query.get("app") or None, ctx.query.get("q", ""), ctx.query.get("before") or None, ctx.query.get("limit", 40))

    @route("GET", "/api/inbox/count", "viewer", client="list")
    def inbox_count(ctx): return panel.monitoring.inbox_count(ctx.user)

    @route("POST", "/api/inbox/read", "viewer", client="list")
    def inbox_read(ctx): return panel.monitoring.inbox_mark(ctx.user, ctx.body)

    @route("DELETE", "/api/inbox", "admin")
    def inbox_clear(ctx): return panel.monitoring.inbox_clear(ctx.user)
