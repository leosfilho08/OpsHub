"""Leitura do consumo pelo socket do Docker: contas, containers novos, Docker antigo e volta para o comando."""
import json
import re
import socketserver
import threading
from types import SimpleNamespace
from http.server import BaseHTTPRequestHandler

import pytest

from panel import dockersock
from panel.dockersock import ContainerStats, used_mb
from panel.engine import DockerEngine


class FakeDocker:
    def __init__(self, path):
        self.cpu, self.version, self.calls, outer = {"loja": 0, "api": 0}, "1.47", [], self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                outer.calls.append(self.path)
                m = re.match(r"/containers/id-(\w+)/stats\?stream=false&one-shot=1$", self.path)
                if m:
                    body = {"cpu_stats": {"cpu_usage": {"total_usage": outer.cpu[m[1]]}}, "memory_stats": {"usage": 50 << 20, "stats": {"inactive_file": 10 << 20}}} if m[1] in outer.cpu else {}
                else:
                    body = [{"Id": f"id-{n}", "Names": [f"/{n}"]} for n in ("loja", "api")]
                data = json.dumps(body).encode()
                self.send_response(200 if body else 404)
                self.send_header("Api-Version", outer.version)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def log_message(self, *a):
                pass

            def address_string(self):
                return "local"
        self.srv = socketserver.ThreadingUnixStreamServer(str(path), Handler)
        self.srv.daemon_threads = True
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()


@pytest.fixture
def docker(tmp_path, monkeypatch):
    clock = [1000.0]
    # só o módulo testado usa este relógio: outra parte do painel dormindo em segundo plano não pode adiantá-lo
    monkeypatch.setattr(dockersock, "time", SimpleNamespace(monotonic=lambda: clock[0], sleep=lambda s: clock.__setitem__(0, clock[0] + s)))
    d = FakeDocker(tmp_path / "docker.sock")
    d.clock, d.path = clock, str(tmp_path / "docker.sock")
    yield d
    d.srv.shutdown()
    d.srv.server_close()


def test_cpu_is_the_average_since_the_previous_reading(docker):
    stats = ContainerStats(docker.path)
    assert stats.read() == {"loja": (0.0, 40.0), "api": (0.0, 40.0)}              # a primeira vez mede duas vezes seguidas
    docker.clock[0] += 15
    docker.cpu.update(loja=int(7.5e9), api=int(30e9))
    first = len(docker.calls)
    assert stats.read() == {"loja": (50.0, 40.0), "api": (200.0, 40.0)}           # 7,5 s de CPU em 15 s: metade de um núcleo
    assert len(docker.calls) - first == 3                                         # uma lista e uma medida por container
    assert stats.read()["api"] == (200.0, 40.0) and len(docker.calls) - first == 3          # logo em seguida: a mesma leitura


def test_a_container_that_leaves_or_restarts_does_not_break_the_reading(docker):
    stats = ContainerStats(docker.path)
    docker.cpu.update(loja=int(9e9))
    stats.read()
    docker.clock[0] += 10
    docker.cpu["loja"] = 0                                                        # reiniciou: o contador voltou ao começo
    docker.cpu.pop("api")                                                         # saiu do ar entre a lista e a medida
    assert stats.read() == {"loja": (0.0, 40.0)}


def test_memory_follows_docker_stats():
    assert used_mb({"usage": 100 << 20, "stats": {"total_inactive_file": 30 << 20, "inactive_file": 1}}) == 70      # cgroup v1
    assert used_mb({"usage": 10 << 20, "stats": {"inactive_file": 30 << 20}}) == 10 and used_mb({}) == 0


def test_old_docker_or_no_socket_goes_back_to_the_command(docker, monkeypatch):
    asked = []

    def run(self, args, **kw):
        asked.append(args[0])
        return (0, "unix://" + docker.path) if args[0] == "context" else (0, '{"CPUPerc":"3.5%","MemUsage":"12MiB / 1GiB","Name":"loja"}')
    monkeypatch.setattr(DockerEngine, "_run", run)
    e = DockerEngine()
    assert e.stats()["loja"] == (0.0, 40.0) and asked == ["context"]
    docker.version = "1.40"
    docker.clock[0] += 5
    assert e.stats() == {"loja": (3.5, 12.0)}
    e = DockerEngine()
    docker.path = "/nao/existe.sock"
    assert e.stats() == {"loja": (3.5, 12.0)}
    asked.clear()
    assert DockerEngine(host="ssh://a@b").stats() == {"loja": (3.5, 12.0)} and asked == ["stats"]     # servidor remoto: sempre pelo comando
