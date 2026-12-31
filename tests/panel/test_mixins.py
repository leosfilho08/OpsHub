"""Os motores e a publicação são montados com partes (mixins): duas com o mesmo nome fazem uma apagar a outra em silêncio. As do painel: test_areas.py."""
import socket

import pytest

from panel.engine import DockerEngine
from panel.kube import KubeEngine
from panel.pipeline import Run
from panel.simulated import SimulatedEngine

from helpers import new_app


@pytest.mark.parametrize("cls", [Run, DockerEngine, KubeEngine, SimulatedEngine])
def test_no_name_is_defined_twice(cls):
    seen = {}
    for part in cls.__mro__[:-1]:
        for name in vars(part):
            if not name.startswith("__"):
                seen.setdefault(name, []).append(part.__name__)
    assert {n: parts for n, parts in seen.items() if len(parts) > 1} == {}


def test_domain_check_with_the_real_name_lookup(panel, admin, repo, monkeypatch):
    app = new_app(panel, admin, repo)
    monkeypatch.setattr(socket, "getaddrinfo", lambda *a, **k: [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("203.0.113.10", 443))])
    panel.public_ip_fn, panel.port_open_fn, panel.tls_fn = lambda: "203.0.113.10", lambda p: True, lambda d, ip: {"ok": True, "days": 60}
    dns = [s for s in panel.domain_check(app, "app.exemplo.com.br")["steps"] if s["key"] == "dns"][0]
    assert dns["ok"] is True and "203.0.113.10" in dns["detail"]
