"""O que todo cofre externo sabe fazer, e o formato da referência que fica no lugar do segredo."""
import re
import urllib.parse
from typing import NamedTuple

PREFIX = "cofre://"
REF = re.compile(r"^cofre://([a-z0-9][a-z0-9-]{1,38}[a-z0-9])/([^#\s][^#\r\n]{0,300})(?:#([^#\r\n]{1,120}))?$")
ITEM_LIMIT = 1000       # itens mostrados no seletor; a busca por nome não tem esse limite


class SecretVaultError(Exception):
    """Falha ao falar com o cofre. A mensagem é mostrada ao usuário e nunca contém o valor de um segredo.

    `missing=True`: o cofre respondeu, mas o item ou o campo não existe. Nesse caso a cópia local não deve ser usada."""

    def __init__(self, message, missing=False) -> None:
        super().__init__(message)
        self.missing = missing


class Ref(NamedTuple):
    vault: str
    item: str
    field: str


def is_ref(value) -> bool:
    return isinstance(value, str) and value.startswith(PREFIX)


def parse_ref(value) -> Ref:
    m = REF.match(value or "")
    if not m:
        raise SecretVaultError("referência inválida; o formato é cofre://conexão/item#campo")
    return Ref(m.group(1), urllib.parse.unquote(m.group(2)), urllib.parse.unquote(m.group(3) or ""))


def make_ref(vault, item, field="") -> str:
    def quote(text) -> str:
        return re.sub(r"[%#\r\n]|^\s", lambda c: urllib.parse.quote(c.group(0)), text)
    return f"{PREFIX}{vault}/{quote(item)}" + (f"#{quote(field)}" if field else "")


class Provider:
    """Adaptador de um cofre. Guarda a sessão (token e chaves) só na memória e é usado por uma thread de cada vez."""

    kind = ""
    can_write = False
    config_fields: tuple[str, ...] = ()      # campos visíveis da conexão
    secret_fields: tuple[str, ...] = ()      # campos secretos da conexão (guardados cifrados, nunca devolvidos)

    def __init__(self, config, secrets) -> None:
        self.config, self.secrets = config, secrets

    @classmethod
    def validate(cls, config, secrets) -> None:
        """Confere o preenchimento antes de salvar. Levanta SecretVaultError."""

    def refresh(self) -> None:
        """Descarta o que estiver em memória, para a próxima leitura vir do cofre."""

    def check(self):
        """Entra no cofre e devolve um resumo curto, em português, do que encontrou."""
        raise NotImplementedError

    def items(self):
        """[{"id", "name", "group"}], sem nenhum valor."""
        raise NotImplementedError

    def fields(self, item):
        """Nomes dos campos preenchidos de um item, sem os valores."""
        raise NotImplementedError

    def read(self, item, field):
        raise NotImplementedError

    def write(self, item, values):
        """Cria o item ou acrescenta campos a ele; os outros campos não mudam."""
        raise SecretVaultError("este tipo de cofre só pode ser lido pelo painel")


def pick_field(item, field, values):
    """Escolhe o campo pedido ou, sem pedido, o único que existe."""
    if field:
        if values.get(field) in (None, ""):
            raise SecretVaultError(f"o item «{item}» não tem o campo «{field}» preenchido", missing=True)
        return values[field]
    filled = {k: v for k, v in values.items() if v not in (None, "")}
    if len(filled) != 1:
        raise SecretVaultError(f"diga qual campo do item «{item}» usar: " + (", ".join(sorted(filled)) or "ele está vazio"), missing=True)
    return next(iter(filled.values()))
