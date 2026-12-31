"""Busca nos logs de todas as aplicações, bancos e serviços de uma vez, e o que sobra dos containers trocados por uma publicação.

Nada é indexado: a busca lê os logs na hora, em paralelo, com limite de tempo por container. Assim o painel não gasta disco nem memória quando ninguém procura.
O Docker apaga o log junto com o container, então as últimas linhas da versão que sai são guardadas em `logs/apps/` por alguns dias.
"""
import calendar
import contextlib
import gzip
import json
import re
import time
import unicodedata
from collections import deque
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

from .area import Area

MAX_HOURS = 7 * 24
LIMIT = 500             # linhas devolvidas; o total encontrado é sempre contado
LINE_MAX = 2000
AROUND = 15             # linhas antes e depois, em "ver em volta"
KEEP_LINES, KEEP_DAYS, KEEP_FILES = 5000, 7, 8       # o que fica guardado de cada container trocado
WORKERS = 8
ERROR = re.compile(r"\b(error|erro|exception|fatal|panic|traceback|critical|unhandled|falhou|failed|segfault)\b|\b\w+(Error|Exception)\b", re.I)
ANSI = re.compile(r"\x1b\[[0-9;?]*[ -/]*[@-~]")
STAMP = re.compile(r"^(\d{4})-(\d\d)-(\d\d)T(\d\d):(\d\d):(\d\d)(\.\d+)?(Z|[+-]\d\d:\d\d)$")
KINDS = {"app": "aplicação", "database": "banco", "service": "serviço"}


def fold(text):
    """Minúsculas e sem acento, para "conexao" achar "Conexão"."""
    text = text.lower()
    return text if text.isascii() else "".join(c for c in unicodedata.normalize("NFD", text) if not unicodedata.combining(c))


def words_of(query) -> list[Any]:
    """Palavras que precisam aparecer na mesma linha. Entre aspas, a frase inteira."""
    return [fold(a or b) for a, b in re.findall(r'"([^"]+)"|(\S+)', query)]


def stamp(text):
    m = STAMP.match(text)
    if not m:
        return None
    y, mo, d, h, mi, s, frac, zone = m.groups()
    at = calendar.timegm((int(y), int(mo), int(d), int(h), int(mi), int(s))) + float((frac or "0")[:7])
    return at if zone == "Z" else at - (1 if zone[0] == "+" else -1) * (int(zone[1:3]) * 3600 + int(zone[4:]) * 60)


def split_line(line):
    """→ (horário, texto) de uma linha do `docker logs --timestamps`."""
    head, _, rest = line.partition(" ")
    at = stamp(head)
    return (at, ANSI.sub("", rest)) if at is not None else (None, ANSI.sub("", line))


