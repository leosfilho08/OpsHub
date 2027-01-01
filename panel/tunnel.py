"""Publicar na internet a partir de casa, sem abrir porta no roteador: um túnel da Cloudflare até o proxy do painel.

Um container (cloudflared) abre a conexão de dentro para fora, e a Cloudflare entrega por ela quem visita os domínios da conta. O painel cria
o túnel, cadastra os registros DNS dos domínios que as aplicações usam e os apaga quando deixam de ser usados. Ele só mexe nos registros
que apontam para o próprio túnel: um domínio que já aponta para outro lugar fica como está até a pessoa mandar trocar.
"""
import json
import secrets
import threading
import time
import urllib.parse
from typing import Any

from . import proxy as proxymod
from .area import Area
from .errors import PanelError
from .github import urllib_transport

API = "https://api.cloudflare.com/client/v4"
IMAGE = "cloudflare/cloudflared:latest"
CONTAINER = "tb-tunel"
TICK_SECONDS = 60
WORDS = {"healthy": "ligado", "degraded": "ligado, com parte das conexões caída", "inactive": "ainda não conectou", "down": "sem conexão"}
NEEDS = "Cloudflare Tunnel (Edit), DNS (Edit) e Zone (Read)"


class CloudflareError(PanelError):
    def __init__(self, msg, code=502) -> None:
        super().__init__(msg, code)


class Cloudflare:
    def __init__(self, token, transport=None) -> None:
        self.token, self.transport = token, transport or urllib_transport

    def call(self, method, path, payload=None):
        body = json.dumps(payload).encode() if payload is not None else None
        headers = {"Authorization": f"Bearer {self.token}", "Content-Type": "application/json", "User-Agent": "opsteira-panel"}
        status, text, _ = self.transport(method, API + path, headers, body)
        if not status:
            raise CloudflareError("não consegui falar com a Cloudflare; confira a internet deste computador")
        try:
            data = json.loads(text)
        except ValueError:
            data = {}
        if status >= 400 or not data.get("success", status < 300):
            if status in (401, 403):
                raise CloudflareError(f"a Cloudflare recusou a chave; confira se ela tem as permissões {NEEDS}", 400)
            why = "; ".join(str(e.get("message", "")) for e in data.get("errors") or [])[:300]
            raise CloudflareError(f"a Cloudflare respondeu {status}{': ' + why if why else ''}", 404 if status == 404 else 502)
        return data.get("result")

    def zones(self) -> list[dict[str, Any]]:
        return [{"id": z["id"], "name": z["name"], "account": z["account"]["id"]} for z in self.call("GET", "/zones?status=active&per_page=50") or []]

    def record(self, zone, name):
        """O registro que decide para onde o domínio vai, ou None."""
        found = self.call("GET", f"/zones/{zone}/dns_records?" + urllib.parse.urlencode({"name": name})) or []
        return next((r for r in found if r.get("type") in ("A", "AAAA", "CNAME")), None)

    def point(self, zone, name, tunnel, replace=False):
        """Aponta o domínio para o túnel. Devolve (id do registro, "") ou ("", para onde ele aponta hoje)."""
        want = {"type": "CNAME", "name": name, "content": f"{tunnel}.cfargotunnel.com", "proxied": True, "ttl": 1, "comment": "Criado pela Opsteira"}
        old = self.record(zone, name)
        if not old:
            return self.call("POST", f"/zones/{zone}/dns_records", want)["id"], ""
        if old["content"] == want["content"]:
            return old["id"], ""
        if not replace:
            return "", old["content"]
        return self.call("PUT", f"/zones/{zone}/dns_records/{old['id']}", want)["id"], ""

    def unpoint(self, zone, name, tunnel) -> None:
        old = self.record(zone, name)
        if old and old["content"] == f"{tunnel}.cfargotunnel.com":
            self.call("DELETE", f"/zones/{zone}/dns_records/{old['id']}")


