"""Acessos de cada aplicação, lidos do registro do proxy: quantos por hora, quantos erros e quais páginas demoram.

O proxy escreve uma linha por acesso em um arquivo que ele mesmo troca quando enche. O painel lê só o que chegou desde a última vez, soma e esquece:
não guarda de quem foi o acesso, nem o que vem depois do "?" no endereço, que pode ter um código ou uma senha."""
import json
import re
import time

LOG = "/data/opshub/acessos.log"
READ_MAX = 16 << 20              # por vez; com mais que isso acumulado, começa do fim: melhor perder um pedaço que travar
PATHS_MAX = 150                  # páginas diferentes por aplicação e dia; o resto entra em OTHERS
OTHERS = "(outras)"
KEEP_HOURS, KEEP_PAGES = 30 * 24, 7
SLOW_MIN = 3                     # uma página aberta uma vez só não diz se é lenta
ID = re.compile(r"^(?:\d+|[0-9a-f]{8}-[0-9a-f-]{27}|[0-9a-f]{16,}|(?=[\w-]*\d)(?=[\w-]*[A-Za-z])[\w-]{20,})$")
ASSET = re.compile(r"\.(?:js|mjs|css|map|png|jpe?g|gif|svg|webp|avif|ico|woff2?|ttf|txt|xml|webmanifest|mp4)$", re.I)


def shape(path):
    """/pedidos/123 e /pedidos/456 são a mesma página; os arquivos do site (imagens, scripts) contam juntos."""
    path = path.split("?")[0][:300] or "/"
    if ASSET.search(path):
        return "(arquivos do site)"
    return "/".join(":id" if ID.match(x) else x for x in path.split("/"))[:160] or "/"


def tally(lines):
    """{(endereço, hora): [acessos, erros 4xx, erros 5xx, ms]} e {(endereço, dia, página): [acessos, erros 5xx, ms, maior ms]}."""
    hours, pages = {}, {}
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
    return hours, pages


class VisitsMixin:
    _visits_at = None           # (arquivo, posição) até onde já foi lido

    def visits_tick(self):
        """Soma o que chegou desde a última leitura."""
        if self.db.setting("proxy_enabled") != "1":
            return
        now, where = self.engine.read_proxy_log(LOG, self._visits_at or self._visits_saved(), READ_MAX)
        if where is None:
            return
        cut = now.rfind(b"\n") + 1              # a última linha pode estar pela metade
        self._visits_at = (where[0], where[1] + cut)
        if cut:
            self._visits_add(now[:cut].decode("utf-8", "replace").splitlines())
        self.db.set_setting("visits_at", json.dumps(self._visits_at))

    def _visits_saved(self):
        try:
            return tuple(json.loads(self.db.setting("visits_at") or "null") or ()) or None
        except ValueError:
            return None

    def _visits_add(self, lines):
        hours, pages = tally(lines)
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

    def visits_cleanup(self):
        now = time.time()
        self.db.x("DELETE FROM app_visits WHERE hour<?", (int(now // 3600) - KEEP_HOURS,))
        self.db.x("DELETE FROM app_pages WHERE day<?", (int(now // 86400) - KEEP_PAGES,))

    def app_visits(self, app_id, hours=24):
        """O que a aba Métricas mostra. Os horários sem acesso aparecem com zero."""
        a, hours = self.get_app(app_id), max(1, min(int(hours or 24), KEEP_HOURS))
        why = "" if a["domain"] and self.db.setting("proxy_enabled") == "1" else "domain" if not a["domain"] else "proxy"
        last = int(time.time() // 3600)
        seen = {r["hour"]: r for r in self.db.q("SELECT * FROM app_visits WHERE app_id=? AND hour>?", (app_id, last - hours))}
        points = [{"ts": h * 3600, **{k: (seen.get(h) or {}).get(k, 0) for k in ("hits", "err4", "err5")}} for h in range(last - hours + 1, last + 1)]
        total = {k: sum(r[k] for r in seen.values()) for k in ("hits", "err4", "err5", "ms")}
        day = int(time.time() // 86400) - (hours - 1) // 24
        pages = [{"path": r["path"], "hits": r["hits"], "err5": r["err5"], "ms": round(r["ms"] / r["hits"], 1), "ms_max": round(r["ms_max"], 1)}
                 for r in self.db.q("SELECT path, SUM(hits) hits, SUM(err5) err5, SUM(ms) ms, MAX(ms_max) ms_max FROM app_pages WHERE app_id=? AND day>=? GROUP BY path", (app_id, day))]
        return {"why": why, "points": points, "hits": total["hits"], "err4": total["err4"], "err5": total["err5"], "ms": round(total["ms"] / total["hits"], 1) if total["hits"] else None,
                "slow": sorted((p for p in pages if p["hits"] >= SLOW_MIN), key=lambda p: -p["ms"])[:8], "failing": sorted((p for p in pages if p["err5"]), key=lambda p: -p["err5"])[:8],
                "top": sorted(pages, key=lambda p: -p["hits"])[:8]}
