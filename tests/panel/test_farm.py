"""Fila distribuída sem Redis: quem constrói, a ordem e a cifra. A conversa inteira, com Redis e Docker, está em tests/docker/test_farm.py."""
import threading
import time

import pytest

from panel.config import Config
from panel.farm import Farm, can_leave
from panel.redislink import Lost, Redis, Sealer
from panel.vault import Vault, VaultError
from panel.workqueue import Postponed, WorkQueue


class Offered:
    def __init__(self, taken=False, grace=0.0, back=True):
        self.is_taken, self.end, self.back, self.asked = taken, time.monotonic() + grace, back, 0

    def taken(self):
        return self.is_taken

    def waiting(self):
        return time.monotonic() < self.end

    def withdraw(self):
        self.asked += 1
        return self.back


def queue(free=10_000, stop=None):
    return WorkQueue(1024, stop or threading.Event(), lambda: (free, 16_000))


def test_taken_elsewhere_uses_no_place_here():
    q = queue(free=0)
    with q.turn("aqui", lambda why: None), q.turn("longe", None, Offered(taken=True)):
        assert list(q._working) == ["aqui"]


def test_built_here_when_nobody_takes():
    q, offer = queue(), Offered(grace=0.3)
    start = time.monotonic()
    with q.turn("a", None, offer):
        assert time.monotonic() - start >= 0.3 and offer.asked == 1 and list(q._working) == ["a"]


def test_not_built_twice():
    """Uma máquina tirou da lista no último instante: o painel espera ela aparecer, e não constrói também."""
    q, offer = queue(), Offered(back=False)
    threading.Timer(0.4, lambda: setattr(offer, "is_taken", True)).start()
    with q.turn("a", None, offer):
        assert offer.asked and not q._working


def test_closing_while_offered():
    stop = threading.Event()
    stop.set()
    with pytest.raises(Postponed), queue(stop=stop).turn("a", None, Offered(grace=5)):
        pass


def test_messages_open_only_in_their_place():
    a, b = Sealer(Vault.generate_key()), Sealer(Vault.generate_key())
    blob = a.seal(b"codigo", "x:0")
    assert a.open(blob, "x:0") == b"codigo" and b"codigo" not in blob and a.space != b.space
    for who, what, where in ((b, blob, "x:0"), (a, blob, "x:1"), (a, blob[:-1] + bytes([blob[-1] ^ 1]), "x:0"), (a, b"", "x:0")):
        with pytest.raises(Lost):
            who.open(what, where)


def test_settings(tmp_path):
    assert not Farm(Config(data_dir=tmp_path)).on
    with pytest.raises(VaultError, match="PANEL_QUEUE_KEY"):
        Farm(Config(data_dir=tmp_path, redis_url="redis://localhost", queue_key="curta"))
    with pytest.raises(VaultError, match="PANEL_REDIS_URL"):
        Farm(Config(data_dir=tmp_path, redis_url="http://localhost", queue_key=Vault.generate_key()))


def test_redis_away_builds_here(tmp_path):
    farm = Farm(Config(data_dir=tmp_path, redis_url="redis://127.0.0.1:1", queue_key=Vault.generate_key()))
    assert farm.offer() is None
    with pytest.raises(Lost):
        Redis("redis://127.0.0.1:1")("PING")


def test_images_that_only_exist_here():
    assert can_leave("FROM node:22-alpine") and not can_leave("FROM tb/base:12-abcdef0") and not can_leave("FROM a\nCOPY --from=tb/x /a /b")
