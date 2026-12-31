import os
from pathlib import Path

from . import legacy


class Config:
    def __init__(self, **over) -> None:
        self.data_dir = Path(over.get("data_dir") or os.environ.get("PANEL_DATA", "panel/data")).resolve()
        self.bind = over.get("bind") or os.environ.get("PANEL_BIND", "127.0.0.1")
        self.port = int(over.get("port") or os.environ.get("PANEL_PORT", "8090"))
        self.allow_local_repos = over.get("allow_local_repos", os.environ.get("PANEL_ALLOW_LOCAL_REPOS", "0") == "1")
        self.network_chosen = over.get("network") or os.environ.get("PANEL_NETWORK", "")
        self.network = self.network_chosen or legacy.NAME
        self.temp_port_base = int(over.get("temp_port_base") or os.environ.get("PANEL_TEMP_PORT_BASE", "23000"))      # versão nova em teste (candidato, canário)
        self.port_base = int(over.get("port_base") or os.environ.get("PANEL_PORT_BASE", "13100"))
        self.poll_seconds = int(over.get("poll_seconds") or os.environ.get("PANEL_POLL_SECONDS", "60"))
        self.eco_idle_factor = int(over.get("eco_idle_factor") or os.environ.get("PANEL_ECO_IDLE_FACTOR", "3"))
        self.sample_seconds = int(over.get("sample_seconds") or os.environ.get("PANEL_SAMPLE_SECONDS", "15"))
        self.session_hours = int(over.get("session_hours") or os.environ.get("PANEL_SESSION_HOURS", "12"))
        self.build_memory_mb = int(over.get("build_memory_mb", os.environ.get("PANEL_BUILD_MEMORY_MB") or 1024))       # memória livre que cada build novo precisa encontrar; 0 desliga a fila
        self.release_memory = over.get("release_memory") or os.environ.get("PANEL_RELEASE_MEMORY", "2g")
        self.tools_isolated = over.get("tools_isolated", os.environ.get("PANEL_TOOLS_ISOLATED", "1") != "0")
        self.metrics_bind = over.get("metrics_bind") or os.environ.get("PANEL_METRICS_BIND", "")
        self.metrics_port = int(over.get("metrics_port") or os.environ.get("PANEL_METRICS_PORT", "0") or 0)
        self.background = over.get("background", os.environ.get("PANEL_BACKGROUND", "1") != "0")
        self.routines_process = over.get("routines_process", os.environ.get("PANEL_ROUTINES_PROCESS", "1") != "0")       # publicações e rotinas fora do processo das telas
        self.redis_url = over.get("redis_url") or os.environ.get("PANEL_REDIS_URL", "")                # fila distribuída (farm.py, builder.py)
        self.queue_key = over.get("queue_key") or os.environ.get("PANEL_QUEUE_KEY", "")
        self.builder_name = over.get("builder_name") or os.environ.get("PANEL_BUILDER_NAME", "")
        self.trusted_proxies = over.get("trusted_proxies", os.environ.get("PANEL_TRUSTED_PROXIES", ""))
        self.tls_cert = over.get("tls_cert") or os.environ.get("PANEL_TLS_CERT", "")
        self.tls_key = over.get("tls_key") or os.environ.get("PANEL_TLS_KEY", "")
        self.idle_minutes = int(over.get("idle_minutes") or os.environ.get("PANEL_SESSION_IDLE_MINUTES", "240"))
        self.log_dir = over.get("log_dir") or os.environ.get("PANEL_LOG_DIR", "")
        self.rate_public = int(over.get("rate_public") or os.environ.get("PANEL_RATE_PUBLIC", "120"))
        self.rate_auth = int(over.get("rate_auth") or os.environ.get("PANEL_RATE_AUTH", "1500"))
        self.admin_user = os.environ.get("PANEL_ADMIN_USER", "admin")
        self.admin_password = os.environ.get("PANEL_ADMIN_PASSWORD", "")

    @property
    def db_path(self):
        return self.data_dir / "panel.db"

    @property
    def repos_dir(self):
        return self.data_dir / "repos"

    @property
    def logs_dir(self):
        return Path(self.log_dir) if self.log_dir else self.data_dir / "logs"

    @property
    def backups_dir(self):
        return self.data_dir / "backups"

    def ensure_dirs(self) -> None:
        for d in (self.data_dir, self.repos_dir, self.backups_dir, self.logs_dir):
            d.mkdir(parents=True, exist_ok=True)
        try:
            os.chmod(self.data_dir, 0o700)
        except OSError:
            pass
