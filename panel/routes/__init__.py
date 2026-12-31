"""Rotas da API, um módulo por assunto.

Cada módulo tem uma função `register(route, panel)`. As rotas só leem a requisição e chamam o `Panel`: regra de negócio não mora aqui.
Uma rota é declarada com `@route(método, caminho, perfil mínimo)`; sem perfil, ela é pública.
`client=` abre a rota também para usuários ligados a um cliente (ver clientaccess.py); sem a marca, ela é só da equipe.
"""


class Redirect(str):
    """Resposta 302 para um caminho do próprio painel (usada no retorno do login com Google)."""


class Picture(tuple):
    """(conteúdo, tipo) de uma imagem que o navegador pode guardar; vazia quando não há o que mostrar (204)."""


class Attachment(tuple):
    """(arquivo temporário, nome) para baixar. O arquivo é apagado depois de enviado."""


from . import account, apps, automation, catalog, databases, devsecops, files, git, infrastructure, monitoring, platform, vaults  # noqa: E402  (os módulos usam as classes acima)

MODULES = (account, apps, databases, files, catalog, infrastructure, automation, devsecops, git, monitoring, platform, vaults)


def register_all(route, panel) -> None:
    for module in MODULES:
        module.register(route, panel)
