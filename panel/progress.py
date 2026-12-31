"""O que uma etapa demorada está fazendo agora ("Baixando o Git: 45%"). Quem baixa não sabe que etapa é aquela: fala por aqui, e a tela mostra.

Cada linha de execução tem o próprio ouvinte. Sem ouvinte, as mensagens se perdem de propósito: ninguém está olhando."""
import contextlib
import threading
from collections.abc import Iterator

_line = threading.local()


@contextlib.contextmanager
def heard(say, note=lambda text: None) -> Iterator[None]:
    """`say` recebe o andamento, que muda o tempo todo; `note`, o que vale a pena guardar no log da etapa."""
    before = getattr(_line, "to", None)
    _line.to = (say, note)
    try:
        yield
    finally:
        _line.to = before


def listening() -> bool:
    return getattr(_line, "to", None) is not None


def say(text) -> None:
    if listening():
        _line.to[0](text)


def note(text) -> None:
    if listening():
        _line.to[1](text)


def _mb(n) -> str:
    return f"{n / 1e6:.0f}"


def download(what, snap) -> str:
    """A frase de um download, a partir do andamento de imagepull.py."""
    if snap["phase"] == "extract":
        return f"Descompactando {what}"
    if snap["total_known"] and snap["total"]:
        return f"Baixando {what}: {100 * snap['bytes'] / snap['total']:.0f}% ({_mb(snap['bytes'])} de {_mb(snap['total'])} MB)"
    return f"Baixando {what}" + (f": {_mb(snap['bytes'])} MB até agora" if snap["bytes"] >= 1e6 else "")
