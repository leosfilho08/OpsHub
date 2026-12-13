import sqlite3
import threading
import time

SCHEMA = """
CREATE TABLE IF NOT EXISTS users(id INTEGER PRIMARY KEY, username TEXT UNIQUE NOT NULL, pass_hash TEXT NOT NULL,
  role TEXT NOT NULL CHECK(role IN ('admin','dev','viewer')), disabled INTEGER DEFAULT 0, created_at REAL);
CREATE TABLE IF NOT EXISTS tokens(token_hash TEXT PRIMARY KEY, user_id INTEGER NOT NULL, expires_at REAL NOT NULL, kind TEXT DEFAULT 'session', label TEXT);
CREATE TABLE IF NOT EXISTS apps(id INTEGER PRIMARY KEY, name TEXT UNIQUE NOT NULL, slug TEXT UNIQUE NOT NULL,
  repo_url TEXT NOT NULL, git_token TEXT DEFAULT '', branch TEXT DEFAULT 'main', context_dir TEXT DEFAULT '.',
  dockerfile TEXT DEFAULT 'Dockerfile', container_port INTEGER DEFAULT 3000, host_port INTEGER UNIQUE,
  health_path TEXT DEFAULT '/health', test_image TEXT DEFAULT '', test_command TEXT DEFAULT '',
  trivy INTEGER DEFAULT 0, auto_deploy INTEGER DEFAULT 1, replicas INTEGER DEFAULT 1, server_ids TEXT DEFAULT '', domain TEXT DEFAULT '', require_approval INTEGER DEFAULT 0, backup_before_deploy INTEGER DEFAULT 0, release_command TEXT DEFAULT '', repo_env TEXT DEFAULT '{}', webhook_secret TEXT, last_seen_sha TEXT DEFAULT '',
  current_deployment_id INTEGER, memory TEXT DEFAULT '512m', cpus TEXT DEFAULT '1', created_at REAL);
CREATE TABLE IF NOT EXISTS envs(app_id INTEGER NOT NULL, key TEXT NOT NULL, value TEXT NOT NULL, secret INTEGER DEFAULT 1, PRIMARY KEY(app_id,key));
CREATE TABLE IF NOT EXISTS deployments(id INTEGER PRIMARY KEY, app_id INTEGER NOT NULL, commit_sha TEXT, commit_msg TEXT,
  commit_author TEXT, branch TEXT, trigger TEXT, status TEXT, image TEXT, started_at REAL, finished_at REAL,
  created_by TEXT, rollback_of INTEGER, note TEXT DEFAULT '', approval TEXT DEFAULT '', approved_by TEXT DEFAULT '');
CREATE INDEX IF NOT EXISTS ix_dep_app ON deployments(app_id,id);
CREATE TABLE IF NOT EXISTS stages(id INTEGER PRIMARY KEY, deployment_id INTEGER NOT NULL, ord INTEGER, name TEXT,
  status TEXT DEFAULT 'pending', started_at REAL, finished_at REAL, log TEXT DEFAULT '');
CREATE INDEX IF NOT EXISTS ix_stage_dep ON stages(deployment_id,ord);
CREATE TABLE IF NOT EXISTS databases(id INTEGER PRIMARY KEY, name TEXT UNIQUE NOT NULL, engine TEXT NOT NULL,
  container TEXT, volume TEXT, db_name TEXT, db_user TEXT, db_password TEXT, port INTEGER, status TEXT DEFAULT 'created', created_at REAL,
  backup_every_h INTEGER DEFAULT 24, backup_keep INTEGER DEFAULT 7, last_backup_at REAL);
CREATE TABLE IF NOT EXISTS diagram_pos(id TEXT PRIMARY KEY, x REAL NOT NULL, y REAL NOT NULL);
CREATE TABLE IF NOT EXISTS app_databases(app_id INTEGER NOT NULL, database_id INTEGER NOT NULL, env_name TEXT NOT NULL, PRIMARY KEY(app_id,database_id));
CREATE TABLE IF NOT EXISTS samples(ts REAL, app_id INTEGER, cpu REAL, mem_mb REAL, healthy INTEGER, latency_ms REAL, up INTEGER DEFAULT 1, total INTEGER DEFAULT 1);
CREATE INDEX IF NOT EXISTS ix_samples ON samples(app_id,ts);
CREATE TABLE IF NOT EXISTS audit(id INTEGER PRIMARY KEY, ts REAL, user TEXT, action TEXT, target TEXT, detail TEXT, ip TEXT);
CREATE TABLE IF NOT EXISTS replicas(app_id INTEGER NOT NULL, idx INTEGER NOT NULL, server_id INTEGER, host_port INTEGER NOT NULL, PRIMARY KEY(app_id, idx));
CREATE TABLE IF NOT EXISTS servers(id INTEGER PRIMARY KEY, name TEXT UNIQUE NOT NULL, host TEXT NOT NULL, ssh_user TEXT NOT NULL, ssh_port INTEGER DEFAULT 22, status TEXT DEFAULT 'unknown', detail TEXT DEFAULT '', checked_at REAL, created_at REAL);
CREATE TABLE IF NOT EXISTS env_groups(id INTEGER PRIMARY KEY, name TEXT UNIQUE NOT NULL, description TEXT DEFAULT '');
CREATE TABLE IF NOT EXISTS env_group_vars(group_id INTEGER NOT NULL, key TEXT NOT NULL, value TEXT NOT NULL, secret INTEGER DEFAULT 1, PRIMARY KEY(group_id,key));
CREATE TABLE IF NOT EXISTS app_env_groups(app_id INTEGER NOT NULL, group_id INTEGER NOT NULL, PRIMARY KEY(app_id,group_id));
CREATE TABLE IF NOT EXISTS app_volumes(app_id INTEGER NOT NULL, name TEXT NOT NULL, path TEXT NOT NULL, PRIMARY KEY(app_id,name));
CREATE TABLE IF NOT EXISTS backups(id INTEGER PRIMARY KEY, kind TEXT NOT NULL, ref_id INTEGER, ref_name TEXT, file TEXT, size INTEGER DEFAULT 0, sha256 TEXT DEFAULT '',
  status TEXT DEFAULT 'running', trigger TEXT DEFAULT 'manual', created_by TEXT, created_at REAL, note TEXT DEFAULT '');
CREATE INDEX IF NOT EXISTS ix_backups ON backups(kind,ref_id,id);
CREATE TABLE IF NOT EXISTS host_samples(ts REAL, cpu REAL, load1 REAL, mem_used_mb REAL, mem_total_mb REAL, disk_used_gb REAL, disk_total_gb REAL);
CREATE TABLE IF NOT EXISTS ctr_samples(ts REAL, kind TEXT, ref_id INTEGER, name TEXT, server TEXT, cpu REAL, mem_mb REAL, up INTEGER);
CREATE INDEX IF NOT EXISTS ix_ctr ON ctr_samples(kind,ref_id,ts);
CREATE TABLE IF NOT EXISTS alerts(id INTEGER PRIMARY KEY, key TEXT NOT NULL, severity TEXT, title TEXT, detail TEXT, since REAL, resolved_at REAL);
CREATE INDEX IF NOT EXISTS ix_alerts ON alerts(key,resolved_at);
CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS findings(key TEXT PRIMARY KEY, category TEXT, severity TEXT, title TEXT, detail TEXT, hint TEXT, ref TEXT DEFAULT '', since REAL, updated_at REAL, resolved_at REAL);
CREATE TABLE IF NOT EXISTS ansible_runs(id INTEGER PRIMARY KEY, playbook TEXT, started_at REAL, duration REAL, status TEXT, check_mode INTEGER DEFAULT 0,
  ok INTEGER DEFAULT 0, changed INTEGER DEFAULT 0, failed INTEGER DEFAULT 0, unreachable INTEGER DEFAULT 0, skipped INTEGER DEFAULT 0, hosts TEXT DEFAULT '[]', failures TEXT DEFAULT '[]', source TEXT DEFAULT '', created_at REAL);
CREATE TABLE IF NOT EXISTS gh_state(app_id INTEGER PRIMARY KEY, data TEXT, updated_at REAL);
CREATE TABLE IF NOT EXISTS cron_runs(id INTEGER PRIMARY KEY, app_id INTEGER NOT NULL, trigger TEXT, status TEXT, started_at REAL, finished_at REAL, log TEXT DEFAULT '');
CREATE INDEX IF NOT EXISTS ix_cron ON cron_runs(app_id,id);
CREATE TABLE IF NOT EXISTS rollout_steps(id INTEGER PRIMARY KEY, deployment_id INTEGER NOT NULL, step INTEGER, weight INTEGER, probes INTEGER, errors INTEGER, avg_ms REAL, p95_ms REAL, baseline_ms REAL, ok INTEGER, ts REAL);
CREATE TABLE IF NOT EXISTS clients(id INTEGER PRIMARY KEY, name TEXT UNIQUE NOT NULL, slug TEXT UNIQUE NOT NULL, status_token TEXT NOT NULL, status_public INTEGER DEFAULT 1, title TEXT DEFAULT '', contact TEXT DEFAULT '', price_cpu_h REAL DEFAULT 0, price_gb_h REAL DEFAULT 0, price_backup_gb REAL DEFAULT 0, created_at REAL);
CREATE TABLE IF NOT EXISTS usage_hourly(hour INTEGER NOT NULL, app_id INTEGER NOT NULL, n INTEGER DEFAULT 0, up_n INTEGER DEFAULT 0, cpu_sum REAL DEFAULT 0, mem_sum REAL DEFAULT 0, lat_sum REAL DEFAULT 0, lat_n INTEGER DEFAULT 0, PRIMARY KEY(hour,app_id));
CREATE TABLE IF NOT EXISTS used_actions(token_id TEXT PRIMARY KEY, used_at REAL, by TEXT);
CREATE TABLE IF NOT EXISTS infra_workspaces(id INTEGER PRIMARY KEY, name TEXT UNIQUE NOT NULL, path TEXT NOT NULL, vars TEXT DEFAULT '{}', secret_vars TEXT DEFAULT '[]', var_file TEXT DEFAULT '', backend TEXT DEFAULT 'local', last_plan_id INTEGER, created_at REAL);
CREATE TABLE IF NOT EXISTS infra_runs(id INTEGER PRIMARY KEY, workspace_id INTEGER NOT NULL, action TEXT, status TEXT, started_at REAL, finished_at REAL, created_by TEXT, summary TEXT DEFAULT '', log TEXT DEFAULT '', plan_hash TEXT DEFAULT '', applied_by TEXT DEFAULT '');
CREATE TABLE IF NOT EXISTS scans(id INTEGER PRIMARY KEY, app_id INTEGER, deployment_id INTEGER, image TEXT, ts REAL, ok INTEGER, ran INTEGER, summary TEXT);
CREATE INDEX IF NOT EXISTS ix_scans ON scans(app_id,id);
"""


