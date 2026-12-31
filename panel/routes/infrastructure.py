"""Servidores, clusters, proxy, Docker e diagrama."""
from typing import Any



def register(route, panel) -> None:
    @route("GET", "/api/servers", "viewer")
    def servers(ctx): return panel.machines.servers()

    @route("POST", "/api/servers", "admin")
    def servers_add(ctx) -> dict[str, Any]:
        b = ctx.body
        return {"id": panel.machines.add_server(ctx.user, str(b.get("name", "")), str(b.get("host", "")), str(b.get("ssh_user", "")), b.get("ssh_port", 22))}

    @route("POST", "/api/servers/{id}/check", "dev")
    def servers_check(ctx, id) -> dict[str, Any]: return panel.machines.check_server(ctx.user, int(id))

    @route("GET", "/api/servers/{id}/page", "dev")
    def servers_page(ctx, id) -> dict[str, Any]: return panel.machines.server_page(ctx.user, int(id))

    @route("PUT", "/api/servers/{id}", "admin")
    def servers_edit(ctx, id) -> dict[str, Any]: return panel.machines.server_edit(ctx.user, int(id), ctx.body)

    @route("DELETE", "/api/servers/{id}", "admin")
    def servers_del(ctx, id) -> dict[str, Any]:
        panel.machines.delete_server(ctx.user, int(id))
        return {"ok": True}

    @route("GET", "/api/proxy", "viewer")
    def proxy_get(ctx) -> dict[str, Any]: return panel.machines.proxy_status()

    @route("PUT", "/api/proxy", "admin")
    def proxy_put(ctx) -> dict[str, Any]:
        b = ctx.body
        return panel.machines.proxy_configure(ctx.user, bool(b.get("enabled")), b.get("http_port", 80), b.get("https_port", 443), str(b.get("email", "")))

    @route("POST", "/api/tunnel/zones", "admin")
    def tunnel_zones(ctx): return panel.network.tunnel_zones(ctx.user, ctx.body.get("token"))

    @route("POST", "/api/tunnel", "admin")
    def tunnel_start(ctx): return panel.network.tunnel_start(ctx.user, ctx.body.get("token"), str(ctx.body.get("zone") or ""))

    @route("DELETE", "/api/tunnel", "admin")
    def tunnel_stop(ctx): return panel.network.tunnel_stop(ctx.user)

    @route("POST", "/api/tunnel/take", "admin")
    def tunnel_take(ctx): return panel.network.tunnel_take(ctx.user, str(ctx.body.get("domain") or ""))

    @route("GET", "/api/network/ports", "viewer")
    def net_ports(ctx) -> dict[str, Any]: return panel.network.ports_overview()

    @route("PUT", "/api/network/expected", "admin")
    def net_expected(ctx) -> dict[str, Any]:
        panel.network.port_expected(ctx.user, ctx.body.get("port"), ctx.body.get("on") is True)
        return {"ok": True}

    @route("GET", "/api/network/settings", "viewer")
    def net_settings(ctx) -> dict[str, Any]: return panel.network.port_settings()

    @route("PUT", "/api/network/settings", "admin")
    def net_settings_put(ctx) -> dict[str, Any]: return panel.network.port_settings_save(ctx.user, ctx.body)

    @route("PUT", "/api/network/lan", "admin")
    def lan_put(ctx) -> dict[str, Any]: return panel.network.lan_save(ctx.user, ctx.body)

    @route("GET", "/api/network/domains", "viewer")
    def net_domains(ctx) -> dict[str, Any]: return panel.network.domains_overview()

    @route("GET", "/api/network/networks", "viewer")
    def net_list(ctx) -> dict[str, Any]: return panel.network.networks_overview()

    @route("POST", "/api/network/networks", "admin")
    def net_create(ctx) -> dict[str, Any]: return panel.network.network_create(ctx.user, ctx.body)

    @route("GET", "/api/network/networks/{name}", "viewer")
    def net_get(ctx, name) -> dict[str, Any]: return panel.network.network_view(name)

    @route("DELETE", "/api/network/networks/{name}", "admin")
    def net_delete(ctx, name) -> dict[str, Any]: return panel.network.network_remove(ctx.user, name)

    @route("POST", "/api/network/networks/{name}/connect", "admin")
    def net_connect(ctx, name) -> dict[str, Any]: return panel.network.network_connect(ctx.user, name, str(ctx.body.get("container", "")), ctx.body.get("force") is True)

    @route("POST", "/api/network/networks/{name}/disconnect", "admin")
    def net_disconnect(ctx, name) -> dict[str, Any]: return panel.network.network_disconnect(ctx.user, name, str(ctx.body.get("container", "")), ctx.body.get("force") is True)

    @route("GET", "/api/build-cache", "dev")
    def build_cache(ctx) -> dict[str, Any]: return panel.monitoring.build_cache_get()

    @route("POST", "/api/build-cache", "admin")
    def build_cache_set(ctx): return panel.monitoring.build_cache_set(ctx.user, ctx.body)

    @route("GET", "/api/image-publish", "dev")
    def image_publish(ctx) -> dict[str, Any]: return panel.deploys.image_publish_get()

    @route("POST", "/api/image-publish", "admin")
    def image_publish_set(ctx): return panel.deploys.image_publish_set(ctx.user, ctx.body)

    @route("GET", "/api/diagram", "viewer")
    def diagram_get(ctx) -> dict[str, Any]: return panel.machines.diagram()

    @route("GET", "/api/docker", "viewer")
    def docker_list(ctx) -> dict[str, Any]: return panel.machines.docker_overview()

    @route("POST", "/api/docker/{name}/action", "dev")
    def docker_act(ctx, name) -> dict[str, Any]: return panel.machines.docker_action(ctx.user, name, str(ctx.body.get("action", "")))

    @route("GET", "/api/docker/{name}/logs", "dev")
    def docker_lg(ctx, name) -> dict[str, Any]: return panel.machines.docker_logs(ctx.user, name, ctx.query.get("tail", 300))

    @route("GET", "/api/docker/{name}/limits", "viewer")
    def docker_lim(ctx, name): return panel.machines.docker_limits(ctx.user, name)

    @route("PUT", "/api/docker/{name}/limits", "admin")
    def docker_lim_put(ctx, name): return panel.machines.docker_update(ctx.user, name, ctx.body)

    @route("POST", "/api/clusters", "admin")
    def cluster_add(ctx) -> dict[str, Any]: return {"id": panel.machines.add_cluster(ctx.user, ctx.body)}

    @route("GET", "/api/dockerhub", "admin")
    def dh_get(ctx) -> dict[str, Any]: return panel.security.dockerhub_info(ctx.user)

    @route("PUT", "/api/dockerhub", "admin")
    def dh_put(ctx) -> dict[str, Any]: return panel.security.dockerhub_set(ctx.user, ctx.body)

    @route("DELETE", "/api/dockerhub/login", "admin")
    def dh_logout(ctx) -> dict[str, Any]: return panel.security.dockerhub_logout(ctx.user)

    @route("POST", "/api/dockerhub/test", "admin")
    def dh_test(ctx) -> dict[str, Any]: return panel.security.dockerhub_test(ctx.user)
