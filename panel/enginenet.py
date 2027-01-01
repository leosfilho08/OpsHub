"""Parte do motor Docker que lê e muda redes: quem está em cada uma, com que endereço, e que portas cada container usa."""
import json
from typing import Any

from . import legacy
from .part import Part


def first_json(out):
    """O `docker inspect` de vários itens devolve o que achou e, se algum sumiu no caminho, um erro depois. Aproveita a lista."""
    try:
        return json.JSONDecoder().raw_decode(out.lstrip())[0] or []
    except ValueError:
        return []


def _ports(c, running) -> list[Any]:
    """Ligado: as portas que o Docker abriu. Parado: as que ele vai pedir quando ligar."""
    table = ((c.get("NetworkSettings") or {}).get("Ports") if running else (c.get("HostConfig") or {}).get("PortBindings")) or {}
    out = {}
    for target, binds in table.items():
        inner, _, proto = target.partition("/")
        for b in binds or []:
            if str(b.get("HostPort", "")).isdigit() and int(b["HostPort"]):
                port, ip = int(b["HostPort"]), b.get("HostIp") or "0.0.0.0"  # nosec B104 - leitura, não escuta
                out.setdefault((port, proto, "0.0.0.0" if ip == "::" else ip), {"ip": "0.0.0.0" if ip == "::" else ip, "host_port": port, "container_port": int(inner), "proto": proto or "tcp"})  # nosec B104
    return [out[k] for k in sorted(out)]


class NetworksCliMixin(Part):
    def _inspect_all(self, ls, inspect):
        rc, out = self._run(ls, timeout=30)
        ids = out.split() if rc == 0 else []
        return first_json(self._run([*inspect, *ids], timeout=60)[1]) if ids else []

    def _marked(self, kind, key) -> list[Any]:
        """Containers (ps), volumes ou redes que o painel marcou com `key`, com o nome de hoje ou um antigo."""
        ls = {"ps": ["ps", "-aq"], "volume": ["volume", "ls", "-q"], "network": ["network", "ls", "--format", "{{.Name}}"]}[kind]
        found = [self._run([*ls, "--filter", f"label={mark}=1"], timeout=30) for mark in legacy.marks(key)]
        return list(dict.fromkeys(x for rc, out in found if rc == 0 for x in out.split()))

    def list_networks(self) -> list[Any]:
        """[{name, driver, internal, subnets, project, custom}]"""
        res = []
        for n in self._inspect_all(["network", "ls", "-q"], ["network", "inspect"]):
            labels = n.get("Labels") or {}
            res.append({"name": n.get("Name", ""), "driver": n.get("Driver", ""), "internal": bool(n.get("Internal")),
                        "subnets": [x["Subnet"] for x in (n.get("IPAM") or {}).get("Config") or [] if x.get("Subnet")],
                        "project": labels.get("com.docker.compose.project", ""), "custom": legacy.label(labels, "custom") == "1"})
        return res

    def network_members(self) -> list[Any]:
        """Todos os containers, inclusive parados. `env` serve só para o painel descobrir quem usa quem; nunca vai para a tela."""
        res = []
        for c in self._inspect_all(["ps", "-aq"], ["inspect"]):
            conf, state = c.get("Config") or {}, (c.get("State") or {}).get("Status", "")
            labels, running = conf.get("Labels") or {}, state in ("running", "paused", "restarting")
            nets = (c.get("NetworkSettings") or {}).get("Networks") or {}
            short = c.get("Id", "")[:12]
            res.append({"name": c.get("Name", "").lstrip("/"), "state": state, "running": running, "image": conf.get("Image", ""), "env": conf.get("Env") or [],
                        "project": labels.get("com.docker.compose.project", ""), "service": labels.get("com.docker.compose.service", ""),
                        "mode": (c.get("HostConfig") or {}).get("NetworkMode", ""),
                        "networks": {k: {"ip": v.get("IPAddress") or "", "aliases": sorted(set(v.get("Aliases") or []) - {short})} for k, v in nets.items()}, "ports": _ports(c, running)})
        return res

    def join_net(self, net, container, aliases=()):
        """Liga a mais uma rede sem trocar a principal: assim as portas publicadas não piscam. Docker antes do 28 não tem a opção e oscila um instante."""
        names = [x for a in aliases for x in ("--alias", a)]
        rc, out = self._run(["network", "connect", "--gw-priority", "-1", *names, net, container], timeout=20)
        if rc != 0 and "gw-priority" in out:
            return self.connect_net(net, container, aliases)
        return rc == 0 or "already exists" in out, out.strip()[-200:]

    def create_network(self, name, internal=False, subnet="") -> tuple[bool, Any]:
        rc, out = self._run(["network", "create", "--label", "opsteira.custom=1", *(["--internal"] if internal else []), *(["--subnet", subnet] if subnet else []), name], timeout=30)
        return rc == 0, out.strip()[-300:]
