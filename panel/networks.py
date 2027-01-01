"""Redes do Docker na tela Rede: o que é cada uma, quem está nela, criar, remover, ligar e desligar containers.

As redes que o painel cuida (a comum, as de organização e as de aplicação) aparecem, mas só mudam pelas telas donas delas.
Uma ligação feita aqui em algo do painel fica guardada em `network_links`: o container novo de cada publicação entra de novo na rede."""
import ipaddress
import re
from typing import Any

from .area import Area

NET_NAME = re.compile(r"^[a-z0-9][a-z0-9_-]{1,38}[a-z0-9]$")
BUILTIN = ("bridge", "host", "none")
OWNERS = {"app": "a aplicação", "database": "o banco", "service": "o serviço"}
NOT_HOST = re.compile(r"(USER|NAME|PASS|SECRET|TOKEN|DATABASE)\w*$", re.I)      # POSTGRES_USER=postgres não é um endereço


def uses(env, names) -> bool:
    """As variáveis apontam para um destes endereços? Só conta onde cabe um nome de máquina: sozinho, depois de // @ ou , e antes de : ou /."""
    rx = re.compile(r"(?:^|//|[@,\s])(?:" + "|".join(re.escape(n) for n in names) + r")(?=$|[:/,\s?])") if names else None
    return rx is not None and any(not NOT_HOST.search(k) and rx.search(v) or "://" in v and rx.search(v) for k, _, v in (e.partition("=") for e in env))


def host_routes() -> list[Any]:
    """Faixas que este computador já alcança (rede da casa, VPN): uma rede do Docker em cima delas cortaria o acesso."""
    out = []
    try:
        with open("/proc/net/route") as f:
            next(f)
            for line in f:
                c = line.split()
                dest, mask = (int.from_bytes(bytes.fromhex(x)[::-1], "big") for x in (c[1], c[7]))
                if mask:
                    out.append(ipaddress.ip_network((dest, bin(mask).count("1"))))
    except (OSError, ValueError, IndexError):
        pass
    return out


