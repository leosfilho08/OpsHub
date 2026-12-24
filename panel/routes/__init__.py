"""Rotas da API, um módulo por assunto.

Cada módulo tem uma função `register(route, panel)`. As rotas só leem a requisição e chamam o `Panel`: regra de negócio não mora aqui.
Uma rota é declarada com `@route(método, caminho, perfil mínimo)`; sem perfil, ela é pública.
`client=` abre a rota também para usuários ligados a um cliente (ver clientaccess.py); sem a marca, ela é só da equipe.
"""


class Redirect(str):
    """Resposta 302 para um caminho do próprio painel (usada no retorno do login com Google)."""


from . import account, apps, automation, catalog, databases, devsecops, git, infrastructure, monitoring, platform, vaults  # noqa: E402  (os módulos usam o Redirect acima)

MODULES = (account, apps, databases, catalog, infrastructure, automation, devsecops, git, monitoring, platform, vaults)


def register_all(route, panel):
    for module in MODULES:
        module.register(route, panel)
