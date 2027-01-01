"""O `Panel` é o painel inteiro: o banco, o motor do Docker, o que está em andamento e as áreas (areas.py), onde moram as regras de negócio.

`panel.deploys.start_deploy(...)` diz de quem é a regra. O nome sozinho, `panel.start_deploy(...)`, também chega nela: os testes e o processo das
rotinas (routines.py), que recebem o nome por fora, usam assim."""
import os
import threading
import time
from typing import Any

from . import areas, gitops, legacy, security
from .area import Area
from .config import Config
from .db import DB
from .engine import DockerEngine
from .errors import PanelError
from .farm import Farm
from .notify import Notifier
from .toolbox import Toolbox
from .workqueue import WorkQueue


def _names() -> dict[Any, Any]:
    """{nome: área dona}. Nenhum nome se repete entre as áreas (test_areas.py)."""
    return {name: key for key, cls in areas.AREAS.items() for part in cls.__mro__ if part not in (Area, object) for name in vars(part) if not name.startswith("__") and name != "needs"}


OWNER = _names()


class Panel:
    Error = PanelError
    owns_work = True                # um comando no terminal ou o processo das telas abrem o banco sem encerrar o que está em andamento
    simulated_vaults = False        # o cofre de mentira só existe na demonstração e nos testes
    require = staticmethod(Area.require)
    access: areas.Access
    orgs: areas.Orgs
    apps: areas.Apps
    deploys: areas.Deploys
    testing: areas.Testing
    network: areas.Network
    machines: areas.Machines
    data: areas.Data
    copies: areas.Copies
    monitoring: areas.Monitoring
    git: areas.Git
    assistant: areas.Assistant
    security: areas.Security
    vaults: areas.Vaults
    catalog: areas.Catalog
    ansible: areas.Ansible
    cloud: areas.Cloud
    system: areas.System

    def __init__(self, cfg: Config | None = None, engine=None) -> None:
        for key, cls in areas.AREAS.items():
            setattr(self, key, self._area(key, cls))
        self.cfg = cfg or Config()
        self.cfg.ensure_dirs()
        self.db = DB(self.cfg.db_path)
        legacy.remember(self.db)
        if legacy.is_old(self.db) and not self.cfg.network_chosen:
            self.cfg.network = legacy.born_as(self.db)       # o Docker não renomeia uma rede, e os bancos e as aplicações se acham por ela
        self.engine = engine or DockerEngine(self.cfg.network)
        self.limiter = security.LoginLimiter()
        self.machines._terminal_init()
        self.cloud._migration_init()
        self.started_at = time.time()
        self._running, self._restarting, self._mu = set(), set(), threading.Lock()
        self._deploy_stops = {}          # publicação em andamento -> halt.Stop
        self._temp_ports = set()
        self._defaults_lock = threading.Lock()
        self._edit_mu = threading.RLock()        # conferir a versão lida e gravar, sem ninguém no meio
        self.threads = []
        self._pitr_jobs = {}
        self.git._gh_app_init()
        self._db_busy, self._db_mu = set(), threading.Lock()
        self.health_timeout = 45
        self.worker_grace = 5
        self.traffic = {}
        self.approval_timeout = 24 * 3600
        self.notifier = Notifier(self.db)
        self.access._authx_init()
        self.catalog._catalog_init()
        self.apps._tech_init()
        self.data._adopt_catalog_databases()
        self.vaults._extvaults_init()
        self._health = {}
        self.stop_flag = threading.Event()
        self.tools = Toolbox(self.engine, self.cfg.data_dir / "ferramentas", self.cfg.tools_isolated and isinstance(self.engine, DockerEngine), self.cfg.release_memory)
        gitops.box = self.tools if self.tools.on else None
        self.work = WorkQueue(self.cfg.build_memory_mb, self.stop_flag)
        self.farm = Farm(self.cfg)
        self._svc_web = {}
        self.catalog._installs_init()
        self.system._extras_init()
        self.ansible.ansible_recover()
        self.testing.tests_init()
        self.access.bootstrap_admin()
        for env, key in (("PANEL_GRAFANA_URL", "grafana_url"), ("PANEL_PROMETHEUS_URL", "prometheus_url"), ("PANEL_ALERTMANAGER_URL", "alertmanager_url"), ("PANEL_PUBLIC_URL", "public_url")):
            if os.environ.get(env) and not self.db.setting(key):
                self.db.set_setting(key, os.environ[env])

    def _area(self, key: str, cls: type) -> Any:
        """Monta uma área. O processo das telas (routines.py) troca aqui os métodos que rodam no outro processo."""
        return cls(self)

    def __getattr__(self, name: str) -> Any:
        """Só é chamado para o que não é do próprio painel."""
        if name in OWNER:
            return getattr(getattr(self, OWNER[name]), name)
        for area in (vars(self)[key] for key in areas.AREAS if key in vars(self)):
            if name in vars(area):          # o que uma área criou ao ligar
                return vars(area)[name]
        raise AttributeError(f"o painel não tem {name!r}")

    def __setattr__(self, name: str, value: Any) -> None:
        """Trocar uma peça (um leitor, um transporte) pelo nome chega na área dona dela."""
        if name in OWNER:
            setattr(getattr(self, OWNER[name]), name, value)
        else:
            object.__setattr__(self, name, value)


class Visitor(Panel):
    """Abre o banco ao lado do painel que está no ar, sem dar por interrompido o que ele está fazendo."""
    owns_work = False
