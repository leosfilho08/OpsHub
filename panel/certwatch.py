"""Validade do HTTPS de cada domínio. O proxy renova os certificados sozinho; quando ele não consegue, ninguém percebe até o site parar.

A leitura valida a cadeia e o nome, como um navegador faria. Assim um certificado vencido ou de outro endereço também aparece."""
import socket
import ssl
import time
from datetime import datetime
from typing import Any
from urllib.parse import urlparse

from . import proxy as proxymod
from .area import Area
from .words import count

DAY = 86400
RECHECK, RETRY = 12 * 3600, 3600
WARN_DAYS, LAST_DAYS = 14, 3      # em certificados curtos, vale um quinto e um quinze avos da duração
EXPIRED, WRONG_NAME = 10, 62      # códigos de verificação do OpenSSL
UNREACHABLE = "não foi possível ler o certificado: "


def read_certificate(host, ip, port=443) -> dict[str, Any]:
    """Pede a ip:port o certificado de `host`. Devolve {ok, days, issuer, issued_at, expires_at} ou {ok: False, state, error}."""
    ctx = ssl.create_default_context()
    try:
        with socket.create_connection((ip, port), timeout=6) as s, ctx.wrap_socket(s, server_hostname=host) as t:
            c: Any = t.getpeercert()
        expires, issued = ssl.cert_time_to_seconds(c["notAfter"]), ssl.cert_time_to_seconds(c["notBefore"])
        issuer = dict(x[0] for x in c.get("issuer", ())).get("organizationName", "")
        return {"ok": True, "days": int((expires - time.time()) // DAY), "issuer": issuer, "issued_at": issued, "expires_at": expires}
    except ssl.SSLCertVerificationError as e:
        why = {EXPIRED: "o certificado venceu", WRONG_NAME: "o certificado é de outro endereço"}.get(e.verify_code, "os navegadores não confiam no certificado")
        return {"ok": False, "state": "invalid", "error": f"{why} ({str(e.verify_message)[:100]})"}
    except ssl.SSLError as e:
        return {"ok": False, "state": "none", "error": UNREACHABLE + str(e)[:100]}
    except (OSError, KeyError, ValueError) as e:
        return {"ok": False, "state": "unreachable", "error": UNREACHABLE + str(e)[:100]}


class CertWatchMixin(Area):
    cert_fn: Any = staticmethod(read_certificate)

    def _cert_targets(self) -> dict[Any, Any]:
        """{domínio: (onde perguntar, porta)}. O que passa pelo proxy é lido nele, sem depender de DNS nem de quem está na frente (Cloudflare, por exemplo)."""
        out, public = {}, lambda d: proxymod.valid_domain(d) and not proxymod.is_internal(d)
        px = self.p.machines.proxy_status()
        if px["running"]:
            out = {e["domain"]: ("127.0.0.1", px["https_port"]) for e in self.p.machines.proxy_entries() if public(e["domain"]) and not e.get("tunnel")}      # no túnel, o certificado é da Cloudflare
        for a in self.db.q("SELECT * FROM apps WHERE domain!='' AND current_deployment_id IS NOT NULL AND server_ids!=''"):
            if public(a["domain"]) and self.p.machines.placements(a, persist=False)[0][0].get("k8s"):
                out[a["domain"]] = (a["domain"], 443)
        url = urlparse(self.db.setting("public_url") or "")
        if url.scheme == "https" and url.hostname and public(url.hostname):
            out.setdefault(url.hostname, (url.hostname, url.port or 443))
        return out

    def certs_tick(self, now=None, only=None) -> None:
        """Lê os certificados que estão na hora: a cada 12 horas, ou de hora em hora enquanto houver problema."""
        now, targets = now or time.time(), self._cert_targets()
        known = {r["domain"]: r for r in self.db.q("SELECT * FROM certs")}
        for domain in known.keys() - targets.keys():
            self.db.x("DELETE FROM certs WHERE domain=?", (domain,))
            for kind in ("soon", "bad"):
                self.p.monitoring.set_alert(f"cert.{kind}:{domain}", False)
        for domain, (host, port) in targets.items():
            old = known.get(domain)
            if only != domain and old and now - old["checked_at"] < (RECHECK if old["state"] == "ok" else RETRY):
                continue
            r = self.cert_fn(domain, host, port)
            row = {"domain": domain, "state": "ok" if r["ok"] else r["state"], "detail": r.get("error", ""), "issuer": r.get("issuer", ""), "issued_at": r.get("issued_at"), "expires_at": r.get("expires_at"), "checked_at": now}
            self.db.x(f"INSERT OR REPLACE INTO certs({','.join(row)}) VALUES({','.join('?' * len(row))})", tuple(row.values()))  # nosec B608 - colunas fixas
            self._cert_alerts(row, now)

    def _cert_alerts(self, row, now) -> None:
        """Domínio novo, ainda sem certificado, e servidor que não respondeu não avisam: disso cuidam o botão Verificar e o alerta do proxy."""
        if row["state"] in ("none", "unreachable"):
            return
        soon, last, detail = False, row["state"] == "invalid", row["detail"]
        if row["state"] == "ok":
            left, life = row["expires_at"] - now, row["expires_at"] - row["issued_at"]
            soon, last = left < min(WARN_DAYS * DAY, life / 5), left < min(LAST_DAYS * DAY, life / 15)
            when = datetime.fromtimestamp(row["expires_at"]).strftime("%d/%m/%Y")
            detail = f"o certificado vence em {count(max(int(left // DAY), 0), 'dia', 'dias')}, em {when}"
        hint = ". A renovação é automática e já deveria ter acontecido: confira em Rede, Domínios se o endereço ainda aponta para este servidor e se as portas 80 e 443 estão abertas"
        if row["state"] == "ok":
            self.p.monitoring.set_alert(f"cert.soon:{row['domain']}", soon, "warning", f"O HTTPS de {row['domain']} está perto de vencer", detail + hint)
        self.p.monitoring.set_alert(f"cert.bad:{row['domain']}", last, "critical", f"O HTTPS de {row['domain']} {'não funciona' if row['state'] == 'invalid' else 'para em poucos dias'}", detail + hint)

    def cert_of(self, domain):
        return self.db.one("SELECT state, detail, issuer, expires_at, checked_at FROM certs WHERE domain=?", (domain,))