class LogSearchMixin(Area):
    # ------------------------------------------------------------------ de onde vêm as linhas
    def _log_sources(self, actor, scope) -> list[Any]:
        """Containers em que procurar. `scope`: vazio (aplicações), "infra" (bancos e serviços), "all" ou o id de uma aplicação.
        Log de serviço é só para administradores, como na tela dele."""
        out = []
        if scope != "infra":
            where = (int(scope),) if str(scope).isdigit() else ()
            for a in self.db.q("SELECT * FROM apps" + (" WHERE id=?" if where else "") + " ORDER BY name", where):
                out += self._app_log_sources(a)
        if scope in ("infra", "all"):
            for kind, table in (("database", "databases"), ("service", "services"))[:2 if actor["role"] == "admin" else 1]:
                out += [{"kind": kind, "id": r["id"], "name": r["name"], "container": r["container"], "engine": self.engine} for r in self.db.q(f"SELECT id,name,container FROM {table} ORDER BY name")]  # nosec B608: nomes fixos
        return out

    def _app_log_sources(self, a) -> list[dict[str, Any]]:
        base = {"kind": "app", "id": a["id"], "name": a["name"], "slug": a["slug"], "engine": self.engine}
        if a["kind"] == "cron":
            return [{**base, "container": f"tb-{a['slug']}", "runs": True}]
        if a["kind"] == "compose":
            return [{**base, "container": s["container"], "part": s["name"]} for s in json.loads(a["compose_services"] or "[]")]
        act, _ = self.placements(a, persist=False)
        published = a["current_deployment_id"] is not None
        return [{**base, "container": pl["name"], "part": f"réplica {pl['idx'] + 1}" if len(act) > 1 else "", "engine": self.engine.for_server(pl["server"]), "live": published} for pl in act]

    @contextlib.contextmanager
    def _source_lines(self, src, since, until=None) -> Iterator[tuple[Any, Any]]:
        """→ (gerador de (horário, texto), estado): primeiro o que foi guardado das versões anteriores, depois o container de agora."""
        state = {"cut": False, "error": ""}
        if src.get("runs"):
            yield self._run_lines(src["id"], since, until), state
            return
        with contextlib.ExitStack() as stack:
            live, state = iter(()), state
            if src.get("live", True):
                live, state = stack.enter_context(src["engine"].log_lines(src["container"], since, until))

            def lines() -> Iterator[Any]:
                for path in self._kept_files(src):
                    yield from self._kept_lines(path, since, until)
                yield from map(split_line, live)
            yield lines(), state

    def _run_lines(self, app_id, since, until) -> Iterator[tuple[Any, Any]]:
        for r in self.db.q("SELECT started_at,log FROM cron_runs WHERE app_id=? AND started_at>=? AND started_at<=? ORDER BY id", (app_id, since or 0, until or time.time())):
            for line in (r["log"] or "").splitlines():
                yield r["started_at"], ANSI.sub("", line)

    # ------------------------------------------------------------------ buscar
    def logs_search(self, actor, query, hours=1, scope="", errors=False) -> dict[str, Any]:
        """Linhas com todas as palavras, das mais novas às mais antigas, com quantas cada lugar tem."""
        self.require(actor, "dev")
        words = words_of(str(query or "")[:200])
        if not words and not errors:
            raise self.Error("escreva o que procurar ou marque só linhas de erro")
        try:
            hours = min(max(float(hours), 0.05), MAX_HOURS)
        except (TypeError, ValueError):
            raise self.Error("período inválido") from None
        t0, since, sources = time.time(), time.time() - hours * 3600, self._log_sources(actor, str(scope or ""))
        with ThreadPoolExecutor(WORKERS) as pool:
            found = list(pool.map(lambda s: self._search_source(s, words, errors, since), sources))
        lines = sorted((x for f in found for x in f["lines"]), key=lambda x: x["at"], reverse=True)[:LIMIT]
        return {"lines": lines, "total": sum(f["total"] for f in found), "places": [{k: f[k] for k in ("kind", "id", "name", "container", "part", "total")} for f in found if f["total"]],
                "searched": len(sources), "problems": [{"name": f["name"], "why": f["why"]} for f in found if f["why"]], "seconds": round(time.time() - t0, 1), "since": since}

    def _search_source(self, src, words, errors, since) -> dict[str, Any]:
        keep, total, last = deque(maxlen=LIMIT), 0, since
        try:
            with self._source_lines(src, since) as (lines, state):
                for at, text in lines:
                    last = at if at is not None else last         # linha sem horário: vale o da anterior
                    if errors and not ERROR.search(text):
                        continue
                    if words:
                        low = fold(text)
                        if not all(w in low for w in words):
                            continue
                    total += 1
                    keep.append((last, text[:LINE_MAX]))
            why = "a leitura demorou demais e parou no meio" if state["cut"] else self._log_problem(state["error"])
        except Exception as e:  # noqa: BLE001
            why = str(e)[:200]
        place = {"kind": src["kind"], "id": src["id"], "name": src["name"], "container": src["container"], "part": src.get("part", "")}
        return {**place, "total": total, "why": why, "lines": [{**place, "at": at, "text": text} for at, text in keep]}

    @staticmethod
    def _log_problem(error):
        if "No such container" in error:
            return "o container não existe agora"
        if "configured logging driver does not support reading" in error:
            return "o Docker deste servidor não guarda os logs (veja o log-driver no daemon.json)"
        return error

    def logs_around(self, actor, container, at) -> dict[str, Any]:
        """O que aconteceu logo antes e logo depois de uma linha."""
        self.require(actor, "dev")
        src = next((s for s in self._log_sources(actor, "all") if s["container"] == container), None)
        if not src:
            raise self.Error("este container não é do painel ou não existe mais", 404)
        try:
            at = float(at)
        except (TypeError, ValueError):
            raise self.Error("horário inválido") from None
        before, after = deque(maxlen=AROUND), []
        with self._source_lines(src, at - 600, at + 600) as (lines, _state):
            for when, text in lines:
                if when is None or when < at:
                    before.append({"at": when, "text": text[:LINE_MAX]})
                elif len(after) <= AROUND:
                    after.append({"at": when, "text": text[:LINE_MAX]})
                else:
                    break
        return {"name": src["name"], "container": container, "lines": [*before, *after]}

    # ------------------------------------------------------------------ o que fica dos containers trocados
    def _kept_dir(self) -> Path:
        return self.cfg.logs_dir / "apps"

    def _kept_files(self, src) -> list[Any]:
        """Do mais antigo ao mais novo. O nome termina no horário em que o container saiu."""
        folder = self._kept_dir() / src.get("slug", "")
        return sorted(folder.glob(f"{src['container']}.*.log.gz")) if src.get("slug") and folder.is_dir() else []

    @staticmethod
    def _kept_lines(path, since, until) -> Iterator[tuple[Any, Any]]:
        if since and int(path.name.split(".")[-3]) < since:       # o container saiu antes do período
            return
        with gzip.open(path, "rt", errors="replace") as f:
            for line in f:
                at, text = split_line(line.rstrip("\n"))
                if (not since or at is None or at >= since) and (not until or at is None or at <= until):
                    yield at, text

    def keep_logs(self, a, container, eng) -> None:
        """Guarda as últimas linhas de um container que vai ser trocado. Nunca atrapalha a publicação."""
        try:
            if getattr(eng, "kind", "docker") == "kubernetes" or eng.status(container) == "absent":
                return
            with eng.log_lines(container, tail=KEEP_LINES, seconds=10) as (lines, state):
                last = list(lines)
            if not last or state["error"]:
                return
            folder = self._kept_dir() / a["slug"]
            folder.mkdir(parents=True, exist_ok=True, mode=0o700)
            with gzip.open(folder / f"{container}.{int(time.time()):010d}.log.gz", "wt") as f:
                f.write("\n".join(last) + "\n")
            for p in sorted(folder.glob(f"{container}.*.log.gz"))[:-KEEP_FILES]:
                p.unlink(missing_ok=True)
        except Exception:  # noqa: BLE001
            return

    def kept_logs_cleanup(self) -> None:
        """Apaga o que passou do prazo, também de aplicações que ninguém publica mais."""
        for p in self._kept_dir().glob("*/*.log.gz"):
            if int(p.name.split(".")[-3]) < time.time() - KEEP_DAYS * 86400:
                p.unlink(missing_ok=True)

    def drop_kept_logs(self, a) -> None:
        """A aplicação foi removida: os logs guardados dela também saem."""
        folder = self._kept_dir() / a["slug"]
        for p in folder.glob("*.log.gz") if folder.is_dir() else ():
            p.unlink(missing_ok=True)
        with contextlib.suppress(OSError):
            folder.rmdir()
