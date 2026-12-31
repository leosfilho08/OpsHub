"""Os motores e a publicação são montados com partes (mixins): duas com o mesmo nome fazem uma apagar a outra em silêncio. As do painel: test_areas.py."""
import ast
import inspect
import socket
from pathlib import Path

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


@pytest.mark.parametrize("cls", [Run, DockerEngine, KubeEngine, SimulatedEngine])
def test_every_name_used_by_a_part_exists_in_the_whole(cls):
    """A conferência dos tipos aceita qualquer `self.x` dentro de uma parte (panel/part.py), porque lê uma parte por vez."""
    used, has = {}, set(dir(cls))
    for part in cls.__mro__[:-1]:
        body = ast.parse(Path(inspect.getsourcefile(part)).read_text()).body
        tree = next(c for c in body if isinstance(c, ast.ClassDef) and c.name == part.__name__)
        inner = {n for c in ast.walk(tree) if isinstance(c, ast.ClassDef) and c is not tree for n in ast.walk(c)}      # o `self` delas é outro
        for n in set(ast.walk(tree)) - inner:
            if isinstance(n, ast.Attribute) and ast.unparse(n.value) == "self":
                if isinstance(n.ctx, ast.Store):
                    has.add(n.attr)
                else:
                    used.setdefault(n.attr, f"{part.__name__}:{n.lineno}")
    assert {name: where for name, where in used.items() if name not in has} == {}


def test_domain_check_with_the_real_name_lookup(panel, admin, repo, monkeypatch):
    app = new_app(panel, admin, repo)
    monkeypatch.setattr(socket, "getaddrinfo", lambda *a, **k: [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("203.0.113.10", 443))])
    panel.public_ip_fn, panel.port_open_fn, panel.tls_fn = lambda: "203.0.113.10", lambda p: True, lambda d, ip: {"ok": True, "days": 60}
    dns = [s for s in panel.domain_check(app, "app.exemplo.com.br")["steps"] if s["key"] == "dns"][0]
    assert dns["ok"] is True and "203.0.113.10" in dns["detail"]
