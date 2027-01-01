"""Acessos de cada aplicação, lidos do registro do proxy: quantos por hora, quantos erros, quais páginas demoram e de que países vêm.

O proxy escreve uma linha por acesso em um arquivo que ele mesmo troca quando enche. O painel lê só o que chegou desde a última vez, soma e esquece:
não guarda de quem foi o acesso (o endereço já chega sem o fim, vira o nome do país e some), nem o que vem depois do "?" no endereço, que pode ter um código ou uma senha."""
import json
import re
import time
from typing import Any

from .area import Area
from . import geoip
from . import proxy as proxymod

LOG = "/data/opsteira/acessos.log"
READ_MAX = 16 << 20              # por vez; com mais que isso acumulado, começa do fim: melhor perder um pedaço que travar
PATHS_MAX = 150                  # páginas diferentes por aplicação e dia; o resto entra em OTHERS
OTHERS = "(outras)"
KEEP_HOURS, KEEP_PAGES, KEEP_COUNTRIES = 30 * 24, 7, 30
SLOW_MIN = 3                     # uma página aberta uma vez só não diz se é lenta
ID = re.compile(r"^(?:\d+|[0-9a-f]{8}-[0-9a-f-]{27}|[0-9a-f]{16,}|(?=[\w-]*\d)(?=[\w-]*[A-Za-z])[\w-]{20,})$")
ASSET = re.compile(r"\.(?:js|mjs|css|map|png|jpe?g|gif|svg|webp|avif|ico|woff2?|ttf|txt|xml|webmanifest|mp4)$", re.I)


def shape(path) -> str:
    """/pedidos/123 e /pedidos/456 são a mesma página; os arquivos do site (imagens, scripts) contam juntos."""
    path = path.split("?")[0][:300] or "/"
    if ASSET.search(path):
        return "(arquivos do site)"
    return "/".join(":id" if ID.match(x) else x for x in path.split("/"))[:160] or "/"


