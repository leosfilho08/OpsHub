"""Portas deste computador e domínios, na tela Rede: quem usa cada porta, quem está aberto para fora, conflitos e as faixas do painel."""
import json
import os
import re
from typing import Any

from . import compose, proxy as proxymod
from .area import Area
from .checks import _is_public
from .notifyconfig import local_address

# faixa de cada tipo de coisa que o painel cria: (nome para ler, tamanho mínimo)
RANGES = {"apps": ("Aplicações", 20), "databases": ("Bancos de dados", 20), "services": ("Instalados pelo catálogo", 20), "test": ("Versões em teste durante uma publicação", 100)}
KNOWN = {22: "SSH, o acesso remoto ao servidor", 25: "servidor de e-mail", 53: "DNS, que traduz nomes em endereços", 80: "um servidor de páginas (HTTP)", 111: "RPC, usado por pastas em rede (NFS)", 139: "compartilhamento de arquivos (Samba)",
         443: "um servidor de páginas (HTTPS)", 445: "compartilhamento de arquivos (Samba)", 631: "impressoras (CUPS)", 1716: "KDE Connect ou GSConnect, que ligam o celular", 2049: "pastas em rede (NFS)",
         3000: "um programa em desenvolvimento ou o Grafana", 3306: "MySQL ou MariaDB", 3389: "área de trabalho remota", 5432: "PostgreSQL", 5900: "área de trabalho remota (VNC)", 6379: "Redis",
         8080: "um servidor de páginas", 9090: "Prometheus ou Cockpit", 9100: "métricas do servidor", 27017: "MongoDB"}


def process_names() -> dict[Any, Any]:
    """{porta: programa}. Sem ser administrador, o Linux só mostra os programas do próprio usuário; o resto fica sem nome."""
    inodes, out = {}, {}
    for fn in ("/proc/net/tcp", "/proc/net/tcp6"):
        try:
            with open(fn) as f:
                for line in list(f)[1:]:
                    c = line.split()
                    if c[3] == "0A":
                        inodes[c[9]] = int(c[1].split(":")[1], 16)
        except OSError:
            continue
    for pid in filter(str.isdigit, os.listdir("/proc")) if os.path.isdir("/proc") else ():
        try:
            for fd in os.listdir(f"/proc/{pid}/fd"):
                m = re.fullmatch(r"socket:\[(\d+)\]", os.readlink(f"/proc/{pid}/fd/{fd}"))
                if m and m[1] in inodes:
                    with open(f"/proc/{pid}/comm") as f:
                        out.setdefault(inodes[m[1]], f.read().strip())
        except OSError:
            continue
    return out


def overlap(a, b) -> bool:
    """Dois endereços disputam a mesma porta? O curinga ocupa todos."""
    return a == b or "0.0.0.0" in (a, b) or "::" in (a, b)  # nosec B104