class TunnelMixin(Area):
    cloudflare_transport = None         # os testes trocam por uma Cloudflare de mentira
    _tunnel_mu = threading.Lock()

    def _cloudflare(self, token="") -> Cloudflare:
        return Cloudflare(token or self.db.setting("tunnel_api_token"), self.cloudflare_transport)

    def tunnel(self):
        """{id, account, name, zones, hosts, taken, error, status} ou {} quando não há túnel."""
        return json.loads(self.db.setting("tunnel") or "{}")

    def _tunnel_save(self, t) -> None:
        self.db.set_setting("tunnel", json.dumps(t) if t else "")

    @staticmethod
    def _zone_of(t, domain):
        """A zona do domínio na conta: a de nome mais longo que o contém."""
        hits = [z for z in t.get("zones") or [] if domain == z["name"] or domain.endswith("." + z["name"])]
        return max(hits, key=lambda z: len(z["name"]), default=None)

    def tunnel_hosts(self) -> set[Any]:
        """Domínios que chegam pelo túnel: o proxy atende estes sem certificado próprio, porque o HTTPS é da Cloudflare."""
        return set(self.tunnel().get("hosts") or [])

    def _tunnel_wanted(self, t) -> set[Any]:
        return {e["domain"] for e in self.p.machines.proxy_entries() if not proxymod.is_internal(e["domain"]) and self._zone_of(t, e["domain"])}

    # ------------------------------------------------------------------ ligar e desligar
    def tunnel_zones(self, actor, token) -> list[Any]:
        """Confere a chave e devolve os domínios da conta, para a pessoa escolher."""
        self.require(actor, "admin")
        zones = self._cloudflare(str(token or "").strip()).zones() if str(token or "").strip() else []
        if not zones:
            raise PanelError("esta chave não enxerga nenhum domínio ativo; coloque um domínio na Cloudflare e dê à chave acesso a ele" if token else "cole a chave criada na Cloudflare", 400)
        return [z["name"] for z in zones]

    def tunnel_start(self, actor, token, zone) -> dict[str, Any]:
        self.require(actor, "admin")
        token = str(token or "").strip()
        if self.tunnel():
            raise PanelError("o túnel já está ligado", 409)
        cf = self._cloudflare(token)
        zones = cf.zones()
        chosen = next((z for z in zones if z["name"] == zone), None)
        if not chosen:
            raise PanelError("escolha um domínio da sua conta na Cloudflare", 400)
        account, name = chosen["account"], "opsteira-" + secrets.token_hex(3)
        if self.db.setting("proxy_enabled") != "1":
            self.p.machines.proxy_configure(actor, True, *self._tunnel_proxy_ports(), self.db.setting("proxy_email"))      # type: ignore[call-arg]  # são sempre duas portas
        made = cf.call("POST", f"/accounts/{account}/cfd_tunnel", {"name": name, "config_src": "cloudflare"})
        t = {"id": made["id"], "account": account, "name": name, "zones": [{"id": z["id"], "name": z["name"]} for z in zones if z["account"] == account], "hosts": [], "taken": {}, "error": "", "status": "inactive"}
        try:
            # um destino só: quem separa os domínios é o proxy do painel, e o que ele não conhece responde 404
            cf.call("PUT", f"/accounts/{account}/cfd_tunnel/{t['id']}/configurations", {"config": {"ingress": [{"service": f"http://tb-proxy:{proxymod.TUNNEL_PORT}"}]}})
            secret = made.get("token") or cf.call("GET", f"/accounts/{account}/cfd_tunnel/{t['id']}/token")
            self.db.set_setting("tunnel_token", secret)
            self.engine.ensure_network()
            ok, out = self.engine.ensure_tunnel(secret)
            if not ok:
                raise PanelError(f"o túnel foi criado, mas o programa dele não ligou: {out[-300:]}", 502)
        except PanelError:
            self._tunnel_drop(cf, t)
            raise
        self.db.set_setting("tunnel_api_token", token)
        self._tunnel_save(t)
        self.db.audit(actor["username"], "tunel.ligado", chosen["name"], ", ".join(z["name"] for z in t["zones"]))
        self.p.machines.sync_proxy()
        self.tunnel_sync()
        return self.tunnel_view()

    def _tunnel_proxy_ports(self) -> list[Any]:
        """Pelo túnel, as portas do proxy não precisam ser 80 e 443. Se estiverem ocupadas, usa duas livres."""
        ports = [int(self.db.setting("proxy_http_port") or 80), int(self.db.setting("proxy_https_port") or 443)]
        try:
            self.p.machines._proxy_ports_free(set(ports))
            return ports
        except PanelError:
            first = self.p.apps.free_port("apps")
            return [first, self.p.apps.free_port("apps", first - self.port_range("apps")[0] + 1)]

    def _tunnel_drop(self, cf, t) -> list[Any]:
        """Apaga da Cloudflare só o que o painel criou lá. Devolve o que não deu para apagar."""
        left = []
        self.engine.remove_tunnel()
        for domain in t.get("hosts") or []:
            try:
                cf.unpoint(self._zone_of(t, domain)["id"], domain, t["id"])
            except (CloudflareError, TypeError):
                left.append(domain)
        try:
            cf.call("DELETE", f"/accounts/{t['account']}/cfd_tunnel/{t['id']}?cascade=true")
        except CloudflareError as e:
            left += [] if e.status == 404 else [f"o túnel {t['name']}"]
        self.db.set_setting("tunnel_token", "")
        return left

    def tunnel_stop(self, actor) -> dict[str, Any]:
        self.require(actor, "admin")
        t = self.tunnel()
        if not t:
            raise PanelError("o túnel já está desligado", 409)
        with self._tunnel_mu:
            left = self._tunnel_drop(self._cloudflare(), t)
            self._tunnel_save({})
            self.db.set_setting("tunnel_api_token", "")
        self.p.monitoring.set_alert("tunnel.down", False)
        self.db.audit(actor["username"], "tunel.desligado", t["name"], "ficou na Cloudflare: " + ", ".join(left) if left else "")
        self.p.machines.sync_proxy()
        return {"left": left}

    # ------------------------------------------------------------------ domínios
    def tunnel_sync(self, replace="") -> None:
        """Deixa os registros DNS iguais aos domínios em uso. `replace`: domínio que a pessoa mandou trocar."""
        with self._tunnel_mu:
            t = self.tunnel()
            if not t:
                return
            cf, before = self._cloudflare(), sorted(t["hosts"])
            wanted, hosts, taken, t["error"] = self._tunnel_wanted(t), set(t["hosts"]), {}, ""
            for domain in sorted(wanted | hosts):
                zone = self._zone_of(t, domain)
                try:
                    if domain not in wanted:
                        cf.unpoint(zone["id"], domain, t["id"])
                        hosts.discard(domain)
                        continue
                    rid, other = cf.point(zone["id"], domain, t["id"], replace=domain == replace)
                    if rid:
                        hosts.add(domain)
                    else:
                        hosts.discard(domain)
                        taken[domain] = other
                except CloudflareError as e:
                    t["error"] = str(e)
                    break
            t.update(hosts=sorted(hosts), taken=taken, tried=sorted(wanted))
            self._tunnel_save(t)
        if sorted(hosts) != before:
            self.p.machines.sync_proxy()

    def tunnel_follow(self) -> None:
        """Chamado quando os domínios podem ter mudado: só fala com a Cloudflare se mudaram mesmo."""
        t = self.tunnel()
        if t and self._tunnel_wanted(t) != set(t.get("tried") or []):
            self.tunnel_sync()

    def tunnel_take(self, actor, domain) -> dict[str, Any]:
        self.require(actor, "admin")
        t = self.tunnel()
        if domain not in (t.get("taken") or {}):
            raise PanelError("este domínio não está esperando a troca", 404)
        self.tunnel_sync(replace=domain)
        self.db.audit(actor["username"], "tunel.dns_trocado", domain, "antes: " + t["taken"][domain])
        t = self.tunnel()
        if t["error"]:
            raise PanelError(t["error"], 502)
        return {"ok": True}

    def tunnel_tick(self) -> None:
        t = self.tunnel()
        if not t:
            return
        if self.engine.status(CONTAINER) != "running":
            self.engine.ensure_tunnel(self.db.setting("tunnel_token"))
        self.tunnel_sync() if t["error"] else self.tunnel_follow()
        status, error = "", ""
        try:
            status = self._cloudflare().call("GET", f"/accounts/{t['account']}/cfd_tunnel/{t['id']}")["status"]
        except CloudflareError as e:
            error = str(e)
        with self._tunnel_mu:
            t = self.tunnel()
            if not t:
                return
            fails = 0 if status in ("healthy", "degraded") else t.get("fails", 0) + 1
            t.update(status=status or t["status"], error=t["error"] or error, fails=fails, checked=time.time())
            self._tunnel_save(t)
        self.p.monitoring.set_alert("tunnel.down", fails >= 3, "critical", "O túnel da Cloudflare está sem conexão",
                       error or "os domínios que passam por ele não abrem. Confira a internet deste computador")

    def _tunnel_steps(self, d, step, steps, ok_all) -> dict[str, Any]:
        """Verificação de um domínio que chega pelo túnel: não há IP, porta nem certificado deste servidor para conferir."""
        t = self.tunnel_view(fresh=True)
        step("tunnel", t["status"] in ("healthy", "degraded"), "Túnel da Cloudflare", t["word"], "" if t["status"] == "healthy" else "Confira a internet deste computador. Se acabou de ligar, espere um minuto.")
        step("dns", True, "Registro DNS", f"{d} aponta para o túnel, e a Cloudflare cuida do HTTPS")
        if d in t["deep"]:
            step("tls", False, "Certificado HTTPS", "a Cloudflare só dá certificado grátis para um nível de nome, como app.seudominio.com.br", "Use um nome mais curto para esta aplicação.")
        return {"domain": d, "server_ip": "", "ok": ok_all(), "steps": steps, "saved": True}

    def tunnel_view(self, fresh=False) -> dict[str, Any]:
        """O que a tela mostra. `fresh`: pergunta à Cloudflare agora, enquanto o túnel ainda está conectando."""
        t = self.tunnel()
        if not t:
            return {"on": False}
        if fresh and t["status"] != "healthy" and time.time() - t.get("checked", 0) > 4:
            self.tunnel_tick()
            t = self.tunnel() or t
        deep = [d for d in t["hosts"] if d != self._zone_of(t, d)["name"] and d.count(".") > self._zone_of(t, d)["name"].count(".") + 1]
        return {"on": True, "status": t["status"], "word": WORDS.get(t["status"], t["status"]), "zones": [z["name"] for z in t["zones"]], "hosts": t["hosts"], "taken": t["taken"], "error": t["error"], "deep": deep}
