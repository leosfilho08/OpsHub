"""Fila distribuída com Redis e Docker de verdade: outra máquina testa e constrói, e o painel publica a imagem que ela devolve."""
import os
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest

from conftest import docker, page
from panel.farm import Farm
from panel.redislink import Lost, Redis
from panel.vault import Vault
from test_publish import get, wait_for

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def queue(panel, tag, ports):
    """Um Redis com senha, e o painel ligado a ele."""
    port, name = ports + 1900, f"tb-redis-{tag}"
    docker("run", "-d", "--name", name, "-p", f"127.0.0.1:{port}:6379", "redis:7-alpine", "redis-server", "--requirepass", "se:nha", "--save", "")
    panel.cfg.redis_url, panel.cfg.queue_key = f"redis://:se%3Anha@127.0.0.1:{port}/2", Vault.generate_key()
    panel.farm = Farm(panel.cfg)
    wait_for(lambda: answers(panel.cfg.redis_url), 30)
    yield panel
    docker("rm", "-f", "-v", name)


def answers(url):
    try:
        return Redis(url)("PING")
    except Lost:
        return False


@pytest.fixture
def machine(queue, tmp_path):
    """Liga uma máquina de build como em um servidor à parte: outro processo, só com as duas variáveis."""
    procs = []

    def start(name="maquina-1", key=""):
        env = {**os.environ, "PANEL_REDIS_URL": queue.cfg.redis_url, "PANEL_QUEUE_KEY": key or queue.cfg.queue_key, "PANEL_BUILDER_NAME": name, "TMPDIR": str(tmp_path)}
        procs.append(subprocess.Popen([sys.executable, "-m", "panel", "builder"], cwd=ROOT, env=env))
        return procs[-1]
    yield start
    for p in procs:
        p.kill()
        p.wait()


def ready(panel, n=1):
    wait_for(lambda: len(panel.farm.machines()) == n, 30)


def publish(panel, admin, repo, tag, **over):
    aid = panel.create_app(admin, {"name": f"longe-{tag}", "repo_url": str(repo.path), "container_port": 3000, "health_path": "/health", "trivy": False, **over})
    return aid, panel.start_deploy("teste", aid)


def ended(panel, did, seconds=180):
    assert panel.wait_idle(seconds)
    d = panel.deployment_view(did)
    return d, {s["name"]: s["log"] or "" for s in d["stages"]}


def test_another_machine_builds_and_the_panel_publishes(queue, machine, admin, repo, tag):
    panel = queue
    machine()
    ready(panel)
    # a etapa cria um arquivo, e o build o usa: os dois precisam acontecer na mesma pasta, lá
    text = (repo.path / "Dockerfile").read_text().replace("HEALTHCHECK", "COPY gerado.txt /\nRUN grep -q feito /gerado.txt\nHEALTHCHECK", 1)
    repo.commit("usa o que o teste criou", Dockerfile=text)
    aid, did = publish(panel, admin, repo, tag, test_image="busybox:1.36", test_command="echo feito > gerado.txt")
    d, logs = ended(panel, did)
    assert d["status"] == "success", logs
    assert "(em maquina-1)" in logs["test"] and "em maquina-1, e a imagem chegou aqui" in logs["build"]
    port = panel.db.one("SELECT host_port FROM replicas WHERE app_id=?", (aid,))["host_port"]
    assert wait_for(lambda: get(port)) == "v1"
    assert not (panel.cfg.repos_dir / f"longe-{tag}" / "gerado.txt").exists()          # aqui nada rodou
    assert "tb-maquina" not in docker("images", "--format", "{{.Repository}}")
    left = Redis(panel.cfg.redis_url)("KEYS", "*")
    assert all(b":maquina:" in k for k in left)                                        # nada ficou no Redis

    page(repo, "v2")
    repo.commit("teste que falha", **{"n.txt": "x"})
    panel.db.x("UPDATE apps SET test_command='echo ruim; exit 3' WHERE id=?", (aid,))
    d, logs = ended(panel, panel.start_deploy("teste", aid))
    assert d["status"] == "failed" and "ruim" in logs["test"] and get(port) == "v1"


def test_machine_dies_and_the_panel_finishes(queue, machine, admin, repo, tag, monkeypatch):
    monkeypatch.setattr("panel.redislink.ALIVE_SECONDS", 4)
    panel, proc = queue, machine()
    ready(panel)
    text = (repo.path / "Dockerfile").read_text().replace("HEALTHCHECK", f"COPY gerado.txt /\nRUN sleep 6 && echo {tag}\nHEALTHCHECK", 1)
    repo.commit("build demorado", Dockerfile=text)
    aid, did = publish(panel, admin, repo, tag, test_image="busybox:1.36", test_command="echo feito > gerado.txt")
    wait_for(lambda: any(s["name"] == "build" and s["status"] == "running" for s in panel.deployment_view(did)["stages"]), 60)
    time.sleep(2)
    proc.send_signal(signal.SIGKILL)
    d, logs = ended(panel, did)
    assert d["status"] == "success", logs
    assert "maquina-1 parou de responder; continuando neste servidor" in logs["build"]


def test_panel_builds_when_nobody_can(queue, machine, admin, repo, tag):
    panel = queue
    machine("intrusa", key=Vault.generate_key())             # outra chave: não vê a fila, e o painel não a vê
    time.sleep(2)
    assert panel.farm.machines() == []
    _, did = publish(panel, admin, repo, tag)
    d, logs = ended(panel, did)
    assert d["status"] == "success" and "(em " not in logs["build"]
    docker("rm", "-f", "-v", f"tb-redis-{tag}")               # o Redis caiu
    page(repo, "v2")
    d, logs = ended(panel, panel.start_deploy("teste", d["app_id"]))
    assert d["status"] == "success", logs


def test_machine_without_the_test_image(queue, machine, admin, repo, tag, monkeypatch):
    """O que falta na máquina não vira erro da aplicação: o painel tem a imagem de teste e continua."""
    ref = f"so-aqui/{tag}:1"
    docker("tag", "busybox:1.36", ref)
    bin_ = Path(os.environ.get("TMPDIR", "/tmp")) / f"docker-{tag}"
    bin_.mkdir()
    real = subprocess.run(["which", "docker"], capture_output=True, text=True).stdout.strip()
    (bin_ / "docker").write_text(f'#!/bin/sh\ncase "$*" in "image inspect {ref}"|"pull --quiet {ref}") echo sem acesso; exit 1;; esac\nexec {real} "$@"\n')
    (bin_ / "docker").chmod(0o755)
    path = os.environ["PATH"]
    monkeypatch.setenv("PATH", f"{bin_}:{path}")
    machine()
    monkeypatch.setenv("PATH", path)
    ready(queue)
    _, did = publish(queue, admin, repo, tag, test_image=ref, test_command="echo feito")
    d, logs = ended(queue, did)
    assert d["status"] == "success" and "não conseguiu baixar a imagem" in logs["test"] and "continuando neste servidor" in logs["test"], logs
    shutil.rmtree(bin_)
    docker("rmi", ref)
