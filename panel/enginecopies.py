"""Cópias pelo Docker: volumes, pastas dos serviços do catálogo e o banco de ensaio, onde um backup é restaurado só para conferir."""
import contextlib
import json
import os
import re
import subprocess
from typing import Any

from . import legacy
from .engine_env import env_file
from .part import Part

LIST = ".opshub-pastas"          # primeiro arquivo da cópia de um serviço: quais pastas estão nela
TRIAL_NET = f"{legacy.NAME}-ensaio"


def inside(dst):
    """O nome de uma pasta dentro da cópia. Sem barras: uma pasta montada dentro de outra (/config e /config/cache) fica separada."""
    return dst.strip("/").replace("/", "_") or "raiz"


class CopiesMixin(Part):
    def backup_volume(self, volume, dest_dir, filename) -> tuple[bool, str]:
        """Congela por instantes quem usa o volume: sem isso, um banco gravando no meio da cópia deixaria um backup que não abre."""
        rc, ids = self._run(["ps", "-q", "--filter", f"volume={volume}", "--filter", "status=running"], timeout=30)
        users = ids.split() if rc == 0 else []
        try:
            if users:
                self._run(["pause", *users], timeout=60)
            return self._volume_tar(["-v", f"{volume}:/data:ro"], ["tar", "czf", "-", "-C", "/data", "."], stdout=os.path.join(dest_dir, filename))
        finally:
            for c in users:      # um por um: se um deles já não existe, os outros voltam do mesmo jeito
                self._run(["unpause", c], timeout=60)

    def _volume_tar(self, mounts, cmd, stdin=None, stdout=None, timeout=3600) -> tuple[bool, str]:
        """O conteúdo passa pela entrada/saída do container: o arquivo do backup é sempre do usuário do painel, que pode não ser o root."""
        if not self.image_exists("alpine:3.20"):
            self._run(["pull", "-q", "alpine:3.20"], timeout=300)
        with contextlib.ExitStack() as files:
            src = files.enter_context(open(stdin, "rb")) if stdin else subprocess.DEVNULL
            dst = files.enter_context(open(stdout, "wb")) if stdout else subprocess.DEVNULL
            try:
                r = subprocess.run(["docker", "run", "--rm", "-i", "--network", "none", *mounts, "--entrypoint", cmd[0], "alpine:3.20", *cmd[1:]],
                                   stdin=src, stdout=dst, stderr=subprocess.PIPE, env=self._env(), timeout=timeout)
            except (OSError, subprocess.TimeoutExpired) as e:
                return False, str(e)
        return r.returncode == 0, r.stderr.decode(errors="ignore").strip()[-500:]

    def volumes_with(self, prefix) -> list[Any]:
        rc, out = self._run(["volume", "ls", "-q", "--filter", f"name=^{prefix}"], timeout=30)
        return [v for v in out.split() if v.startswith(prefix)] if rc == 0 else []

    def remove_volume(self, volume) -> None:
        self._run(["volume", "rm", "-f", volume], timeout=60)

    def restore_volume(self, volume, src_dir, filename) -> tuple[bool, str]:
        """Troca o conteúdo do volume. Com alguém usando, recusa: um banco ligado continuaria com os dados antigos na memória e estragaria os novos."""
        users = self.volume_users(volume)
        if users:
            return False, f"o volume está em uso por {', '.join(users)}"
        return self._volume_tar(["-v", f"{volume}:/data"], ["sh", "-c", "find /data -mindepth 1 -delete && tar xzf - -C /data"], stdin=os.path.join(src_dir, filename))

    # ------------------------------------------------------------- pastas de um serviço do catálogo
    def _folder_mounts(self, mounts, readonly=False) -> list[Any]:
        return [a for src, dst in mounts for a in self._mount_args(src, "/data/" + inside(dst), readonly)]

    def folder_sizes(self, mounts, timeout=120) -> dict[Any, Any]:
        """{pasta no container: bytes}. Fica vazio quando não deu para medir, por demora ou falha."""
        rc, out = self._run(["run", "--rm", "--network", "none", *self._folder_mounts(mounts, True), "--entrypoint", "du", "alpine:3.20", "-sk", *["/data/" + inside(dst) for _, dst in mounts]], timeout=timeout)
        found = {path: int(kb) * 1024 for kb, path in re.findall(r"^(\d+)\s+/data/(.+)$", out, re.M)} if rc == 0 else {}
        return {dst: found[inside(dst)] for _, dst in mounts if inside(dst) in found}

    def backup_folders(self, container, mounts, path) -> tuple[bool, str]:
        """Guarda as pastas em um arquivo só, com o serviço congelado enquanto isso."""
        frozen = self._run(["pause", container], timeout=60)[0] == 0
        try:
            script = f'printf %s "$1" > /data/{LIST}; shift; cd /data && exec tar czf - {LIST} "$@"'
            return self._volume_tar(self._folder_mounts(mounts, True), ["sh", "-c", script, "sh", json.dumps([dst for _, dst in mounts]), *[inside(dst) for _, dst in mounts]], stdout=path)
        finally:
            if frozen:
                self._run(["unpause", container], timeout=60)

    def restore_folders(self, mounts, path) -> tuple[bool, str]:
        """Troca o conteúdo de cada pasta pelo da cópia. O serviço precisa estar parado."""
        script = 'cd /data && for d; do find "$d" -mindepth 1 -delete || exit 1; done && exec tar xzf - "$@"'
        return self._volume_tar(self._folder_mounts(mounts), ["sh", "-c", script, "sh", *[inside(dst) for _, dst in mounts]], stdin=path)

    # ------------------------------------------------------------- banco de ensaio
    def start_trial(self, name, image, env, command=None) -> tuple[bool, Any]:
        """Banco vazio, sem porta aberta e em uma rede sem saída, para restaurar um backup nele."""
        self.drop_trial(name)
        self._run(["network", "create", "--internal", TRIAL_NET], timeout=30)
        with env_file(env) as ef:
            rc, out = self._run(["run", "-d", "--name", name, "--network", TRIAL_NET, "--memory", "1g", "--label", "opshub.trial=1", *self._log_args(), "--env-file", ef, image, *list(command or [])], timeout=300)
        return rc == 0, out.strip()[-600:]

    def drop_trial(self, name="") -> None:
        """Apaga o banco de ensaio com os dados dele; sem nome, os que sobraram de um painel que parou no meio."""
        rc, out = (0, name) if name else self._run(["ps", "-aq", "--filter", "label=opshub.trial=1"], timeout=20)
        if rc == 0 and out.split():
            self._run(["rm", "-f", "-v", *out.split()], timeout=90)
        self._run(["network", "rm", TRIAL_NET], timeout=20)