MIGRATIONS = [  # bancos criados na versão 1 ganham as colunas novas
    "ALTER TABLE apps ADD COLUMN replicas INTEGER DEFAULT 1",
    "ALTER TABLE apps ADD COLUMN server_ids TEXT DEFAULT ''",
    "ALTER TABLE apps ADD COLUMN domain TEXT DEFAULT ''",
    "ALTER TABLE apps ADD COLUMN require_approval INTEGER DEFAULT 0",
    "ALTER TABLE deployments ADD COLUMN approval TEXT DEFAULT ''",
    "ALTER TABLE deployments ADD COLUMN approved_by TEXT DEFAULT ''",
    "ALTER TABLE deployments ADD COLUMN snapshot TEXT DEFAULT ''",
    "ALTER TABLE deployments ADD COLUMN target_sha TEXT DEFAULT ''",
    "ALTER TABLE apps ADD COLUMN pipeline_toml TEXT DEFAULT ''",
    "ALTER TABLE samples ADD COLUMN up INTEGER DEFAULT 1",
    "ALTER TABLE samples ADD COLUMN total INTEGER DEFAULT 1",
    "ALTER TABLE apps ADD COLUMN backup_before_deploy INTEGER DEFAULT 0",
    "ALTER TABLE apps ADD COLUMN release_command TEXT DEFAULT ''",
    "ALTER TABLE apps ADD COLUMN repo_env TEXT DEFAULT '{}'",
    "ALTER TABLE databases ADD COLUMN backup_every_h INTEGER DEFAULT 24",
    "ALTER TABLE databases ADD COLUMN backup_keep INTEGER DEFAULT 7",
    "ALTER TABLE databases ADD COLUMN last_backup_at REAL",
    "ALTER TABLE apps ADD COLUMN require_ci INTEGER DEFAULT 0",
    "ALTER TABLE apps ADD COLUMN custom_stages TEXT DEFAULT '[]'",
    "ALTER TABLE apps ADD COLUMN kind TEXT DEFAULT 'web'",
    "ALTER TABLE apps ADD COLUMN schedule TEXT DEFAULT ''",
    "ALTER TABLE apps ADD COLUMN run_command TEXT DEFAULT ''",
    "ALTER TABLE apps ADD COLUMN strategy TEXT DEFAULT 'rolling'",
    "ALTER TABLE apps ADD COLUMN rollout TEXT DEFAULT '{}'",
    "ALTER TABLE apps ADD COLUMN client_id INTEGER",
    "ALTER TABLE apps ADD COLUMN preview_of INTEGER",
    "ALTER TABLE apps ADD COLUMN pr_number INTEGER",
    "ALTER TABLE apps ADD COLUMN pr_title TEXT DEFAULT ''",
    "ALTER TABLE apps ADD COLUMN previews_enabled INTEGER DEFAULT 0",
    "ALTER TABLE deployments ADD COLUMN diagnosis TEXT DEFAULT ''",
    "ALTER TABLE apps ADD COLUMN preview_opts TEXT DEFAULT '{}'",
    "ALTER TABLE apps ADD COLUMN preview_db INTEGER",
]


