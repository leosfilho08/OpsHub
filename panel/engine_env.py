"""Arquivos temporários (0600) com variáveis: segredos nunca aparecem na linha de comando (visível no `ps`)."""
import contextlib
import os
import tempfile
from collections.abc import Iterator
from typing import Any


@contextlib.contextmanager
def _temp(text) -> Iterator[Any]:
    fd, path = tempfile.mkstemp(prefix="tb-env-")
    try:
        with os.fdopen(fd, "w") as f:
            f.write(text)
        yield path
    finally:
        with contextlib.suppress(OSError):
            os.unlink(path)


def env_file(env):
    """Formato do `docker run --env-file`: o valor vai cru, sem aspas."""
    return _temp("".join(f"{k}={v}\n" for k, v in env.items()))


def quoted_env_file(env):
    """Formato do Compose: entre aspas, com $ escapado, para o valor chegar exatamente como foi cadastrado."""
    def q(v) -> str:
        return str(v).replace("\\", "\\\\").replace('"', '\\"').replace("$", "\\$")
    return _temp("".join(f'{k}="{q(v)}"\n' for k, v in env.items()))
