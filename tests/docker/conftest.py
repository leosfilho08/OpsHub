"""Testes com Docker de verdade: o painel inteiro cria, publica, copia e apaga containers reais.

Ficam fora do `pytest` comum (pytest.ini), porque baixam imagens e ocupam a máquina. Para rodar: python -m pytest tests/docker -n 2
Tudo o que é criado leva um código sorteado no nome, e só o que tem esse código é apagado no fim. Sem Docker, os testes são pulados;
no GitHub, OPSTEIRA_REAL_DOCKER=1 faz a falta do Docker virar erro."""
import os
import socket
import subprocess
import sys
import time
import uuid
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(ROOT / "tests" / "panel")]

from helpers import ADMIN_PW, Repo  # noqa: E402
from panel.config import Config  # noqa: E402
from panel.engine import DockerEngine  # noqa: E402
from panel.service import Panel  # noqa: E402

REQUIRED = os.environ.get("OPSTEIRA_REAL_DOCKER") == "1"


def docker(*args, timeout=120):
    r = subprocess.run(["docker", *args], capture_output=True, text=True, timeout=timeout)
    return (r.stdout + r.stderr).strip()


def in_box(name, command):
    """Roda um comando de shell dentro do container e devolve o que ele escreveu."""
    return docker("exec", name, "sh", "-c", command)


@pytest.fixture(scope="session", autouse=True)
def _needs_docker():
    ok, why = DockerEngine().available()
    if not ok:
        (pytest.fail if REQUIRED else pytest.skip)(f"sem Docker: {why}")


@pytest.fixture(autouse=True)
def _offline_devsecops(monkeypatch):
    """A busca de falhas conhecidas depende de sites de fora e tem os próprios testes; aqui o assunto é o Docker."""
    from panel import devsecops, secops

    def boom(*a, **k):
        raise OSError("offline nos testes")
    monkeypatch.setattr(devsecops, "http_transport", boom)
    monkeypatch.setattr(secops.SecOpsMixin, "external_scan_fn", staticmethod(lambda repo: ([], [])))


@pytest.fixture
def tag():
    """O código deste teste, que entra no nome de tudo o que ele cria. No fim, some o que tiver o código, e só isso."""
    code = "t" + uuid.uuid4().hex[:7]
    yield code
    for what, find, drop in (("container", ["ps", "-aq", "--filter", f"name={code}"], ["rm", "-f", "-v"]), ("volume", ["volume", "ls", "-q", "--filter", f"name={code}"], ["volume", "rm", "-f"]),
                             ("imagem", ["images", "-q", "--filter", f"reference=*/*{code}*", "--filter", f"reference=*/{code}/*"], ["rmi", "-f"]), ("rede", ["network", "ls", "-q", "--filter", f"name={code}"], ["network", "rm"])):
        found = sorted(set(docker(*find).split()))
        if found:
            docker(*drop, *found)


@pytest.fixture
def ports():
    """Uma faixa de portas para cada processo do pytest-xdist: dois painéis no mesmo Docker disputariam as mesmas."""
    worker = os.environ.get("PYTEST_XDIST_WORKER", "gw0")[2:]
    return 24000 + int(worker) % 4 * 2000


@pytest.fixture
def panel(tmp_path, tag, ports, monkeypatch):
    monkeypatch.setenv("PANEL_ADMIN_PASSWORD", ADMIN_PW)
    cfg = Config(data_dir=tmp_path / "data", allow_local_repos=True, background=False, network=f"rede-{tag}", port_base=ports, temp_port_base=ports + 400)
    p = Panel(cfg, DockerEngine(network=cfg.network))
    p.health_timeout, p.worker_grace = 20, 2
    p.db.set_setting("port_ranges", f'{{"databases": [{ports + 800}, {ports + 999}], "services": [{ports + 1000}, {ports + 1199}]}}')
    p.engine.ensure_network()
    return p


@pytest.fixture
def admin(panel):
    return panel.auth(panel.login("admin", ADMIN_PW)[0])


@pytest.fixture
def repo(tmp_path):
    """Um site pequeno servido pelo busybox: o build leva um segundo e a página diz a versão. O `trap` faz ele sair na hora quando o Docker pede."""
    r = Repo(tmp_path / "origem")
    r.commit("site", **{"Dockerfile": 'FROM busybox:1.36\nCOPY www /www\nHEALTHCHECK --interval=1s CMD true\nUSER nobody\nCMD ["sh", "-c", "trap \'exit 0\' TERM; httpd -f -p 3000 -h /www & wait"]\n'})
    (r.path / "www").mkdir()
    page(r, "v1")
    return r


def page(repo, text, health="ok"):
    """Uma versão nova do site. Sem `health`, a versão sobe e nunca fica saudável."""
    (repo.path / "www" / "index.html").write_text(text)
    (repo.path / "www" / "health").unlink(missing_ok=True)
    if health:
        (repo.path / "www" / "health").write_text(health)
    return repo.commit(text)


@pytest.fixture
def shelf(tag, tmp_path):
    """Um registry só deste teste; devolve uma função que publica nele um conteúdo novo com o mesmo nome."""
    name, port = f"{tag}-registry", docker_port()
    docker("run", "-d", "--name", name, "-p", f"127.0.0.1:{port}:5000", "registry:2")
    ref = f"localhost:{port}/{tag}/app:1"

    def publish(dockerfile):
        (tmp_path / "Dockerfile").write_text(dockerfile)
        docker("build", "--provenance=false", "-t", f"{ref}-obra", str(tmp_path))
        docker("tag", f"{ref}-obra", ref)
        for _ in range(20):
            if "digest:" in docker("push", ref):
                break
            time.sleep(0.5)
        else:
            raise AssertionError(docker("push", ref))
        docker("rmi", ref, f"{ref}-obra")
        return ref
    yield publish


def docker_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]
