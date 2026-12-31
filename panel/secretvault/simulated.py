"""Cofre de mentira para a demonstração e os testes: nada sai do computador."""
from typing import Any

from .base import Provider, SecretVaultError, pick_field


class SimulatedProvider(Provider):
    kind = "simulado"
    can_write = True
    config_fields = ()
    secret_fields = ("password",)
    # {conexão: {item: {campo: valor}}}; os testes usam `offline` para imitar um cofre fora do ar
    store = {}
    offline = False
    reads = 0

    def _data(self):
        if type(self).offline:
            raise SecretVaultError("não consegui falar com o cofre em cofre.demo: tempo esgotado")
        return self.store.setdefault(self.config.get("name", ""), {})

    def _item(self, item):
        data = self._data()
        if item not in data:
            raise SecretVaultError(f"o item «{item}» não existe no cofre", missing=True)
        return data[item]

    def check(self) -> str:
        n = len(self._data())
        return f"cofre simulado com {n} {'item' if n == 1 else 'itens'}"

    def items(self) -> list[dict[str, Any]]:
        return [{"id": k, "name": k, "group": "Demonstração"} for k in sorted(self._data())]

    def fields(self, item) -> list[Any]:
        return sorted(self._item(item))

    def read(self, item, field):
        type(self).reads += 1
        return pick_field(item, field, self._item(item))

    def write(self, item, values) -> None:
        self._data().setdefault(item, {}).update(values)
