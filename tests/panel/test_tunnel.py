"""Publicar a partir de casa: o túnel da Cloudflare, contra uma Cloudflare de mentira que guarda registros e túneis."""
import json
import re

import pytest

from panel import proxy as proxymod

from helpers import deploy, new_app


class FakeCloudflare:
    def __init__(self):
        self.records, self.tunnels, self.calls, self.status, self.down, self.n = {}, {}, [], "healthy", False, 0

    def __call__(self, method, url, headers, body, timeout=15):
        path = url.split("/client/v4")[1]
        self.calls.append((method, path))
        if self.down:
            return 0, "sem rede", {}
        if headers["Authorization"] != "Bearer chave-boa":
            return 403, json.dumps({"success": False, "errors": [{"message": "Authentication error"}]}), {}
        code, result = self.answer(method, path, json.loads(body) if body else None)
        return code, json.dumps({"success": code < 300, "errors": [] if code < 300 else [{"message": "não existe"}], "result": result}), {}

    def answer(self, method, path, b):
        if path.startswith("/zones?"):
            return 200, [{"id": "z1", "name": "minhacasa.com.br", "account": {"id": "conta"}}, {"id": "z2", "name": "outra.com", "account": {"id": "alheia"}}]
        if m := re.match(r"/zones/(\w+)/dns_records(?:\?name=(.+)|/(\w+))?$", path):
            if m[2]:
                return 200, [r for r in self.records.values() if r["name"] == m[2]]
            if method == "DELETE":
                return 200, self.records.pop(m[3])
            self.n += 1
            rid = m[3] or f"r{self.n}"
            self.records[rid] = {**b, "id": rid}
            return 200, self.records[rid]
        if m := re.match(r"/accounts/conta/cfd_tunnel(?:/(\w+))?(/configurations)?(\?cascade=true)?$", path):
            if method == "POST":
                self.tunnels["t1"] = {"id": "t1", "token": "segredo-do-tunel", **b}
                return 200, self.tunnels["t1"]
            if m[1] not in self.tunnels:
                return 404, None
            if m[2]:
                self.tunnels[m[1]]["config"] = b["config"]
            if method == "DELETE":
                return 200, self.tunnels.pop(m[1])
            return 200, {"status": self.status}
        return 404, None


@pytest.fixture
def cf(panel):
    panel.cloudflare_transport = FakeCloudflare()
    return panel.cloudflare_transport


@pytest.fixture
def shop(panel, admin, repo):
    aid = new_app(panel, admin, repo)
    deploy(panel, aid)
    panel.update_app(admin, aid, {"domain": "loja.minhacasa.com.br"})
    return aid


def caddy(panel):
    return (panel.cfg.data_dir / "proxy" / "Caddyfile").read_text()


def test_a_wrong_key_says_which_permissions_are_missing_and_leaves_nothing_behind(panel, admin, cf):
    with pytest.raises(panel.Error, match="Cloudflare Tunnel"):
        panel.tunnel_zones(admin, "chave-ruim")
    with pytest.raises(panel.Error, match="domínio da sua conta"):
        panel.tunnel_start(admin, "chave-boa", "nao-e-meu.com")
    assert not cf.tunnels and panel.tunnel_view() == {"on": False} and panel.tunnel_zones(admin, "chave-boa") == ["minhacasa.com.br", "outra.com"]