class PortsMixin(Area):
    process_reader = staticmethod(process_names)

    # ------------------------------------------------------------------ faixas
    def _range_defaults(self) -> dict[str, Any]:
        return {"apps": self.cfg.port_base, "databases": 15000, "services": 16000, "test": self.cfg.temp_port_base}

    def port_range(self, kind):
        saved = json.loads(self.db.setting("port_ranges") or "{}").get(kind)
        first = self._range_defaults()[kind]
        return tuple(saved) if saved else (first, first + 1999)

    def reserved_ports(self) -> list[int]:
        return [int(x) for x in re.findall(r"\d+", self.db.setting("reserved_ports") or "")]

    def port_settings(self) -> dict[str, Any]:
        used = {"apps": "SELECT host_port p FROM replicas WHERE server_id IS NULL UNION SELECT host_port FROM apps", "databases": "SELECT port p FROM databases", "services": "SELECT host_port p FROM service_ports"}
        out = []
        for k, (label, _) in RANGES.items():
            first, last = self.port_range(k)
            ports = [r["p"] for r in self.db.q(used[k])] if k in used else []
            base = self._range_defaults()[k]
            out.append({"key": k, "label": label, "first": first, "last": last, "used": sum(first <= (p or 0) <= last for p in ports), "default": [base, base + 1999]})
        return {"ranges": out, "reserved": self.reserved_ports(), "panel_port": self.cfg.port, "panel_open": self.lan_on() or self.cfg.bind not in ("127.0.0.1", "localhost", "::1")}

    def port_settings_save(self, actor, d) -> dict[str, Any]:
        self.require(actor, "admin")
        out = {}
        for k, (label, least) in RANGES.items():
            try:
                first, last = (int(x) for x in (d.get("ranges") or {})[k])
            except (KeyError, TypeError, ValueError):
                raise self.Error(f"{label}: informe a primeira e a última porta") from None
            if not (1024 <= first < last <= 65535):
                raise self.Error(f"{label}: use portas entre 1024 e 65535, da menor para a maior")
            if last - first + 1 < least:
                raise self.Error(f"{label}: deixe pelo menos {least} portas na faixa")
            out[k] = [first, last]
        nums = sorted({int(x) for x in re.findall(r"\d+", str(d.get("reserved") or ""))})
        if len(nums) > 200 or any(not 1 <= n <= 65535 for n in nums):
            raise self.Error("portas que o painel não deve usar: números entre 1 e 65535")
        base = self._range_defaults()
        self.db.set_setting("port_ranges", json.dumps({k: v for k, v in out.items() if v != [base[k], base[k] + 1999]}))
        self.db.set_setting("reserved_ports", ",".join(map(str, nums)))
        self.db.audit(actor["username"], "rede.faixas", "", "; ".join(f"{k} {a}-{b}" for k, (a, b) in out.items()) + (f"; nunca {', '.join(map(str, nums))}" if nums else ""))
        return self.port_settings()

    # ------------------------------------------------------------------ quem usa cada porta
    def _expected_claims(self) -> list[Any]:
        """Portas que o painel guardou para algo que ainda não tem container (nunca publicado ou removido por fora)."""
        out = []
        for a in self.db.q("SELECT * FROM apps WHERE kind IN ('web','compose')"):
            out += [(pl["name"], {"kind": "app", "id": a["id"], "name": a["name"]}, pl["port"], a["container_port"], "tcp") for pl in self.p.machines.placements(a, persist=False)[0] if not pl["server"] and pl["port"]] \
                if not a["server_ids"] else []
            out += [(compose.container(a["slug"], d["service"], a["compose_service"]), {"kind": "app", "id": a["id"], "name": a["name"]}, d["host_port"], d["port"], "tcp") for d in self.p.apps.app_doors(a)]
        out += [(d["container"], {"kind": "database", "id": d["id"], "name": d["name"]}, d["port"], None, "tcp") for d in self.db.q("SELECT * FROM databases WHERE port>0")]
        for r in self.db.q("SELECT s.id,s.name,s.title,s.container,p.* FROM services s JOIN service_ports p ON p.service_id=s.id"):
            out.append((r["container"], {"kind": "service", "id": r["id"], "name": r["title"] or r["name"]}, r["host_port"], r["container_port"], r["proto"]))
        return out

    def port_rows(self) -> list[Any]:
        """[{port, proto, ip, open, active, kind, id, name, container, target}] de containers, do painel e de outros programas."""
        members = self._net_state()[1]
        rows, seen = [], set()

        def add(port, proto, ip, active, owner, container, target) -> None:
            key = (port, proto, container, ip)
            if key not in seen:
                seen.add(key)
                rows.append({"port": port, "proto": proto, "ip": ip, "open": _is_public(ip), "active": active, "kind": owner["kind"], "id": owner["id"], "name": owner["name"], "container": container, "target": target})
        have = set()
        for c in members:
            have.add(c["name"])
            for p in c["ports"]:
                add(p["host_port"], p["proto"], p["ip"], c["running"], c["owner"] or {"kind": "container", "id": 0, "name": c["name"]}, c["name"], p["container_port"])
        for name, owner, port, target, proto in self._expected_claims():
            if name not in have:
                add(port, proto, "127.0.0.1", False, owner, name, target)
        docker = {(r["port"], r["proto"]) for r in rows if r["active"]}
        names, listening = self.process_reader(), {}
        try:
            for ip, port in self.p.monitoring.listen_reader():
                listening.setdefault(port, set()).add(ip)
        except Exception:  # noqa: BLE001
            listening = {}
        for port, ips in listening.items():
            if (port, "tcp") in docker:              # é o próprio Docker escutando pelo container
                continue
            ip = next((i for i in sorted(ips) if i in ("0.0.0.0", "::")), None) or next((i for i in sorted(ips) if _is_public(i)), None) or sorted(ips)[0]  # nosec B104
            if port in (self.cfg.port, (self.p.monitoring.metrics_address() or (0, 0))[1]):
                add(port, "tcp", ip, True, {"kind": "panel", "id": 0, "name": "Opsteira" if port == self.cfg.port else "Métricas da Opsteira"}, "", None)
            else:
                add(port, "tcp", ip, True, {"kind": "process", "id": 0, "name": names.get(port) or "Programa deste computador"}, "", None)
        return sorted(rows, key=lambda r: (r["port"], r["proto"], not r["active"]))

    def _port_conflicts(self, rows) -> list[Any]:
        by = {}
        for r in rows:
            by.setdefault((r["port"], r["proto"]), []).append(r)
        out = []
        for (port, proto), group in sorted(by.items()):
            who = {}
            for r in group:
                who.setdefault((r["kind"], r["id"]) if r["id"] else (r["kind"], r["container"] or r["name"]), r)
            users = [a for k, a in who.items() if any(k != j and overlap(a["ip"], b["ip"]) for j, b in who.items())]
            on, off = [u for u in users if u["active"]], [u for u in users if not u["active"]]
            if not off:                 # ninguém, ou todos já ligados sem se atrapalhar
                continue
            say = (f"{on[0]['name']} está usando. " if on else "Ninguém está usando agora, mas só um deles vai conseguir ligar. ") + (
                f"{' e '.join(u['name'] for u in off)} não consegue{'' if len(off) == 1 else 'm'} ligar enquanto isso." if on else "")
            out.append({"port": port, "proto": proto, "text": say.strip(), "services": [{"id": u["id"], "name": u["name"]} for u in users if u["kind"] == "service"], "names": [u["name"] for u in users]})
        return out

    def ports_overview(self) -> dict[str, Any]:
        rows = self.port_rows()
        expected = {int(x) for x in re.findall(r"\d+", self.db.setting("allowed_ports") or "")}
        domains = {("app", a["id"]): a["domain"] for a in self.db.q("SELECT id,domain FROM apps WHERE domain!=''")} | {("service", s["id"]): s["domain"] for s in self.db.q("SELECT id,domain FROM services WHERE domain!=''")}
        vaults = {r["service_id"] for r in self.db.q("SELECT service_id FROM secret_vaults WHERE service_id IS NOT NULL")}
        exposed = {s["id"]: bool(s["expose"]) for s in self.db.q("SELECT id,expose FROM services")}
        conflicts = self._port_conflicts(rows)
        for r in rows:
            r.update(domain=domains.get((r["kind"], r["id"]), ""), expected=r["port"] in expected or r["port"] == 22, guess=KNOWN.get(r["port"], "") if r["kind"] == "process" else "",
                     service_open=exposed.get(r["id"]) if r["kind"] == "service" and r["id"] not in vaults else None, conflict=any(c["port"] == r["port"] and c["proto"] == r["proto"] and r["name"] in c["names"] for c in conflicts))
        return {"ports": rows, "conflicts": conflicts, "open": len({(r["port"], r["proto"]) for r in rows if r["open"] and r["active"]}), "active": len({(r["port"], r["proto"]) for r in rows if r["active"]})}

    def port_expected(self, actor, port, on) -> None:
        """Marca uma porta aberta como esperada: as Verificações automáticas param de avisar sobre ela."""
        self.require(actor, "admin")
        try:
            port = int(port)
        except (TypeError, ValueError):
            raise self.Error("porta inválida") from None
        now = {int(x) for x in re.findall(r"\d+", self.db.setting("allowed_ports") or "")}
        self.p.monitoring.set_allowed_ports(actor, ",".join(map(str, sorted(now | {port} if on else now - {port}))))

    # ------------------------------------------------------------------ serviços do catálogo: porta e domínio
    def service_port(self, actor, sid, old, new, proto="tcp") -> None:
        """Troca a porta deste computador. O container é recriado com os mesmos dados; se não ligar, volta para a antiga."""
        self.require(actor, "admin")
        s = self.p.catalog._svc(sid)
        self.p.catalog._service_free(s)
        try:
            old, new = int(old), int(new)
        except (TypeError, ValueError):
            raise self.Error("informe um número de porta") from None
        if not 1 <= new <= 65535:
            raise self.Error("a porta vai de 1 a 65535")
        if not self.db.one("SELECT 1 FROM service_ports WHERE service_id=? AND host_port=? AND proto=?", (sid, old, proto)):
            raise self.Error("este serviço não usa essa porta", 404)
        if new == old:
            return
        busy = next((r for r in self.port_rows() if r["port"] == new and r["proto"] == proto), None)
        if busy or new == self.cfg.port:
            raise self.Error(f"a porta {new} já é de {busy['name'] if busy else 'Opsteira'}; escolha outra", 409)
        was = self.engine.status(s["container"])

        def put(a, b) -> None:
            self.db.x("UPDATE service_ports SET host_port=? WHERE service_id=? AND host_port=? AND proto=?", (b, sid, a, proto))
        put(old, new)
        ok, out = self.p.catalog._service_start(s)
        if not ok:
            put(new, old)
            self.p.catalog._service_start(s)
        if was in ("exited", "created"):
            self.engine.container_action(s["container"], "stop")        # estava desligado: continua desligado
        if not ok:
            raise self.Error(f"não consegui trocar a porta; ficou como estava. Motivo: {out}", 500)
        self.db.audit(actor["username"], "servico.porta", s["name"], f"{old} para {new}/{proto}")

    def service_domain(self, actor, sid, domain, port) -> dict[str, Any]:
        """Endereço próprio, com HTTPS, para um serviço instalado. Nada reinicia: quem muda é o proxy."""
        self.require(actor, "admin")
        s = self.p.catalog._svc(sid)
        self.p.catalog._service_free(s)
        domain = self.p.vaults._check_service_domain(domain, sid)
        ports = [p["container_port"] for p in self.db.q("SELECT container_port FROM service_ports WHERE service_id=? AND proto='tcp' ORDER BY host_port", (sid,))]
        if domain and not ports:
            raise self.Error("este serviço não tem uma porta que abra página", 409)
        try:
            port = int(port or ports[0]) if domain else 0
        except (TypeError, ValueError):
            raise self.Error("porta inválida") from None
        if domain and port not in ports:
            raise self.Error("escolha uma das portas do serviço")
        self.db.x("UPDATE services SET domain=?, domain_port=? WHERE id=?", (domain, port, sid))
        ok, out = self.p.machines.sync_proxy()
        if not ok:
            self.db.x("UPDATE services SET domain=?, domain_port=? WHERE id=?", (s["domain"] or "", s["domain_port"] or 0, sid))
            self.p.machines.sync_proxy()
            raise self.Error(f"o proxy recusou a mudança; o endereço ficou como estava: {out[:200]}", 502)
        self.db.audit(actor["username"], "servico.dominio", s["name"], domain or "sem domínio")
        return {"ok": True, "proxy": self.db.setting("proxy_enabled") == "1"}

    def service_domain_check(self, sid, domain) -> dict[str, Any]:
        s = self.p.catalog._svc(sid)
        return self.p.git.domain_steps(domain or s["domain"], s["domain"])

    # ------------------------------------------------------------------ domínios
    def domains_overview(self) -> dict[str, Any]:
        out, free = [], []
        for a in self.db.q("SELECT * FROM apps WHERE kind IN ('web','compose') ORDER BY name"):
            row = {"kind": "app", "id": a["id"], "name": a["name"], "domain": a["domain"], "live": bool(a["current_deployment_id"]), "ports": [], "port": a["container_port"]}
            if a["domain"]:
                cluster = bool(self.p.machines.placements(a, persist=False)[0][0].get("k8s"))
                for domain, leads_to in self.app_domains(a):
                    out.append({**row, "domain": domain, "main": domain == a["domain"], "leads_to": leads_to, "locked": bool(a["access_user"]), "internal": proxymod.is_internal(domain), "cluster": cluster, "cert": self.cert_of(domain)})
            else:
                free.append(row)
        vaults = {r["service_id"] for r in self.db.q("SELECT service_id FROM secret_vaults WHERE service_id IS NOT NULL")}
        for s in self.db.q("SELECT * FROM services ORDER BY name"):
            ports = [p["container_port"] for p in self.db.q("SELECT container_port FROM service_ports WHERE service_id=? AND proto='tcp' ORDER BY host_port", (s["id"],))]
            row = {"kind": "vault" if s["id"] in vaults else "service", "id": s["id"], "name": s["title"] or s["name"], "domain": s["domain"] or "", "live": self.engine.status(s["container"]) == "running", "ports": ports, "port": s["domain_port"] or (ports or [0])[0]}
            if s["domain"]:
                out.append({**row, "internal": proxymod.is_internal(s["domain"]), "cluster": False, "cert": self.cert_of(s["domain"])})
            elif ports and row["kind"] == "service" and not s["is_db"]:
                free.append(row)
        px = self.p.machines.proxy_status()
        px.pop("domains")
        tunnel = self.tunnel_view(fresh=True)
        for r in out:
            r["tunnel"] = r["domain"] in tunnel.get("hosts", [])
        url = self.db.setting("public_url")
        return {"proxy": px, "tunnel": tunnel, "domains": out, "free": free, "panel": {"url": url, "local": local_address(url)}, "lan": self.lan_view()}
