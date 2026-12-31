"""Fila distribuída, do lado do painel: outras máquinas (builder.py) testam e constroem, e devolvem a imagem pronta.

Só existe com PANEL_REDIS_URL e PANEL_QUEUE_KEY. A publicação vai para uma lista no Redis, e pega quem tiver memória livre primeiro. Se ninguém
pegar em poucos segundos, o painel tira da lista e constrói aqui, na vez dela. O banco continua só no painel: as máquinas recebem o código, o
comando e o Dockerfile, e nada mais."""
import contextlib
import json
import re
import subprocess
import tempfile
import time
import uuid
from pathlib import Path
from typing import Any

from .imagetrust import BUILT
from .logs import get_logger
from .redislink import Channel, Lost, Redis, Sealer
from .vault import VaultError

PREFER_SECONDS = 3           # quanto uma máquina livre tem para pegar a publicação antes de o painel fazer
PICKED_SECONDS = 15          # quem tirou da lista e não apareceu depois disto caiu no caminho
IMAGE_SECONDS = 1800


class Farm:
    def __init__(self, cfg) -> None:
        self.url, self.on = cfg.redis_url, bool(cfg.redis_url)
        self.log = get_logger(cfg.logs_dir, "panel")
        if self.on:
            try:
                self.sealer, self.redis = Sealer(cfg.queue_key), Redis(self.url)
            except ValueError as e:
                raise VaultError(str(e)) from None

    def machines(self) -> list[Any]:
        """[{"name", "free_mb", "doing"}] das que deram sinal agora há pouco."""
        out, cursor = [], b"0"
        while True:
            cursor, keys = self.redis("SCAN", cursor, "MATCH", f"{self.sealer.space}:maquina:*", "COUNT", 200)
            for k in keys:
                blob = self.redis("GET", k)
                if blob:
                    out.append(json.loads(self.sealer.open(blob, k.decode())))
            if cursor == b"0":
                return sorted(out, key=lambda m: m["name"])

    def offer(self):
        """Põe na fila das máquinas. None se não há nenhuma, ou se o Redis não responde: o painel segue sozinho."""
        if not self.on:
            return None
        try:
            return Offer(self) if self.machines() else None
        except Lost as e:
            self.log.warning("fila distribuída fora do ar, construindo aqui: %s", e)
            return None


class Offer:
    """Uma publicação oferecida às máquinas. workqueue.py pergunta se alguém pegou enquanto a vez daqui não chega."""

    def __init__(self, farm) -> None:
        self.farm, self.sid, self.name = farm, uuid.uuid4().hex, ""
        self.list = f"{farm.sealer.space}:fila"
        self.job = farm.sealer.seal(self.sid.encode(), self.list)
        self.since, self.gone_at, self.dead = time.monotonic(), 0.0, False
        self.channel = Channel(farm.url, farm.sealer, self.sid, "painel", "maquina")
        farm.redis("RPUSH", self.list, self.job)

    def taken(self) -> bool:
        """Uma máquina começou? Falso para sempre depois que a publicação ficou com o painel."""
        if self.dead:
            return False
        try:
            if self.farm.redis("EXISTS", f"{self.channel.base}:maquina"):
                self.name = self.channel.recv()["name"]
                return True
        except Lost:
            self.drop()
        return False

    def waiting(self) -> bool:
        """O painel ainda deve esperar por uma máquina antes de fazer ele mesmo?"""
        return not self.dead and time.monotonic() - self.since < PREFER_SECONDS

    def withdraw(self):
        """Tira da lista para construir aqui. Falso se uma máquina acabou de pegar: aí vale esperar ela aparecer."""
        if self.dead:
            return True
        try:
            if not self.gone_at and self.farm.redis("LREM", self.list, 1, self.job):
                self.drop()
                return True
        except Lost:
            self.drop()
            return True
        self.gone_at = self.gone_at or time.monotonic()
        if time.monotonic() - self.gone_at > PICKED_SECONDS:
            self.drop()
        return self.dead

    def drop(self) -> None:
        self.dead = True
        self.channel.close()


