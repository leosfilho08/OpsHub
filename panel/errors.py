"""Erro de negócio do painel: a mensagem é escrita para quem usa a tela, e o status vira o código HTTP.

Só o que passa por aqui conta como engano de quem pediu. ValueError, KeyError ou TypeError que ninguém tratou é defeito do painel:
responde 500 com uma referência, e o motivo fica em panel.log (web/gate.py)."""


class PanelError(Exception):
    def __init__(self, msg, status=400, extra=None) -> None:
        super().__init__(msg)
        self.status = status
        self.extra = extra or {}


class Sent(dict):
    """Um objeto do corpo do pedido. Pedir um campo que não veio é engano de quem chamou, e não defeito do painel."""

    def __missing__(self, key):
        raise PanelError(f"falta o campo {key}", 400, {"field": key})


def whole(value, what, field=None) -> int:
    """O número inteiro que a pessoa mandou, ou um aviso que diz qual campo está errado."""
    try:
        return int(value)
    except (TypeError, ValueError, OverflowError):
        raise PanelError(f"{what}: informe um número inteiro", 400, {"field": field} if field else None) from None
