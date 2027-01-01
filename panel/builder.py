"""Máquina de build: `python3 -m panel builder`. Pega publicações da fila no Redis, testa, constrói e devolve a imagem ao painel.

Precisa só do Docker, do Python com a biblioteca `cryptography` e das duas variáveis do painel: PANEL_REDIS_URL e PANEL_QUEUE_KEY. Não abre
porta nenhuma e não conhece o banco nem os segredos das aplicações."""
import contextlib
import json
import os
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import uuid
from collections.abc import Iterator
from pathlib import Path
from typing import Any

from .engine import DockerEngine
from .redislink import ALIVE_SECONDS, Channel, Lost, Redis, Sealer
from .vault import Vault, VaultError
from .workqueue import Postponed, WorkQueue, free_memory_mb


def say(text) -> None:
    print(text, flush=True)


class Session:
    """Uma publicação, do código recebido à imagem devolvida."""

    def __init__(self, engine, channel, folder) -> None:
        self.engine, self.channel, self.folder = engine, channel, Path(folder)
        self.source, self.tested = self.folder / "codigo", ""

    def run(self, name) -> None:
        self.channel.send({"name": name})
        while (ask := self.channel.recv())["op"] != "fim":
            {"codigo": self._source, "testes": self._tests, "build": self._build}[ask["op"]](ask)

    def _source(self, _) -> None:
        self.source.mkdir()
        with subprocess.Popen(["tar", "-xzp", "-C", str(self.source)], stdin=subprocess.PIPE) as tar:
            self.channel.recv_file(tar.stdin)
        if tar.returncode:
            raise OSError("o código não chegou inteiro")

    @contextlib.contextmanager
    def _login(self, ask) -> Iterator[Any]:
        """O acesso ao registry vale só durante o pedido."""
        folder = self.folder / "login"
        if not ask["login"]:
            yield None
            return
        folder.mkdir(mode=0o700)
        try:
            (folder / "config.json").write_text(ask["login"])
            yield str(folder)
        finally:
            shutil.rmtree(folder, ignore_errors=True)

    def _tests(self, ask) -> None:
        if not self.engine.image_exists(ask["image"]):
            with self._login(ask) as config:
                ok, out = self.engine.pull(ask["image"], config=config)
            if not ok:                      # o problema é desta máquina, e não do código: o painel tenta
                self.channel.send({"ok": False, "missing": out})
                return
        self.tested = ask["image"]
        ok, out = self.engine.run_tests(ask["image"], ask["command"], str(self.source), ask["workdir"], name=f"tb-maquina-{uuid.uuid4().hex[:8]}")
        self.channel.send({"ok": ok, "out": out})

    def clean(self) -> None:
        """O que os testes criaram pertence ao root do container, e só um container apaga."""
        if self.tested:
            self.engine._run(["run", "--rm", "--user", "0", "--entrypoint", "sh", "-v", f"{self.folder}:/tudo:z", self.tested, "-c", "rm -rf /tudo/codigo"], timeout=120)

    def _build(self, ask) -> None:
        ref = f"tb-maquina:{uuid.uuid4().hex[:12]}"         # o nome de verdade quem dá é o painel, quando a imagem chega
        with self._login(ask) as config:
            ok, out = self.engine.build(ref, self.source / ask["context"], self.source / ask["dockerfile"], ask["args"], config=config, cache_ref=ask["cache"], target=ask["target"])
        self.channel.send({"ok": ok, "out": out, "ref": ref})
        if not ok:
            return
        try:
            with subprocess.Popen(["docker", "save", ref], stdout=subprocess.PIPE) as save, subprocess.Popen(["gzip", "-1"], stdin=save.stdout, stdout=subprocess.PIPE) as pack:
                save.stdout.close()      # type: ignore[union-attr]
                try:
                    self.channel.send_file(pack.stdout)
                except Lost:
                    save.kill()
                    pack.kill()
                    raise
        finally:
            self.engine.remove_image(ref)           # as camadas ficam no cache do Docker para o próximo build


