"""Porta de entrada de `python -m panel`. Os comandos ficam em cli.py.

Este arquivo importa só o vigia da atualização e o instalador de bibliotecas: assim, uma versão nova que quebra ao carregar o resto do painel
ainda volta sozinha."""
import sys

from . import bootguard, libs


def main():
    if sys.argv[1:2] == ["builder"]:           # máquina de build: não tem painel, então não precisa das bibliotecas dele
        from .builder import main as run
        return run(sys.argv[2:])
    serving = len(sys.argv) == 1
    try:
        libs.ensure()                  # pode recomeçar o processo: por isso vem antes de o vigia contar esta partida
    except Exception as e:
        (bootguard.begin() if serving else bootguard.Guard()).failed(e)
        if isinstance(e, libs.LibsError):
            sys.exit(f"O painel não abriu: {e}")
        raise
    if sys.argv[1:] == ["libs"]:
        return print("Bibliotecas do painel: prontas") or 0
    if sys.argv[1:] == ["routines"]:           # sem passar pelo cli.py: este processo não atende telas e não carrega o servidor web
        from .config import Config
        from .routines import main as run
        return run(Config())
    guard = bootguard.begin() if serving else bootguard.Guard()
    try:
        from .cli import main as run
        return run(guard)
    except Exception as e:
        guard.failed(e)
        raise


if __name__ == "__main__":
    sys.exit(main())