class NetworksMixin(Area):
    routes_reader = staticmethod(host_routes)

    # ------------------------------------------------------------------ ligações guardadas
    def extra_networks(self, kind, ref) -> list[Any]:
        """Redes escolhidas pela pessoa para esta aplicação, banco ou serviço, já conferidas: a que sumiu é recriada se foi feita aqui."""
        want = [r["network"] for r in self.db.q("SELECT network FROM network_links WHERE kind=? AND ref_id=? ORDER BY network", (kind, ref))]
        if not want:
            return []
        there = {n["name"] for n in self.engine.list_networks()}
        for n in self.db.q("SELECT * FROM custom_networks"):
            if n["name"] in want and n["name"] not in there and self.engine.create_network(n["name"], bool(n["internal"]), n["subnet"])[0]:
                there.add(n["name"])
        return [n for n in want if n in there]

    def join_extra_networks(self, kind, ref, container) -> None:
        have = self.engine.container_networks(container)
        for net in self.extra_networks(kind, ref) if have is not None else []:
            if net not in have:
                self.engine.join_net(net, container)

    # ------------------------------------------------------------------ retrato de agora
    def _net_state(self) -> tuple[Any, Any]:
        ok, why = self.engine.available()
        if not ok:
            raise self.Error("o Docker não está respondendo; confira em Diagnóstico", 503, {"detail": str(why)[:300]})
        owners = self.p.machines._owner_map()
        members = self.engine.network_members()
        for c in members:
            c["owner"] = owners.get(c["name"]) or ({"kind": "monitoring", "id": 0, "name": "Monitoramento"} if c["project"] == "monitoring" else None)
        return self.engine.list_networks(), members

    def _describe(self, n):
        """(tipo, nome para ler, para que serve). O que não é do painel diz isso."""
        name = n["name"]
        if name == self.cfg.network:
            return "common", "Rede comum da Opsteira", "Onde ficam as aplicações, os bancos e os serviços sem organização separada."
        if m := re.fullmatch(r"tb-org-(\d+)", name):
            org = self.db.one("SELECT name FROM clients WHERE id=?", (int(m[1]),))
            return "org", f"Organização {org['name']}" if org else "Organização removida", "Rede separada: quem é de fora não alcança."
        if name.startswith("tb-testes"):
            return "app", "Testes das aplicações", "Onde os testes rodam: um não alcança o outro, nem as aplicações."
        if name.startswith("tb-app-"):
            return "app", f"Aplicação {name[7:]}", "Rede só desta aplicação, pedida nas regras de segurança dela."
        if name in BUILTIN:
            return "builtin", {"bridge": "Padrão do Docker", "host": "Rede do próprio computador", "none": "Sem rede"}[name], {
                "bridge": "Onde cai o container criado sem escolher rede. Nela, um não acha o outro pelo nome.",
                "host": "O container usa direto as portas deste computador, sem isolamento.", "none": "O container fica sem rede nenhuma."}[name]
        if mine := self.db.one("SELECT note FROM custom_networks WHERE name=?", (name,)):
            return "custom", name, mine["note"] or "Criada nesta tela."
        if n["project"]:
            app = next((a for a in self.db.q("SELECT name,slug FROM apps WHERE kind='compose'") if f"tb-{a['slug']}" == n["project"]), None)
            if app:
                return "project", f"Interna de {app['name']}", "Liga os serviços desta aplicação entre si. O painel cria e remove junto com ela."
            return "other", name, "Criada pelo Docker Compose do projeto " + n["project"] + "."
        return "other", name, "Criada fora do painel."

    def _net_public(self, n, members) -> tuple[dict[str, Any], list[Any]]:
        kind, title, about = self._describe(n)
        inside = [c for c in members if n["name"] in c["networks"]]
        links = [k for k in self.db.q("SELECT kind,ref_id FROM network_links WHERE network=?", (n["name"],))
                 if not any(c["owner"] and (c["owner"]["kind"], c["owner"]["id"]) == (k["kind"], k["ref_id"]) for c in inside)]
        waiting = [self._ref_name(k["kind"], k["ref_id"]) for k in links]
        removable, why = kind in ("custom", "other") and not inside and not waiting, ""
        if kind in ("common", "org", "app", "project"):
            why = "o painel cuida desta rede"
        elif kind == "builtin":
            why = "faz parte do Docker"
        elif inside or waiting:
            why = "em uso por " + ", ".join([c["name"] for c in inside][:4] + waiting[:4])
        return {"name": n["name"], "kind": kind, "title": title, "about": about, "internal": n["internal"], "driver": n["driver"], "subnet": ", ".join(n["subnets"]),
                "count": len(inside), "running": sum(c["running"] for c in inside), "editable": kind in ("custom", "other"), "removable": removable, "keep_reason": why,
                "org_id": int(n["name"][7:]) if kind == "org" else None, "waiting": waiting, "mixes": self._mixes(n["name"], inside)}, inside

    def _ref_name(self, kind, ref):
        r = self.db.one({"app": "SELECT name FROM apps WHERE id=?", "database": "SELECT name FROM databases WHERE id=?", "service": "SELECT name FROM services WHERE id=?"}[kind], (ref,))
        return r["name"] if r else "?"

    # ------------------------------------------------------------------ separação das organizações
    def _sides(self, c) -> set[Any]:
        return {n for n in c["networks"] if n.startswith("tb-org-")} or {""}

    def _mixes(self, net, inside) -> list[Any]:
        """A rede junta gente de uma organização separada com quem é de fora? Só vale para redes que não são do painel."""
        if self._managed(net) or net in BUILTIN:
            return []
        sides = [self._sides(c) for c in inside if c["name"] != "tb-proxy"]
        if len(sides) < 2 or set.intersection(*sides):
            return []
        return sorted(self._describe({"name": n, "project": ""})[1] for n in set().union(*sides) if n)

    # ------------------------------------------------------------------ consultas
    def networks_overview(self) -> dict[str, Any]:
        nets, members = self._net_state()
        out = [self._net_public(n, members)[0] for n in nets]
        order = ("common", "org", "app", "custom", "project", "other", "builtin")
        out = [n for n in out if n["kind"] != "builtin" or n["count"]]       # as três do Docker só interessam quando alguém está nelas
        return {"networks": sorted(out, key=lambda n: (order.index(n["kind"]), n["title"].lower()))}

    def _find_net(self, nets, name):
        n = next((x for x in nets if x["name"] == name), None)
        if not n:
            raise self.Error("rede não encontrada", 404)
        return n

    def network_view(self, name) -> dict[str, Any]:
        nets, members = self._net_state()
        n, inside = self._net_public(self._find_net(nets, name), members)
        rows = [{"name": c["name"], "image": c["image"], "state": c["state"], "owner": c["owner"], "ip": c["networks"][name]["ip"],
                 "addresses": self._addresses(c, name), "others": sorted(x for x in c["networks"] if x != name), "locked": self._cant_leave(n, c)} for c in inside]
        free = []
        for c in members:
            if name not in c["networks"]:
                why = self._cant_join(n, c)
                free.append({"name": c["name"], "owner": c["owner"], "running": c["running"], "why": why})
        return {**n, "members": sorted(rows, key=lambda r: r["name"]), "candidates": sorted(free, key=lambda r: (bool(r["why"]), r["owner"] is None, r["name"]))}

    @staticmethod
    def _addresses(c, net) -> list[Any]:
        """Os nomes que os vizinhos de rede usam para achar este container. A rede padrão do Docker não resolve nomes."""
        return [] if net in BUILTIN else [c["name"], *[a for a in c["networks"][net]["aliases"] if a != c["name"]]]

    def _cant_join(self, n, c):
        if c["name"] == "tb-proxy":
            return "o proxy entra sozinho nas redes de quem tem domínio"
        if c["mode"] == "host" or c["mode"] == "none" or c["mode"].startswith("container:"):
            return {"host": "usa a rede do próprio computador", "none": "foi criado sem rede"}.get(c["mode"], "usa a rede de outro container")
        if c["owner"] and c["owner"]["kind"] == "app" and "." in c["name"]:
            return f"é um serviço interno de {c['owner']['name']}; ligue o principal"
        return ""

    def _cant_leave(self, n, c) -> str:
        if c["name"] == "tb-proxy":
            return "o proxy entra e sai sozinho"
        if n["kind"] == "builtin" and n["name"] != "bridge":
            return "só muda recriando o container"
        if n["kind"] == "project" or (n["kind"] in ("common", "org", "app") and c["owner"] and c["owner"]["kind"] in OWNERS):
            return "o painel cuida desta ligação"
        return ""

    # ------------------------------------------------------------------ o que deixaria de funcionar
    def _cut(self, members, me, net) -> list[Any]:
        """Quem usa quem, só por esta rede. Enxerga os endereços guardados nas variáveis dos containers."""
        out, left = [], set(me["networks"]) - {net}
        for o in members:
            if o is me or net not in o["networks"] or left & set(o["networks"]) - {"bridge"}:
                continue
            for a, b in ((me, o), (o, me)):
                if uses(a["env"], [*self._addresses(b, net), *filter(None, [b["networks"][net]["ip"]])]):
                    out.append({"from": a["name"], "to": b["name"], "text": f"{a['name']} usa {b['name']}, e esta é a única rede em que os dois se encontram"})
        ports = sorted({p["host_port"] for p in me["ports"]})
        where = f" e a{'s' if len(ports) > 1 else ''} porta{'s' if len(ports) > 1 else ''} {', '.join(map(str, ports))} para{'m' if len(ports) > 1 else ''} de responder" if ports else ""
        if not left:
            out.append({"from": me["name"], "to": "", "text": f"{me['name']} fica sem rede nenhuma: não acessa a internet{where}"})
        elif not self._find_internal(net) and all(self._find_internal(x) for x in left):
            out.append({"from": me["name"], "to": "", "text": f"{me['name']} fica só em rede sem internet{where}"})
        return out

    def _find_internal(self, name) -> bool:
        return any(n["name"] == name and n["internal"] for n in self.engine.list_networks())

    # ------------------------------------------------------------------ mudar
    def network_create(self, actor, d) -> dict[str, Any]:
        self.require(actor, "admin")
        name, note = str(d.get("name", "")).strip().lower(), str(d.get("note") or "").strip()[:200]
        if not NET_NAME.match(name) or name in (*BUILTIN, "default") or name.startswith("tb-"):
            raise self.Error("nome: 3 a 40 letras minúsculas, números, hífen ou sublinhado. Nomes que começam com tb- são do painel", 400, {"field": "name"})
        nets, _ = self._net_state()
        if any(n["name"] == name for n in nets) or name == self.cfg.network:
            raise self.Error("já existe uma rede com esse nome", 409, {"field": "name"})
        subnet = self._check_subnet(str(d.get("subnet") or "").strip(), nets)
        internal = d.get("internal") is True
        ok, out = self.engine.create_network(name, internal, subnet)
        if not ok:
            if "address pools" in out:
                raise self.Error("o Docker não tem mais faixas de endereço livres: remova redes sem uso ou informe uma faixa em Opções avançadas", 409)
            raise self.Error(f"o Docker não criou a rede: {out}", 502)
        self.db.x("INSERT OR REPLACE INTO custom_networks(name,note,internal,subnet,created_by,created_at) VALUES(?,?,?,?,?,strftime('%s','now'))", (name, note, int(internal), subnet, actor["username"]))
        self.db.audit(actor["username"], "rede.criada", name, ("sem internet" if internal else "") + (f" {subnet}" if subnet else ""))
        return {"name": name}

    def _check_subnet(self, text, nets) -> str:
        if not text:
            return ""
        try:
            want = ipaddress.ip_network(text)
        except ValueError:
            raise self.Error("faixa de endereços inválida; use o formato 172.30.0.0/24") from None
        if want.version != 4 or not want.is_private or not 16 <= want.prefixlen <= 28:
            raise self.Error("use uma faixa IPv4 privada entre /16 e /28, por exemplo 172.30.0.0/24")
        for n in nets:
            for s in n["subnets"]:
                if ":" not in s and want.overlaps(ipaddress.ip_network(s, strict=False)):
                    raise self.Error(f"esta faixa bate com a da rede {n['name']} ({s}); escolha outra", 409)
        for r in self.routes_reader():
            if want.overlaps(r):
                raise self.Error(f"este computador já usa {r} para outra rede (a da casa, da empresa ou uma VPN); escolha outra faixa", 409)
        return str(want)

    def network_remove(self, actor, name) -> dict[str, Any]:
        self.require(actor, "admin")
        nets, members = self._net_state()
        n, _ = self._net_public(self._find_net(nets, name), members)
        if not n["removable"]:
            raise self.Error(f"não dá para remover: {n['keep_reason']}", 409)
        ok, out = self.engine.remove_net(name)
        if not ok:
            raise self.Error(f"o Docker não removeu a rede: {out}", 502)
        self.db.x("DELETE FROM custom_networks WHERE name=?", (name,))
        self.db.audit(actor["username"], "rede.removida", name)
        return {"ok": True}

    def _pair(self, name, container) -> tuple[Any, Any, Any, Any]:
        nets, members = self._net_state()
        n, inside = self._net_public(self._find_net(nets, name), members)
        c = next((x for x in members if x["name"] == container), None)
        if not c:
            raise self.Error("container não encontrado", 404)
        return n, inside, members, c

    def _siblings(self, members, c) -> list[Any]:
        """As réplicas de uma aplicação andam juntas."""
        if c["owner"] and c["owner"]["kind"] == "app":
            return [x for x in members if x["owner"] == c["owner"] and "." not in x["name"]]
        return [c]

    def network_connect(self, actor, name, container, force=False) -> dict[str, Any]:
        self.require(actor, "admin")
        n, inside, members, c = self._pair(name, container)
        mine = c["owner"] and c["owner"]["kind"] in OWNERS
        if n["kind"] == "org" or n["kind"] == "app" or n["kind"] == "project" or (n["kind"] == "common" and mine):
            raise self.Error("o painel cuida de quem entra nesta rede. Para juntar containers, crie uma rede", 409)
        if n["kind"] == "builtin":
            raise self.Error("na rede padrão do Docker um container não acha o outro pelo nome; crie uma rede", 409)
        if name in c["networks"]:
            raise self.Error(f"{container} já está nesta rede", 409)
        if why := self._cant_join(n, c):
            raise self.Error(f"{container} não pode entrar: {why}", 409)
        group = [x for x in self._siblings(members, c) if name not in x["networks"]]
        after = self._mixes(name, inside + group)
        if after and not n["mixes"] and not force:
            who = " e ".join(after)
            raise self.Error("esta ligação fura a separação entre organizações", 409, {"problems": [{"text": f"A separação deixa de valer dentro desta rede: containers de {who} e quem é de fora passam a se alcançar"}]})
        done = []
        for x in group:
            alias = [x["service"]] if x["service"] and x["project"] and any(k["name"] == name and k["project"] == x["project"] for k in self.engine.list_networks()) else []
            ok, out = self.engine.join_net(name, x["name"], alias)      # de volta à rede do Compose dele: recupera o nome curto que os vizinhos usam
            if not ok:
                for y in done:
                    self.engine.disconnect_net(name, y)
                raise self.Error(f"o Docker não ligou {x['name']}: {out}", 502)
            done.append(x["name"])
        if mine:
            self.db.x("INSERT OR IGNORE INTO network_links(network,kind,ref_id) VALUES(?,?,?)", (name, c["owner"]["kind"], c["owner"]["id"]))
        self.db.audit(actor["username"], "rede.ligada", name, ", ".join(done) + (" (com aviso ignorado)" if after and not n["mixes"] else ""))
        return {"ok": True}

    def network_disconnect(self, actor, name, container, force=False) -> dict[str, Any]:
        self.require(actor, "admin")
        n, _, members, c = self._pair(name, container)
        if name not in c["networks"]:
            raise self.Error(f"{container} não está nesta rede", 409)
        if why := self._cant_leave(n, c):
            raise self.Error(f"{container} não pode sair: {why}", 409)
        group = [x for x in self._siblings(members, c) if name in x["networks"]]
        problems = [p for x in group for p in self._cut(members, x, name)]
        if problems and not force:
            raise self.Error("isto para de funcionar: " + "; ".join(p["text"] for p in problems[:4]), 409, {"problems": problems})
        for x in group:
            ok, out = self.engine.disconnect_net(name, x["name"])
            if not ok:
                raise self.Error(f"o Docker não desligou {x['name']}: {out}", 502)
        if c["owner"] and c["owner"]["kind"] in OWNERS:
            self.db.x("DELETE FROM network_links WHERE network=? AND kind=? AND ref_id=?", (name, c["owner"]["kind"], c["owner"]["id"]))
        self.db.audit(actor["username"], "rede.desligada", name, ", ".join(x["name"] for x in group) + (" (com avisos ignorados)" if problems else ""))
        return {"ok": True}
