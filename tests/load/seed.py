"""Pasta de dados com histórico fictício: aplicações, publicações, amostras de 24 horas e de 7 dias, auditoria e sessões abertas."""
import random
import secrets
import time

from panel.config import Config
from panel.security import token_hash
from panel.service import Panel

PASSWORD = "Carga-Teste-2026"
DEPLOYS, STAGES, AUDIT = 20, ("Código", "Testes", "Build", "Segurança", "Candidato", "Deploy", "Smoke"), 20_000


def _insert(conn, table, rows):
    conn.executemany(f"INSERT INTO {table}({','.join(rows[0])}) VALUES({','.join('?' * len(rows[0]))})", [tuple(r.values()) for r in rows])


def seed(folder, apps, sessions=200):
    """Monta a pasta e devolve os tokens das sessões abertas (uma por pessoa simulada)."""
    import os
    os.environ["PANEL_ADMIN_PASSWORD"] = PASSWORD
    panel = Panel(Config(data_dir=folder, background=False))
    conn, now, rnd = panel.db.conn, time.time(), random.Random(1)
    conn.execute("BEGIN")
    for i in range(1, apps + 1):
        first = i * 1000
        _insert(conn, "apps", [{"id": i, "name": f"app-{i}", "slug": f"app-{i}", "repo_url": "https://exemplo.invalid/r.git", "host_port": 30000 + i, "auto_deploy": 0,
                                "webhook_secret": panel.db.seal(secrets.token_hex(16)), "current_deployment_id": first + DEPLOYS - 1, "created_at": now - 90 * 86400}])
        _insert(conn, "replicas", [{"app_id": i, "idx": 0, "host_port": 30000 + i}])
        _insert(conn, "deployments", [{"id": first + k, "app_id": i, "commit_sha": secrets.token_hex(20), "commit_msg": f"Mudança {k}", "commit_author": "Ana", "branch": "main",
                                       "trigger": "manual", "status": "success", "image": f"tb-app-{i}:{k}", "started_at": now - (DEPLOYS - k) * 80000,
                                       "finished_at": now - (DEPLOYS - k) * 80000 + 90, "created_by": "admin"} for k in range(DEPLOYS)])
        _insert(conn, "stages", [{"deployment_id": first + k, "ord": o, "name": name, "status": "success", "started_at": now, "finished_at": now + 5, "log": "linha de log\n" * 40}
                                 for k in range(DEPLOYS) for o, name in enumerate(STAGES)])
        _insert(conn, "samples", [{"ts": now - 86400 + 15 * k, "app_id": i, "cpu": rnd.random() * 20, "mem_mb": 80, "healthy": 1, "latency_ms": rnd.random() * 30, "up": 1, "total": 1}
                                  for k in range(5760)])
        _insert(conn, "ctr_samples", [{"ts": now - 7 * 86400 + 15 * k, "kind": "app", "ref_id": i, "name": f"tb-app-{i}", "server": "local", "cpu": 5.0, "mem_mb": 80, "up": 1}
                                      for k in range(40320)])
    _insert(conn, "host_samples", [{"ts": now - 7 * 86400 + 15 * k, "cpu": rnd.random() * 50, "load1": 1, "mem_used_mb": 4000, "mem_total_mb": 16000, "disk_used_gb": 30, "disk_total_gb": 250}
                                   for k in range(40320)])
    _insert(conn, "audit", [{"ts": now - k * 60, "user": "admin", "action": "deploy.inicio", "target": f"app-{k % apps + 1}", "detail": "", "ip": "127.0.0.1"} for k in range(AUDIT)])
    who = conn.execute("SELECT id FROM users").fetchone()[0]
    tokens = [secrets.token_urlsafe(32) for _ in range(sessions)]
    _insert(conn, "tokens", [{"token_hash": token_hash(t), "user_id": who, "expires_at": now + 86400, "kind": "session", "created_at": now, "last_seen": now} for t in tokens])
    conn.execute("COMMIT")
    conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    conn.close()
    return tokens