def test_turning_on_points_the_domains_and_turning_off_cleans_up(panel, admin, cf, shop):
    v = panel.tunnel_start(admin, "chave-boa", "minhacasa.com.br")
    assert v["hosts"] == ["loja.minhacasa.com.br"] and v["zones"] == ["minhacasa.com.br"]
    record, = cf.records.values()
    assert (record["type"], record["name"], record["content"], record["proxied"]) == ("CNAME", "loja.minhacasa.com.br", "t1.cfargotunnel.com", True)
    assert cf.tunnels["t1"]["config"]["ingress"] == [{"service": f"http://tb-proxy:{proxymod.TUNNEL_PORT}"}]
    assert panel.engine.status("tb-tunel") == "running" and panel.proxy_status()["enabled"]
    text = caddy(panel)
    assert "http://loja.minhacasa.com.br:8080 {" in text and "\nloja.minhacasa.com.br {" not in text, "o certificado é da Cloudflare: o proxy não pede outro"
    assert "trusted_proxies static private_ranges" in text
    raw = dict(map(tuple, panel.db.conn.execute("SELECT key,value FROM settings WHERE key IN ('tunnel_api_token','tunnel_token')")))      # como está no arquivo
    assert len(raw) == 2 and not any("chave-boa" in x or "segredo" in x for x in raw.values())
    row = next(r for r in panel.domains_overview()["domains"] if r["domain"] == "loja.minhacasa.com.br")
    assert row["tunnel"] and panel.domain_check(shop)["ok"]

    assert panel.tunnel_stop(admin) == {"left": []}
    assert not cf.records and not cf.tunnels and panel.engine.status("tb-tunel") != "running" and "\nloja.minhacasa.com.br {" in caddy(panel)
    assert not panel.db.setting("tunnel_api_token") and not panel.db.setting("tunnel_token")


def test_domains_follow_the_apps_and_the_api_is_only_asked_when_they_change(panel, admin, cf, shop):
    panel.tunnel_start(admin, "chave-boa", "minhacasa.com.br")
    cf.calls.clear()
    panel.sync_proxy()
    assert cf.calls == []
    panel.update_app(admin, shop, {"domain": "nova.minhacasa.com.br"})
    assert [r["name"] for r in cf.records.values()] == ["nova.minhacasa.com.br"]
    panel.update_app(admin, shop, {"domain": "fora.exemplo.org"})
    assert not cf.records and "\nfora.exemplo.org {" in caddy(panel)


def test_a_domain_that_points_elsewhere_is_only_changed_when_asked(panel, admin, cf, shop):
    cf.records["antigo"] = {"id": "antigo", "type": "A", "name": "loja.minhacasa.com.br", "content": "203.0.113.9"}
    v = panel.tunnel_start(admin, "chave-boa", "minhacasa.com.br")
    assert v["taken"] == {"loja.minhacasa.com.br": "203.0.113.9"} and not v["hosts"] and cf.records["antigo"]["content"] == "203.0.113.9"
    assert "\nloja.minhacasa.com.br {" in caddy(panel)
    panel.tunnel_take(admin, "loja.minhacasa.com.br")
    assert cf.records["antigo"]["content"] == "t1.cfargotunnel.com" and panel.tunnel_view()["hosts"] == ["loja.minhacasa.com.br"]
    cf.records["antigo"]["content"] = "203.0.113.50"          # a pessoa mudou por conta própria na Cloudflare
    assert panel.tunnel_stop(admin) == {"left": []} and cf.records["antigo"]["content"] == "203.0.113.50"


def test_the_tunnel_down_is_an_alert_and_a_failure_is_tried_again(panel, admin, cf, shop):
    panel.tunnel_start(admin, "chave-boa", "minhacasa.com.br")
    cf.down = True
    panel.update_app(admin, shop, {"domain": "nova.minhacasa.com.br"})
    assert "internet" in panel.tunnel_view()["error"]
    for _ in range(3):
        panel.tunnel_tick()
    assert "tunnel.down" in [a["key"] for a in panel.alerts()["active"]]
    cf.down = False
    panel.tunnel_tick()
    v = panel.tunnel_view()
    assert v["hosts"] == ["nova.minhacasa.com.br"] and not v["error"] and v["status"] == "healthy"
    assert "tunnel.down" not in [a["key"] for a in panel.alerts()["active"]]


def test_only_the_administrator_touches_the_tunnel(panel, admin, cf):
    for call in (lambda u: panel.tunnel_start(u, "chave-boa", "minhacasa.com.br"), panel.tunnel_stop, lambda u: panel.tunnel_take(u, "x"), lambda u: panel.tunnel_zones(u, "x")):
        with pytest.raises(panel.Error):
            call({"username": "dev", "role": "dev", "id": 9, "client_id": None})
