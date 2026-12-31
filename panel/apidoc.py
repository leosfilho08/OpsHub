"""A lista de rotas de docs/API.md, tirada do próprio código: `python -m panel.apidoc` reescreve a parte entre as marcas.

O texto em volta é escrito à mão. Um teste recusa a página desatualizada, então uma rota nova sempre aparece nela."""
from pathlib import Path
from typing import Any

from . import routes

PAGE = Path(__file__).resolve().parents[1] / "docs" / "API.md"
START, END = "<!-- rotas: gerado por python -m panel.apidoc, não edite daqui até a próxima marca -->", "<!-- fim das rotas -->"
ROLE = {None: "Pública", "viewer": "Só leitura", "dev": "Desenvolvedor", "admin": "Administrador"}
ORG = {None: "não", "manager": "só o Responsável"}


def collect(module) -> list[Any]:
    """[(método, caminho, perfil, marca de organização)] de um módulo de rotas, sem criar um painel."""
    seen = []

    def route(method, path, role=None, client=None, upload=False):
        return lambda fn: seen.append((method, path, role, client)) or fn
    module.register(route, None)
    return seen


def table() -> str:
    out = []
    for module in routes.MODULES:
        out += [f"### {module.__doc__.splitlines()[0].rstrip('.')}", "", "| Pedido | Perfil mínimo | Contas de organização |", "|---|---|---|"]      # type: ignore[union-attr]
        out += [f"| `{method} {path}` | {ROLE[role]} | {'não se aplica' if role is None else ORG.get(client, 'sim')} |" for method, path, role, client in collect(module)]
        out.append("")
    return "\n".join(out)


def updated(text) -> str:
    head, _, rest = text.partition(START)
    return f"{head}{START}\n\n{table()}\n{END}{rest.partition(END)[2]}"


if __name__ == "__main__":
    PAGE.write_text(updated(PAGE.read_text(encoding="utf-8")), encoding="utf-8")
    print(f"{PAGE.name}: {sum(len(collect(m)) for m in routes.MODULES)} rotas")
