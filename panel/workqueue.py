"""A vez de construir: testes e builds de aplicações diferentes rodam juntos enquanto couberem na memória livre; os outros esperam na fila.

O limite é pela memória e não por um número fixo: em um servidor folgado nada espera, e em um pequeno as publicações saem uma atrás da outra em
vez de derrubarem o que está no ar. A primeira sempre passa, então a fila nunca para. Quem chegou antes sai antes."""
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

from . import halt

YOUNG_SECONDS = 45          # um build recém-começado ainda não ocupou a memória dele: até lá, conta inteiro
LOOK_SECONDS = 1
OFFER_SECONDS = 0.2


class Postponed(Exception):
    """O painel está fechando: a publicação continua na fila e recomeça quando ele abrir."""


def free_memory_mb() -> tuple[Any, Any] | None:
    """Memória que dá para usar agora sem tirar de ninguém, e a total. None se o sistema não disser."""
    try:
        with open("/proc/meminfo") as f:
            seen = {k: int(v.split()[0]) // 1024 for k, v in (line.split(":", 1) for line in f)}
        return seen["MemAvailable"], seen["MemTotal"]
    except (OSError, KeyError, ValueError, IndexError):
        return None


class WorkQueue:
    def __init__(self, need_mb, stop, reader=free_memory_mb) -> None:
        self.need, self.stop, self.reader = need_mb, stop, reader
        self._turn, self._line, self._working = threading.Condition(), [], {}

    def _why_wait(self, ticket) -> str:
        """Vazio se `ticket` pode começar. Chamado com a trava na mão."""
        if not self._working and self._line[0] == ticket or self.need <= 0:
            return ""
        if self._line[0] != ticket:
            return "há outra publicação na frente"
        seen = self.reader()
        if not seen:
            return ""
        free, total = seen
        young = sum(1 for since in self._working.values() if time.monotonic() - since < YOUNG_SECONDS)
        left = free - young * self.need - max(total // 10, 512)         # a sobra fica para o que já está no ar
        return "" if left >= self.need else f"há {free / 1024:.1f} GB de memória livre e {len(self._working)} em andamento"

    def starting(self, ticket) -> None:
        """Quem já tinha a vez começou só agora: a memória dele ainda vai aparecer."""
        with self._turn:
            self._working[ticket] = time.monotonic()

    @contextmanager
    def turn(self, ticket, waiting, offer=None) -> Iterator[bool]:
        """Espera a vez de `ticket`. `waiting(motivo)` é chamada uma vez, só se ele não puder começar já. `offer` (farm.py): outra máquina
        também pode pegar; se ela pegar, não ocupa lugar aqui."""
        told = False
        with self._turn:
            self._line.append(ticket)
            try:
                while not (offer and offer.taken()):
                    why = self._why_wait(ticket)
                    if not why and (not offer or not offer.waiting() and offer.withdraw()):
                        self._working[ticket] = time.monotonic()
                        break
                    if why and not told:
                        told = True
                        waiting(why)
                    if self.stop.is_set():
                        raise Postponed
                    halt.check()
                    self._turn.wait(OFFER_SECONDS if offer else LOOK_SECONDS)
            finally:
                self._line.remove(ticket)
                self._turn.notify_all()
        try:
            yield told
        finally:
            with self._turn:
                self._working.pop(ticket, None)
                self._turn.notify_all()
