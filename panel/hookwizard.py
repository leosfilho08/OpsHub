"""Assistentes guiados por aplicação: (1) webhook de push-to-deploy criado direto no GitHub/GitLab; (2) domínio + HTTPS (DNS, portas, certificado).

Segurança: criar/remover webhook é só de admin e fica na auditoria; o segredo do webhook nunca é devolvido nem escrito em log (vai só para o
provedor, dentro do corpo da requisição). A checagem de domínio só consulta o DNS e o certificado do domínio informado (formato validado)
e recusa domínios que resolvem para o próprio computador, rede local ou endereços de metadados (nada de varredura de rede interna)."""
import ipaddress
import re
import socket
import ssl
import time
import urllib.request

from . import diagnose, security
from . import proxy as proxymod
from .words import count

HOOK_EVENTS_GH = ["push", "pull_request", "workflow_run"]


def _bad_ip(ip):
    try:
        a = ipaddress.ip_address(ip)
    except ValueError:
        return True
    return a.is_loopback or a.is_link_local or a.is_multicast or a.is_unspecified or a.is_reserved


def default_dns(host):
    out = []
    for fam, _, _, _, sa in socket.getaddrinfo(host, None, type=socket.SOCK_STREAM):
        if sa[0] not in out:
            out.append(sa[0])
    return out


def default_public_ip():
    for url in ("https://api.ipify.org", "https://ifconfig.me/ip"):
        try:
            with urllib.request.urlopen(urllib.request.Request(security.http_only(url), headers={"User-Agent": "terabits-panel"}), timeout=5) as r:  # nosec B310
                ip = r.read(64).decode().strip()
            ipaddress.ip_address(ip)
            return ip
        except Exception:  # noqa: BLE001
            continue
    return ""


def default_port_open(port):
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=1):
            return True
    except OSError:
        return False


