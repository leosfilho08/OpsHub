"""O que cerca uma restauração: parar quem usa os dados e reconhecer o banco de destino.

Trocar os arquivos de um banco ligado estraga os dados dele, e uma aplicação que grava durante a restauração faz o banco recusar o backup.
Por isso, quem usa os dados para antes e volta sozinho no fim, dê certo ou não."""
import contextlib
import json
import time
from collections.abc import Iterator
from typing import Any

from .area import Area
from . import dbengines

ON = ("running", "restarting")       # um banco que não consegue ligar fica reiniciando, e também precisa parar


class RestoringMixin(Area):
    settle_seconds = 3               # um banco com os arquivos ruins liga e cai em um ou dois segundos
    settle_timeout = 60

    def _boxes(self, a) -> list[tuple[Any, Any]]:
        """Os containers da aplicação que estão no ar: [(motor, nome)]."""
        if a["kind"] == "compose":
            found = [(self.engine, s["container"]) for s in json.loads(a["compose_services"] or "[]")]
        else:
            found = [(self.engine.for_server(p["server"]), p["name"]) for p in self.p.machines.placements(a, persist=False)[0]]
        return [(eng, name) for eng, name in found if eng.status(name) in ON]

    @contextlib.contextmanager
    def paused(self, apps, volume="") -> Iterator[list[Any]]:
        """Para as aplicações e, por último, quem usa o volume. Entrega a lista dos que não voltaram, preenchida na saída."""
        lost, stopped = [], []
        with contextlib.ExitStack() as held:
            for a in apps:           # nenhuma publicação ou reinício pode religar a aplicação no meio
                held.enter_context(self._restart_slot(a["id"]))
                self._claim(a["id"], holding=True)
                held.callback(self.release, a["id"])
            users = self.engine.volume_users(volume) if volume else []
            boxes = [b for a in apps for b in self._boxes(a) if not (b[0] is self.engine and b[1] in users)] + [(self.engine, name) for name in users]
            try:
                for eng, name in boxes:
                    stopped.append((eng, name))
                    ok, out = eng.halt(name) or (True, "")
                    if not ok:
                        raise self.Error(f"não consegui parar {name}, então nada foi restaurado: {out}", 502)
                yield lost
            finally:
                waiting = [name for _, name in stopped if name in users]
                for eng, name in reversed(stopped):
                    if name not in users and waiting:      # o banco volta primeiro, e só depois quem se conecta nele
                        lost += self._not_steady(waiting)
                        waiting = []
                    ok, out = eng.resume(name) or (True, "")
                    if not ok:
                        lost.append(f"{name} ({out})")
                lost += self._not_steady(waiting)

    def _not_steady(self, names) -> list[str]:
        """Dos containers que acabaram de ligar, os que não ficaram de pé."""
        end = time.monotonic() + self.settle_timeout
        since: dict[str, Any] = dict.fromkeys(names, None)
        while since:
            now = time.monotonic()
            for name, at in list(since.items()):
                if self.engine.status(name) != "running" or self.engine.warming(name):
                    since[name] = None
                elif at is None:
                    since[name] = now
                if since[name] is not None and now - since[name] >= self.settle_seconds:
                    del since[name]
            if not since or now > end:
                break
            time.sleep(0.3)
        return [f"{name} ({self.engine.logs(name, 3)[-200:].strip()})" for name in since]

    # ------------------------------------------------------------------ o banco de destino
    def _owner(self, r):
        """O banco de onde o backup saiu, ou outro criado depois com o mesmo nome e do mesmo tipo; None se não há.
        O número sozinho não basta: versões antigas do painel davam a um banco novo o número de um removido."""
        d = self.db.one("SELECT * FROM databases WHERE name=?", (r["ref_name"],))
        if not d or (d["id"] == r["ref_id"] and d["created_at"] <= r["created_at"]):
            return d
        made = dbengines.engine_of(self.cfg.backups_dir / r["file"])
        return d if made == d["engine"] or (not made and d["id"] == r["ref_id"]) else None

    def _restore_target(self, r, path, target):
        """(banco de destino, nomes a trocar). Sem `target`, é o banco de onde o backup saiu."""
        own = self._owner(r)
        d = self.db.one("SELECT * FROM databases WHERE id=?", (target,)) if target else own
        if not d:
            raise self.Error("o banco escolhido não existe mais" if target else "o banco deste backup foi removido; escolha em qual banco restaurar", 404 if target else 409)
        if own and d["id"] == own["id"]:
            return d, None           # mesmo nome: os dados entram onde já estavam
        made = dbengines.engine_of(path)
        if made != d["engine"]:
            raise self.Error(f"este backup é de {dbengines.engine_label(made)}, e o banco {d['name']} é {dbengines.engine_label(d['engine'])}" if made else "não reconheci o tipo de banco deste backup", 409)
        try:
            return d, dbengines.rename_for(d, path)
        except ValueError as e:
            raise self.Error(str(e), 409) from None

    def _mark_gone(self, rows) -> None:
        """Nos backups de bancos já removidos, o tipo do banco, para a tela oferecer os destinos possíveis."""
        for r in rows:
            if r["kind"] == "database" and r["exists"] and r["status"] == "ok" and not self._owner(r):
                r["gone"], r["engine"] = True, dbengines.engine_of(self.cfg.backups_dir / r["file"])