def local_day(ts) -> int:
    """O número do dia no relógio deste servidor, para "hoje" virar à meia-noite daqui."""
    return int((ts + time.localtime(ts).tm_gmtoff) // 86400)


def tally(lines) -> tuple[dict[Any, Any], dict[Any, Any], dict[Any, Any]]:
    """{(endereço, hora): [acessos, erros 4xx, erros 5xx, ms]}, {(endereço, dia, página): [acessos, erros 5xx, ms, maior ms]} e
    {(endereço, dia, rede de onde veio): acessos}."""
    hours, pages, nets = {}, {}, {}
    for line in lines:
        try:
            r = json.loads(line)
            host, path = r["request"]["host"].rsplit(":", 1)[0].lower() if ":" in r["request"]["host"] else r["request"]["host"].lower(), r["request"]["uri"]
            ts, status, ms = float(r["ts"]), int(r["status"]), float(r["duration"]) * 1000
        except (ValueError, KeyError, TypeError, AttributeError):
            continue
        h = hours.setdefault((host, int(ts // 3600)), [0, 0, 0, 0.0])
        h[0] += 1
        h[1] += 400 <= status < 500
        h[2] += status >= 500
        h[3] += ms
        p = pages.setdefault((host, int(ts // 86400), shape(path)), [0, 0, 0.0, 0.0])
        p[0] += 1
        p[1] += status >= 500
        p[2] += ms
        p[3] = max(p[3], ms)
        if net := r["request"].get("client_ip"):
            key = (host, local_day(ts), str(net))
            nets[key] = nets.get(key, 0) + 1
    return hours, pages, nets


class VisitsMixin(Area):
    _visits_at = None           # (arquivo, posição) até onde já foi lido

    def visits_tick(self) -> None:
        """Soma o que chegou desde a última leitura."""
        if self.db.setting("proxy_enabled") != "1":
            return
        self._log_as_expected()
        now, where = self.engine.read_proxy_log(LOG, self._visits_at or self._visits_saved(), READ_MAX)
        if where is None:
            return
        cut = now.rfind(b"\n") + 1              # a última linha pode estar pela metade
        self._visits_at = (where[0], where[1] + cut)
        if cut:
            self._visits_add(now[:cut].decode("utf-8", "replace").splitlines())
        self.db.set_setting("visits_at", json.dumps(self._visits_at))

    def _log_as_expected(self) -> None:
        """Depois de uma atualização do painel, o proxy ainda usa o arquivo da versão anterior, que pode registrar menos."""
        file = self.cfg.data_dir / "proxy" / "Caddyfile"
        if file.is_file() and proxymod.LOGS % LOG not in file.read_text(encoding="utf-8"):
            self.p.machines.sync_proxy()

    def _visits_saved(self) -> tuple[Any, ...] | None:
        try:
            return tuple(json.loads(self.db.setting("visits_at") or "null") or ()) or None
        except ValueError:
            return None

    def _visits_add(self, lines) -> None:
        hours, pages, nets = tally(lines)
        owner = {d: a["id"] for a in self.db.q("SELECT * FROM apps WHERE domain!=''") for d, leads_to in self.app_domains(a) if not leads_to}
        self.db.many("INSERT INTO app_visits(app_id,hour,hits,err4,err5,ms) VALUES(?,?,?,?,?,?) ON CONFLICT(app_id,hour) DO UPDATE SET hits=hits+excluded.hits, err4=err4+excluded.err4, "
                     "err5=err5+excluded.err5, ms=ms+excluded.ms", [(owner[h], hour, *v) for (h, hour), v in hours.items() if h in owner])
        known = {}
        rows = []
        for (host, day, path), v in pages.items():
            if host not in owner:
                continue
            key = (owner[host], day)
            seen = known.setdefault(key, {r["path"] for r in self.db.q("SELECT path FROM app_pages WHERE app_id=? AND day=?", key)})
            if path not in seen and len(seen) >= PATHS_MAX:
                path = OTHERS
            seen.add(path)
            rows.append((*key, path, *v))
        self.db.many("INSERT INTO app_pages(app_id,day,path,hits,err5,ms,ms_max) VALUES(?,?,?,?,?,?,?) ON CONFLICT(app_id,day,path) DO UPDATE SET hits=hits+excluded.hits, err5=err5+excluded.err5, "
                     "ms=ms+excluded.ms, ms_max=max(ms_max,excluded.ms_max)", rows)

        self._countries_add({(owner[host], day, net): n for (host, day, net), n in nets.items() if host in owner})

    def _countries_add(self, nets) -> None:
        if not nets:
            return
        table, rows = geoip.Countries(), {}
        found = {net: table.find(net) for net in {net for _, _, net in nets}}
        for (app_id, day, net), n in nets.items():
            key = (app_id, day, found[net])
            rows[key] = rows.get(key, 0) + n
        self.db.many("INSERT INTO app_countries(app_id,day,country,hits) VALUES(?,?,?,?) ON CONFLICT(app_id,day,country) DO UPDATE SET hits=hits+excluded.hits", [(*k, n) for k, n in rows.items()])

    def visits_cleanup(self) -> None:
        now = time.time()
        self.db.x("DELETE FROM app_visits WHERE hour<?", (int(now // 3600) - KEEP_HOURS,))
        self.db.x("DELETE FROM app_pages WHERE day<?", (int(now // 86400) - KEEP_PAGES,))
        self.db.x("DELETE FROM app_countries WHERE day<=?", (local_day(now) - KEEP_COUNTRIES,))

    def visits_map(self, days=7, app_id=None) -> dict[str, Any]:
        """De onde vêm os acessos de todas as aplicações, ou de uma: [{code, hits}] do maior para o menor. "local" é a rede daqui, e "" o que a tabela não conhece."""
        since = local_day(time.time()) - max(1, min(int(days or 7), KEEP_COUNTRIES))
        one = [self.p.apps.get_app(int(app_id))["id"]] if app_id else []
        rows = self.db.q(f"SELECT country code, SUM(hits) hits FROM app_countries WHERE day>? {'AND app_id=?' if one else ''} GROUP BY country ORDER BY hits DESC, country", (since, *one))
        return {"proxy": self.db.setting("proxy_enabled") == "1", "places": rows, "table_from": geoip.DATA_FROM,
                "apps": self.db.q("SELECT id, name FROM apps WHERE domain!='' ORDER BY name")}

    def app_visits(self, app_id, hours=24) -> dict[str, Any]:
        """O que a aba Métricas mostra. Os horários sem acesso aparecem com zero."""
        a, hours = self.p.apps.get_app(app_id), max(1, min(int(hours or 24), KEEP_HOURS))
        why = "" if a["domain"] and self.db.setting("proxy_enabled") == "1" else "domain" if not a["domain"] else "proxy"
        last = int(time.time() // 3600)
        seen = {r["hour"]: r for r in self.db.q("SELECT * FROM app_visits WHERE app_id=? AND hour>?", (app_id, last - hours))}
        points = [{"ts": h * 3600, **{k: (seen.get(h) or {}).get(k, 0) for k in ("hits", "err4", "err5")}} for h in range(last - hours + 1, last + 1)]
        total = {k: sum(r[k] for r in seen.values()) for k in ("hits", "err4", "err5", "ms")}
        day = int(time.time() // 86400) - (hours - 1) // 24
        pages = [{"path": r["path"], "hits": r["hits"], "err5": r["err5"], "ms": round(r["ms"] / r["hits"], 1), "ms_max": round(r["ms_max"], 1)}
                 for r in self.db.q("SELECT path, SUM(hits) hits, SUM(err5) err5, SUM(ms) ms, MAX(ms_max) ms_max FROM app_pages WHERE app_id=? AND day>=? GROUP BY path", (app_id, day))]
        days = -(-hours // 24)
        return {"why": why, "countries": self.visits_map(days, app_id)["places"][:8], "points": points, "hits": total["hits"], "err4": total["err4"], "err5": total["err5"], "ms": round(total["ms"] / total["hits"], 1) if total["hits"] else None,
                "slow": sorted((p for p in pages if p["hits"] >= SLOW_MIN), key=lambda p: -p["ms"])[:8], "failing": sorted((p for p in pages if p["err5"]), key=lambda p: -p["err5"])[:8],
                "top": sorted(pages, key=lambda p: -p["hits"])[:8]}
