"""A base de cada área do painel (areas.py): o que toda regra de negócio pode usar sem pedir a outra área."""
from __future__ import annotations

from typing import TYPE_CHECKING, Any

from .errors import PanelError
from .part import Part
from .security import ROLES

if TYPE_CHECKING:
    from .config import Config
    from .db import DB
    from .service import Panel


class Area(Part):
    """Dentro de uma área, `self.x` é sempre dela mesma. O que é de outra aparece com todas as letras, `self.p.network.sync_proxy()`, e a outra
    precisa estar em `needs`. O que as áreas dividem (as publicações em andamento, as travas) fica no próprio `Panel`: `self.p._running`."""
    Error = PanelError
    needs: tuple[str, ...] = ()

    def __init__(self, p: Panel) -> None:
        self.p = p

    @property
    def db(self) -> DB:
        return self.p.db

    @property
    def cfg(self) -> Config:
        return self.p.cfg

    @property
    def engine(self) -> Any:
        """DockerEngine, ou o simulado com a mesma interface."""
        return self.p.engine

    @staticmethod
    def require(user: Any, role: str) -> None:
        if ROLES[user["role"]] < ROLES[role]:
            raise PanelError("sem permissão para esta ação", 403)
