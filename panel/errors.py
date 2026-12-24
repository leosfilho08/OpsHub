"""Erro de negócio do painel: a mensagem é escrita para quem usa a tela, e o status vira o código HTTP."""


class PanelError(Exception):
    def __init__(self, msg, status=400, extra=None):
        super().__init__(msg)
        self.status = status
        self.extra = extra or {}
