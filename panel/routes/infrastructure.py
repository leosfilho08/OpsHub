"""Servidores, clusters, proxy, Docker e diagrama."""


def register(route, panel):
    @route("GET", "/api/servers", "viewer")
    def servers(ctx): return panel.servers()

    @route("POST", "/api/servers", "admin")
    def servers_add(ctx):
        b = ctx.body or {}
        return {"id": panel.add_server(ctx.user, str(b.get("name", "")), str(b.get("host", "")), str(b.get("ssh_user", "")), b.get("ssh_port", 22))}

    @route("POST", "/api/servers/{id}/check", "dev")
    def servers_check(ctx, id): return panel.check_server(ctx.user, int(id))

    @route("GET", "/api/servers/{id}/page", "dev")
    def servers_page(ctx, id): return panel.server_page(ctx.user, int(id))

    @route("PUT", "/api/servers/{id}", "admin")
    def servers_edit(ctx, id): return panel.server_edit(ctx.user, int(id), ctx.body or {})

    @route("DELETE", "/api/servers/{id}", "admin")
    def servers_del(ctx, id):
        panel.delete_server(ctx.user, int(id))
        return {"ok": True}

    @route("GET", "/api/proxy", "viewer")
    def proxy_get(ctx): return panel.proxy_status()

    @route("PUT", "/api/proxy", "admin")
    def proxy_put(ctx):
        b = ctx.body or {}
        return panel.proxy_configure(ctx.user, bool(b.get("enabled")), b.get("http_port", 80), b.get("https_port", 443), str(b.get("email", "")))

    @route("POST", "/api/tunnel/zones", "admin")
    def tunnel_zones(ctx): return panel.tunnel_zones(ctx.user, ctx.body.get("token"))

    @route("POST", "/api/tunnel", "admin")
    def tunnel_start(ctx): return panel.tunnel_start(ctx.user, ctx.body.get("token"), str(ctx.body.get("zone") or ""))

    @route("DELETE", "/api/tunnel", "admin")
    def tunnel_stop(ctx): return panel.tunnel_stop(ctx.user)

    @route("POST", "/api/tunnel/take", "admin")
    def tunnel_take(ctx): return panel.tunnel_take(ctx.user, str(ctx.body.get("domain") or ""))

    @route("GET", "/api/network/ports", "viewer")
    def net_ports(ctx): return panel.ports_overview()

    @route("PUT", "/api/network/expected", "admin")
    def net_expected(ctx):
        panel.port_expected(ctx.user, ctx.body.get("port"), ctx.body.get("on") is True)
        return {"ok": True}

    @route("GET", "/api/network/settings", "viewer")
    def net_settings(ctx): return panel.port_settings()

    @route("PUT", "/api/network/settings", "admin")
    def net_settings_put(ctx): return panel.port_settings_save(ctx.user, ctx.body or {})

    @route("PUT", "/api/network/lan", "admin")
    def lan_put(ctx): return panel.lan_save(ctx.user, ctx.body)

    @route("GET", "/api/network/domains", "viewer")
    def net_domains(ctx): return panel.domains_overview()

    @route("GET", "/api/network/networks", "viewer")
    def net_list(ctx): return panel.networks_overview()

    @route("POST", "/api/network/networks", "admin")
    def net_create(ctx): return panel.network_create(ctx.user, ctx.body or {})

    @route("GET", "/api/network/networks/{name}", "viewer")
    def net_get(ctx, name): return panel.network_view(name)

    @route("DELETE", "/api/network/networks/{name}", "admin")
    def net_delete(ctx, name): return panel.network_remove(ctx.user, name)

    @route("POST", "/api/network/networks/{name}/connect", "admin")
    def net_connect(ctx, name): return panel.network_connect(ctx.user, name, str(ctx.body.get("container", "")), ctx.body.get("force") is True)

    @route("POST", "/api/network/networks/{name}/disconnect", "admin")
    def net_disconnect(ctx, name): return panel.network_disconnect(ctx.user, name, str(ctx.body.get("container", "")), ctx.body.get("force") is True)

    @route("GET", "/api/build-cache", "dev")
    def build_cache(ctx): return panel.build_cache_get()

    @route("POST", "/api/build-cache", "admin")
    def build_cache_set(ctx): return panel.build_cache_set(ctx.user, ctx.body)

    @route("GET", "/api/image-publish", "dev")
    def image_publish(ctx): return panel.image_publish_get()

    @route("POST", "/api/image-publish", "admin")
    def image_publish_set(ctx): return panel.image_publish_set(ctx.user, ctx.body)

    @route("GET", "/api/diagram", "viewer")
    def diagram_get(ctx): return panel.diagram()

    @route("GET", "/api/docker", "viewer")
    def docker_list(ctx): return panel.docker_overview()

    @route("POST", "/api/docker/{name}/action", "dev")
    def docker_act(ctx, name): return panel.docker_action(ctx.user, name, str(ctx.body.get("action", "")))

    @route("GET", "/api/docker/{name}/logs", "dev")
    def docker_lg(ctx, name): return panel.docker_logs(ctx.user, name, ctx.query.get("tail", 300))

    @route("GET", "/api/docker/{name}/limits", "viewer")
    def docker_lim(ctx, name): return panel.docker_limits(ctx.user, name)

    @route("PUT", "/api/docker/{name}/limits", "admin")
    def docker_lim_put(ctx, name): return panel.docker_update(ctx.user, name, ctx.body)

    @route("POST", "/api/clusters", "admin")
    def cluster_add(ctx): return {"id": panel.add_cluster(ctx.user, ctx.body)}

    @route("GET", "/api/dockerhub", "admin")
    def dh_get(ctx): return panel.dockerhub_info(ctx.user)

    @route("PUT", "/api/dockerhub", "admin")
    def dh_put(ctx): return panel.dockerhub_set(ctx.user, ctx.body)

    @route("DELETE", "/api/dockerhub/login", "admin")
    def dh_logout(ctx): return panel.dockerhub_logout(ctx.user)

    @route("POST", "/api/dockerhub/test", "admin")
    def dh_test(ctx): return panel.dockerhub_test(ctx.user)
