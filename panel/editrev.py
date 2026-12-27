"""Duas pessoas editando a mesma coisa: a tela manda a versão que leu, e nada é gravado se ela já não for a atual."""
import hashlib
import json

from .errors import PanelError


def rev_of(value) -> str:
    """A impressão digital do que a tela mostrou."""
    return hashlib.sha256(json.dumps(value, sort_keys=True, default=str).encode()).hexdigest()[:16]


def changed_meanwhile(what: str) -> PanelError:
    return PanelError(f"Nada foi salvo: {what} depois que você abriu esta tela.", 409, {"conflict": True})
