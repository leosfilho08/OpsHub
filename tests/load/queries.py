"""Quantas consultas cada tela faz no SQLite, quanto tempo levam e quais varrem uma tabela inteira."""
import threading
import time
import urllib.request

from panel.api import serve
from panel.config import Config
from panel.service import Panel

ROUTES = ("/api/overview", "/api/apps", "/api/apps/1", "/api/apps/1/summary", "/api/apps/1/deployments", "/api/apps/1/metrics?hours=6", "/api/monitoring?hours=6",
          "/api/inbox/count", "/api/audit", "/api/databases", "/api/backups", "/api/checks?cached=1", "/api/services/on-air", "/api/onboarding")
GROWS = ("samples", "ctr_samples", "host_samples", "audit", "deployments", "stages", "usage_hourly")      # tabelas que crescem com o uso


def scans(conn, statements):
    """Consultas que leem uma tabela que cresce do começo ao fim, em vez de usar um índice."""
    found = set()
    for sql in statements:
        if not sql.lstrip().upper().startswith(("SELECT", "WITH")):
            continue
        for row in conn.execute("EXPLAIN QUERY PLAN " + sql).fetchall():
            plan = row[3].split()
            if plan[0] == "SCAN" and plan[1] in GROWS and "INDEX" not in plan:
                found.add((plan[1], " ".join(sql.split())[:160]))
    return sorted(found)


def study(folder, token):
    """[{route, status, queries, sql_ms, total_ms, scans}] com o painel dentro deste processo."""
    panel = Panel(Config(data_dir=folder, background=False, rate_auth=10**8))
    server = serve(panel, "127.0.0.1", 0)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    conn, out = panel.db.conn, []

    def ask(path):
        req = urllib.request.Request(f"http://127.0.0.1:{server.server_address[1]}{path}", headers={"Authorization": f"Bearer {token}"})
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                r.read()
                return r.status
        except urllib.error.HTTPError as e:
            return e.code
    original, spent = panel.db.q, [0.0]

    def timed(sql, args=()):
        t0 = time.perf_counter()
        try:
            return original(sql, args)
        finally:
            spent[0] += time.perf_counter() - t0
    panel.db.q = timed
    try:
        for path in ROUTES:
            ask(path)                                  # a primeira enche os caches
            time.sleep(0.01)
            seen = []
            conn.set_trace_callback(seen.append)
            ask(path)
            conn.set_trace_callback(None)
            times = []
            for _ in range(5):
                spent[0], t0 = 0.0, time.perf_counter()
                status = ask(path)
                times.append((time.perf_counter() - t0, spent[0]))
            total, sql = sorted(times)[2]
            out.append({"route": path, "status": status, "queries": len(seen), "sql_ms": sql * 1000, "total_ms": total * 1000, "scans": scans(conn, set(seen))})
    finally:
        server.shutdown()
        server.server_close()
        conn.close()
    return out