class DB:
    def __init__(self, path):
        self.conn = sqlite3.connect(str(path), check_same_thread=False, isolation_level=None)
        self.conn.row_factory = sqlite3.Row
        self.lock = threading.RLock()
        with self.lock:
            self.conn.execute("PRAGMA journal_mode=WAL")
            self.conn.execute("PRAGMA foreign_keys=ON")
            self.conn.executescript(SCHEMA)
            for m in MIGRATIONS:
                try:
                    self.conn.execute(m)
                except sqlite3.OperationalError:
                    pass  # coluna já existe

    def q(self, sql, args=()):
        with self.lock:
            return [dict(r) for r in self.conn.execute(sql, args).fetchall()]

    def one(self, sql, args=()):
        rows = self.q(sql, args)
        return rows[0] if rows else None

    def x(self, sql, args=()):
        with self.lock:
            return self.conn.execute(sql, args).lastrowid

    def setting(self, key, default=""):
        r = self.one("SELECT value FROM settings WHERE key=?", (key,))
        return r["value"] if r else default

    def set_setting(self, key, value):
        self.x("INSERT INTO settings(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", (key, value))

    def audit(self, user, action, target="", detail="", ip=""):
        self.x("INSERT INTO audit(ts,user,action,target,detail,ip) VALUES(?,?,?,?,?,?)", (time.time(), user, action, target, detail[:500], ip))
