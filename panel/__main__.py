"""Porta de entrada de `python -m panel`. Os comandos ficam em cli.py.

Este arquivo importa só o vigia da atualização: assim, uma versão nova que quebra ao carregar o resto do painel ainda volta sozinha."""
import sys

from . import bootguard


def main():
    guard = bootguard.begin() if len(sys.argv) == 1 else bootguard.Guard()
    try:
        from .cli import main as run
        return run(guard)
    except Exception as e:
        guard.failed(e)
        raise


if __name__ == "__main__":
    sys.exit(main())
