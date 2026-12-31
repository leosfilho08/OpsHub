"""A base das classes escritas em partes (mixins): o motor do Docker, a publicação e as áreas do painel."""
from typing import TYPE_CHECKING, Any


class Part:
    """Uma parte usa, por `self`, nomes que estão nas outras partes da mesma classe, e quem confere os tipos lê uma parte por vez. Aqui ele
    aceita esses nomes; que eles existem mesmo, quem confere são tests/panel/test_areas.py e test_mixins.py, na classe já montada."""
    if TYPE_CHECKING:
        def __getattr__(self, name: str) -> Any: ...
