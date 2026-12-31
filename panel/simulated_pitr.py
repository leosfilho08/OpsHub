"""O histórico do PostgreSQL no Docker simulado: cada gravação fica com o horário, e a volta devolve o que valia no momento pedido."""
import time
from datetime import datetime
from typing import Any

from .enginepitr import DEAD, HISTORY, READY, SHORT
from .part import Part


class SimulatedPitrMixin(Part):
    def _kept(self, history):
        return self.shared.setdefault("pitr", {}).setdefault(history, {"bases": [], "changes": []})

    def _history_of(self, container):
        return next(src for src, dst in self.dbs[container]["extra"] if dst == HISTORY)

    def write_db(self, container, data, at=None) -> None:
        """O que uma aplicação faria: muda os dados do banco agora (ou no horário `at`)."""
        self.db_data[container] = data
        self._kept(self._history_of(container))["changes"].append((at or time.time(), data))

    def history_command(self, image) -> list[str]:
        return ["postgres", "-c", "archive_mode=on"]

    def history_prepare(self, image, history, fresh=False) -> tuple[bool, str]:
        self._create_volumes([(history, HISTORY)])
        if fresh:
            self.shared.setdefault("pitr", {}).pop(history, None)
        return True, ""

    def history_base(self, container, user) -> tuple[bool, str]:
        if self.shared.get("fail_base"):
            return False, "no space left on device"
        kept = self._kept(self._history_of(container))
        kept["bases"].append(int(time.time()) + 1)
        kept["changes"].append((time.time(), self.db_data.get(container, "")))
        return True, ""

    def history_prune(self, container, oldest) -> tuple[bool, str]:
        kept = self._kept(self._history_of(container))
        first = max((b for b in kept["bases"] if b <= oldest), default=0)
        kept["bases"] = [b for b in kept["bases"] if b >= first]
        return True, ""

    def history_list(self, container, image, history) -> tuple[list[Any], int]:
        kept = self._kept(history)
        return sorted(kept["bases"]), 5_000_000 * len(kept["bases"]) + 16_000 * len(kept["changes"])

    def history_health(self, container, user):
        return self.shared.get("pitr_health", (int(time.time()), 0))

    def history_flush(self, container, user, seconds=60) -> bool:
        self.history.append(("flush", container))
        return True

    def cluster_bytes(self, container, user):
        return self.shared.get("cluster_bytes", 1_000_000)

    def history_replay(self, name, image, env, history, base, until=None) -> tuple[bool, str]:
        self.trials.add(name)
        at = datetime.fromisoformat(until).timestamp() if until else float("inf")
        changes = sorted(self._kept(history)["changes"], key=lambda c: c[0])
        self.shared["replay"] = (READY, "")
        if until and not any(ts > at for ts, _ in changes):
            self.shared["replay"] = (SHORT, "recovery ended before configured recovery target was reached")      # como o PostgreSQL: sem mudança depois, ele não sabe onde parar
        elif self.shared.get("fail_replay"):
            self.shared["replay"] = (DEAD, "invalid checkpoint record")
        else:
            ts, self.db_data[name] = [c for c in changes if c[0] <= at][-1]
            self.shared["replay"] = (READY, int(ts))
        return True, ""

    def history_state(self, name, user):
        return self.shared["replay"]