class Builder:
    def __init__(self, cfg, engine=None) -> None:
        self.cfg, self.engine = cfg, engine or DockerEngine(host=os.environ.get("DOCKER_HOST") or None)
        self.sealer, self.redis = Sealer(cfg.queue_key), Redis(cfg.redis_url)
        self.name, self.id = cfg.builder_name or socket.gethostname(), uuid.uuid4().hex[:8]
        self.stop, self.doing, self.threads = threading.Event(), 0, []
        self.work = WorkQueue(cfg.build_memory_mb, self.stop)
        self.mu = threading.Lock()

    def announce(self) -> None:
        key, up = f"{self.sealer.space}:maquina:{self.id}", None
        me = Redis(self.cfg.redis_url)
        while not self.stop.is_set():
            info = {"name": self.name, "doing": self.doing, "free_mb": (free_memory_mb() or (0, 0))[0]}
            try:
                me("SET", key, self.sealer.seal(json.dumps(info).encode(), key), "EX", ALIVE_SECONDS)
                if not up:
                    say(f"{self.name}: ligada à fila")
                up = True
            except Lost as e:
                if up is not False:
                    say(f"{self.name}: {e}; tentando de novo")
                up = False
            self.stop.wait(ALIVE_SECONDS / 4)
        with contextlib.suppress(Lost):
            me("DEL", key)

    def _next(self) -> None:
        """Espera memória livre e só então tira uma publicação da lista: o que esta máquina não consegue fazer agora fica para outra."""
        ticket, redis, where = uuid.uuid4().hex, Redis(self.cfg.redis_url), f"{self.sealer.space}:fila"
        with contextlib.suppress(Postponed), self.work.turn(ticket, lambda why: None):
            while not self.stop.is_set():
                try:
                    hit = redis("BLPOP", where, 1, wait=1)
                except Lost:
                    self.stop.wait(3)
                    continue
                if hit:
                    self._spawn()
                    self.work.starting(ticket)
                    self._do(hit[1], where)
                    return
        redis.close()

    def _do(self, job, where) -> None:
        with self.mu:
            self.doing += 1
        try:
            sid = self.sealer.open(job, where).decode()
            if not self.redis("EXISTS", f"{self.sealer.space}:{sid}:painel"):
                return                          # o painel já fez, ou caiu
            channel = Channel(self.cfg.redis_url, self.sealer, sid, "maquina", "painel")
            try:
                with tempfile.TemporaryDirectory(prefix="opsteira-build-", ignore_cleanup_errors=True) as folder:
                    session = Session(self.engine, channel, folder)
                    try:
                        session.run(self.name)
                    finally:
                        session.clean()
            finally:
                channel.close()
            say(f"{self.name}: publicação {sid[:8]} entregue")
        except (Lost, OSError, KeyError, ValueError) as e:
            say(f"{self.name}: publicação interrompida: {e}")
        finally:
            with self.mu:
                self.doing -= 1

    def _spawn(self) -> None:
        if not self.stop.is_set():
            t = threading.Thread(target=self._next, daemon=True)
            self.threads.append(t)
            t.start()

    def run(self) -> int:
        ok, out = self.engine.available()
        if not ok:
            say(f"o Docker desta máquina não responde: {out}")
            return 1
        teller = threading.Thread(target=self.announce, daemon=True)
        teller.start()
        self._spawn()
        self.stop.wait()
        teller.join(5)
        for t in self.threads:              # o que já começou termina
            t.join(600)
        return 0


def main(args):
    from .config import Config
    if args == ["--key"]:
        print(Vault.generate_key())
        return 0
    cfg = Config()
    if not cfg.redis_url or not cfg.queue_key:
        print("Defina PANEL_REDIS_URL e PANEL_QUEUE_KEY, iguais às do painel.", file=sys.stderr)
        return 1
    try:
        b = Builder(cfg)
    except (ValueError, VaultError) as e:
        print(e, file=sys.stderr)
        return 1
    for s in (signal.SIGTERM, signal.SIGINT):
        signal.signal(s, lambda *_: b.stop.set())
    return b.run()