def default_tls(host, ip):
    """Conecta em ip:443 pedindo o certificado de `host`, validando cadeia e nome. Devolve {ok, days, issuer, error}."""
    ctx = ssl.create_default_context()
    try:
        with socket.create_connection((ip, 443), timeout=6) as s, ctx.wrap_socket(s, server_hostname=host) as t:
            c = t.getpeercert()
        exp = ssl.cert_time_to_seconds(c["notAfter"])
        issuer = dict(x[0] for x in c.get("issuer", ())).get("organizationName", "")
        return {"ok": True, "days": int((exp - time.time()) // 86400), "issuer": issuer}
    except ssl.SSLCertVerificationError as e:
        return {"ok": False, "error": "certificado não confiável ou nome não confere: " + str(e.verify_message)[:100]}
    except (OSError, ssl.SSLError, KeyError, ValueError) as e:
        return {"ok": False, "error": "não foi possível ler o certificado: " + str(e)[:100]}


class HookWizardMixin:
    dns_fn = staticmethod(default_dns)
    public_ip_fn = staticmethod(default_public_ip)
    port_open_fn = staticmethod(default_port_open)
    tls_fn = staticmethod(default_tls)

    # ------------------------------------------------------------------ webhook guiado
    def _hook_url(self, app):
        base = (self.db.setting("public_url") or "").rstrip("/")
        info = self.git_info(app)
        if not base or not info:
            return "", info
        return f"{base}/api/webhooks/{info['kind']}/{app['id']}", info

    def webhook_status(self, app_id):
        a = self.db.one("SELECT * FROM apps WHERE id=?", (app_id,))
        if not a:
            raise self.Error("aplicação não encontrada", 404)
        url, info = self._hook_url(a)
        out = {"available": False, "provider": info["kind"] if info else None, "url": url, "registered": None, "reason": ""}
        if not info:
            out["reason"] = "O repositório desta aplicação não é do GitHub nem do GitLab (ou é local): o painel consulta o repositório a cada minuto."
            return out
        if not self.github_for(a):
            out["reason"] = f"Falta o token do {self.git_label(a)}: cadastre em Integrações para o painel criar o webhook sozinho."
            return out
        base = self.db.setting("public_url") or ""
        if not base:
            out["reason"] = "Defina o endereço do painel em Rede, Domínios: é o endereço que o provedor vai chamar."
            return out
        host = re.sub(r"^https?://", "", base).split("/")[0].split(":")[0]
        if host in ("localhost", "127.0.0.1", "::1") or (re.match(r"^[\d.]+$", host) and _bad_ip(host)):
            out.update(available=True, local=True, reason="A URL pública do painel aponta para este computador; o GitHub/GitLab não consegue chamá-la. Use um túnel ou o domínio do painel.")
        else:
            out["available"] = True
        try:
            out["registered"] = self.github_check_webhook(a)
        except Exception:  # noqa: BLE001
            out["registered"] = None
        out["events"] = HOOK_EVENTS_GH if info["kind"] == "github" else ["push", "merge_request", "pipeline"]
        return out

    def webhook_install(self, actor, app_id):
        self.require(actor, "admin")
        st = self.webhook_status(app_id)
        if not st["available"]:
            raise self.Error(st["reason"] or "indisponível", 409)
        if st.get("local"):
            raise self.Error(st["reason"], 409)
        a = self.db.one("SELECT * FROM apps WHERE id=?", (app_id,))
        gh = self.github_for(a)
        client, owner, repo = gh
        url = st["url"]
        if st["registered"]:
            return {"ok": True, "created": False, "message": "O webhook já está cadastrado e ativo."}
        secret = a["webhook_secret"]
        if client.kind == "github":
            code, data, _ = client.request("POST", f"/repos/{owner}/{repo}/hooks", {"name": "web", "active": True, "events": HOOK_EVENTS_GH,
                                           "config": {"url": url, "content_type": "json", "secret": secret, "insecure_ssl": "0"}})
        else:
            code, data, _ = client.request("POST", f"/projects/{client.pid(owner, repo)}/hooks", {"url": url, "token": secret, "push_events": True,
                                           "merge_requests_events": True, "pipeline_events": True, "enable_ssl_verification": True})
        if code not in (200, 201):
            msg = diagnose.redact(str((data or {}).get("message", "")))[:160] if isinstance(data, dict) else ""
            hint = " (o token precisa de permissão para administrar webhooks do repositório)" if code in (403, 404) else ""
            self.db.audit(actor["username"], "webhook.criar_falhou", a["name"], f"HTTP {code}")
            raise self.Error(f"o {self.git_label(a)} recusou a criação do webhook (HTTP {code}){hint}. {msg}".strip(), 502)
        self.db.audit(actor["username"], "webhook.criado", a["name"], client.kind)
        return {"ok": True, "created": True, "message": "Webhook criado. Faça um commit na branch do deploy para testar."}

    def webhook_remove(self, actor, app_id):
        self.require(actor, "admin")
        a = self.db.one("SELECT * FROM apps WHERE id=?", (app_id,))
        if not a:
            raise self.Error("aplicação não encontrada", 404)
        gh = self.github_for(a)
        url, _ = self._hook_url(a)
        if not gh or not url:
            raise self.Error("não há como remover: falta token ou URL pública", 409)
        client, owner, repo = gh
        removed = 0
        if client.kind == "github":
            for h in client.hooks(owner, repo) or []:
                if h.get("config", {}).get("url") == url and h.get("id"):
                    c, _, _ = client.request("DELETE", f"/repos/{owner}/{repo}/hooks/{int(h['id'])}")
                    removed += c in (200, 204)
        else:
            c0, lst, _ = client.request("GET", f"/projects/{client.pid(owner, repo)}/hooks")
            for h in (lst if isinstance(lst, list) else []):
                if h.get("url") == url and h.get("id"):
                    c, _, _ = client.request("DELETE", f"/projects/{client.pid(owner, repo)}/hooks/{int(h['id'])}")
                    removed += c in (200, 204)
        self.db.audit(actor["username"], "webhook.removido", a["name"], str(removed))
        return {"ok": True, "removed": removed}

    # ------------------------------------------------------------------ domínio + HTTPS
    def domain_check(self, app_id, domain=""):
        a = self.db.one("SELECT * FROM apps WHERE id=?", (app_id,))
        if not a:
            raise self.Error("aplicação não encontrada", 404)
        return self.domain_steps(domain or a["domain"], a["domain"])

    def domain_steps(self, domain, current=""):
        d = str(domain or "").strip().lower()
        if not d:
            raise self.Error("informe o domínio (ex.: app.suaempresa.com.br)")
        if not proxymod.valid_domain(d) or d in ("localhost",) or d.endswith((".local", ".internal", ".localhost")):
            raise self.Error("domínio inválido: use um nome público como app.suaempresa.com.br")
        steps, ok_all = [], True

        def step(key, ok, title, detail, fix=""):
            nonlocal ok_all
            ok_all = ok_all and (ok is not False)
            steps.append({"key": key, "ok": ok, "title": title, "detail": detail, "fix": fix})

        server_ip = (self.db.setting("public_ip") or "").strip() or self.public_ip_fn()
        step("ip", bool(server_ip), "IP público deste servidor", server_ip or "não foi possível descobrir (sem internet?)",
             "" if server_ip else "Não deu para descobrir o IP público. Confira a internet do servidor.")
        try:
            ips = self.dns_fn(d)
        except OSError:
            ips = []
        if not ips:
            step("dns", False, "Registro DNS", f"{d} ainda não aponta para lugar nenhum",
                 f"No provedor do domínio, crie um registro A: nome '{d.split('.')[0]}', valor {server_ip or '<IP do servidor>'}. A propagação pode levar de minutos a algumas horas.")
        elif any(_bad_ip(i) for i in ips):
            step("dns", False, "Registro DNS", f"{d} aponta para {', '.join(ips)} (endereço local/reservado)", "O registro precisa apontar para o IP público do servidor.")
            ips = []
        elif server_ip and server_ip not in ips:
            step("dns", False, "Registro DNS", f"{d} aponta para {', '.join(ips[:3])}, mas este servidor é {server_ip}",
                 "Se estiver usando Cloudflare com proxy (nuvem laranja), tudo bem: o IP exibido é o da Cloudflare. Senão, corrija o registro A.")
        else:
            step("dns", True, "Registro DNS", f"{d} → {', '.join(ips[:3])}")
        p80, p443 = self.port_open_fn(80), self.port_open_fn(443)
        step("ports", p80 and p443, "Portas 80 e 443 neste servidor",
             f"80: {'aberta' if p80 else 'fechada'} · 443: {'aberta' if p443 else 'fechada'}",
             "" if p80 and p443 else "O proxy precisa estar ligado (em Rede, Domínios) e o firewall liberar 80 e 443 (na nuvem, também no painel do provedor: Security List/Security Group). Ansible: papel 'proxy'.")
        tls = None
        if ips and p443 is not None:
            tls = self.tls_fn(d, ips[0])
            if tls.get("ok"):
                days = tls["days"]
                step("tls", days > 14, "Certificado HTTPS", f"válido por mais {count(days, 'dia', 'dias')} · emissor {tls.get('issuer') or '—'}",
                     "" if days > 14 else "O certificado está perto de vencer; confira se o Caddy consegue renovar (portas 80/443 abertas).")
            else:
                step("tls", False, "Certificado HTTPS", tls.get("error", "indisponível"),
                     "O Caddy emite o certificado sozinho (Let's Encrypt) assim que o DNS aponta para cá e as portas estão abertas; tente de novo em alguns minutos.")
        else:
            step("tls", None, "Certificado HTTPS", "só dá para checar depois que o DNS apontar para este servidor")
        return {"domain": d, "server_ip": server_ip, "ok": ok_all and bool(tls and tls.get("ok")), "steps": steps, "saved": (current or "") == d}