class Away:
    """Faz o papel do motor do Docker nos testes e no build, em outra máquina. Se ela cair, refaz aqui o que já tinha sido feito lá."""

    def __init__(self, run, offer) -> None:
        self.run, self.offer, self.channel = run, offer, offer.channel
        self.here = False
        self.sent = False
        self.done = []              # testes e etapas já rodados: podem ter criado arquivos que o build usa

    def close(self) -> None:
        if not self.here:
            self._bye()

    def _bye(self) -> None:
        with contextlib.suppress(Lost):
            self.channel.send({"op": "fim"})
        # a máquina apaga a lista dela ao fechar; aqui só sai o sinal
        self.channel.close()

    def _source(self) -> None:
        if self.sent:
            return
        self.channel.send({"op": "codigo"})
        with subprocess.Popen(["tar", "-cz", "-C", str(self.run.repo), "."], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL) as tar:
            self.channel.send_file(tar.stdout)
        if tar.returncode:
            raise OSError("não consegui empacotar o código")
        self.sent = True

    def _login(self, config):
        path = Path(config or "/nada") / "config.json"
        return path.read_text() if path.exists() else ""

    def _fall_back(self, why) -> str:
        self.here = True
        self._bye()
        return f"⚠ a máquina {self.offer.name} {why}; continuando neste servidor\n"

    def _ours(self, action, *args, **kwargs):
        """Neste servidor, esperando a vez como qualquer outra."""
        with self.run.p.work.turn((self.run.id, "volta"), self.run._in_line) as waited:
            if waited:
                self.run._started()
            for again in self.done:
                self.run.engine.run_tests(*again[0], **again[1])
            self.done = []
            return getattr(self.run.engine, action)(*args, **kwargs)

    def run_tests(self, image, command, mount, workdir, **kwargs) -> tuple[Any, str]:
        said = ""
        if not self.here:
            try:
                self._source()
                with self.run.p.security.registry_scope(hosts={self.run.host_of(image)}) as (cfg, _):
                    self.channel.send({"op": "testes", "image": image, "command": command, "workdir": workdir, "login": self._login(cfg)})
                r = self.channel.recv()
                if "missing" in r:
                    raise Lost(f"não conseguiu baixar a imagem {image} ({r['missing'][-200:]})")
                self.done.append(((image, command, mount, workdir), kwargs))
                return r["ok"], f"(em {self.offer.name})\n{r['out']}"
            except Lost as e:
                said = self._fall_back(str(e))
        ok, out = self._ours("run_tests", image, command, mount, workdir, **kwargs)
        return ok, said + out

    def build(self, image, context, dockerfile, build_args, config=None, cache_ref="", target=""):
        said = ""
        if not self.here:
            try:
                self._source()
                root = Path(self.run.repo).resolve()
                self.channel.send({"op": "build", "context": str(Path(context).resolve().relative_to(root)), "dockerfile": str(Path(dockerfile).resolve().relative_to(root)),
                                   "args": build_args, "cache": cache_ref, "target": target, "login": self._login(config)})
                r = self.channel.recv()
                if not r["ok"]:
                    return False, f"(em {self.offer.name})\n{r['out']}"
                start = time.monotonic()
                ok, why = self._receive(r["ref"], image)
                if ok:
                    return True, f"(em {self.offer.name}, e a imagem chegou aqui em {time.monotonic() - start:.0f} s)\n{r['out']}"
                said = self._fall_back(f"construiu, mas a imagem não chegou inteira ({why})")
            except Lost as e:
                said = self._fall_back(str(e))
        ok, out = self._ours("build", image, context, dockerfile, build_args, config=config, cache_ref=cache_ref, target=target)
        return ok, said + out

    def _receive(self, ref, image) -> tuple[Any, str]:
        with tempfile.TemporaryFile() as said:
            load: Any = subprocess.Popen(["docker", "load"], stdin=subprocess.PIPE, stdout=said, stderr=said)
            try:
                self.channel.recv_file(load.stdin)
                load.stdin.close()
                code = load.wait(IMAGE_SECONDS)
            except (OSError, subprocess.TimeoutExpired):
                code = 1
            finally:
                if load.poll() is None:
                    load.kill()
                    load.wait()
            said.seek(0)
            out = said.read().decode(errors="replace").strip()
        ok = code == 0 and self.run.engine.tag(ref, image)
        self.run.engine.remove_image(ref)
        return ok, out[-200:]


def can_leave(text) -> bool:
    """Quem usa como base uma imagem construída por este painel precisa dela, e ela só existe aqui."""
    return not BUILT.search(text) and not re.search(r"\btb/", text)
