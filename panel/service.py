"""O `Panel` reúne as regras de negócio. Cada assunto mora no seu módulo, como um mixin; aqui fica só a montagem."""
import os
import threading
import time

from . import gitops, legacy, security
from .notify import Notifier
from .apitokens import ApiTokensMixin
from .appconfig import AppConfigMixin
from .appstop import AppStopMixin
from .envchanges import EnvChangesMixin
from .backups import BackupsMixin
from .busy import BusyMixin
from .lan import LanMixin
from .prepare import PrepareMixin
from .slowstage import SlowStageMixin
from .rebuild import RebuildMixin
from .restoring import RestoringMixin
from .restoretest import RestoreTestMixin
from .pitr import PitrMixin
from .servicebackup import ServiceBackupMixin
from .monitor import MonitorMixin
from .monstack import MonStackMixin
from .monversions import MonVersionsMixin
from .observability import ObservabilityMixin
from .offsite import OffsiteMixin
from .github import GitHubMixin
from .githubapp import GitHubAppMixin
from .gitaccount import GitAccountMixin
from .history import HistoryMixin
from .ansiblecfg import AnsibleCfgMixin
from .inbox import InboxMixin
from .otp import OtpMixin
from .doctor import DoctorMixin
from .extras import ExtrasMixin
from .about import AboutMixin
from .firststeps import FirstStepsMixin
from .ciview import CiViewMixin
from .updater import UpdaterMixin
from .hookwizard import HookWizardMixin
from .publish import PublishMixin
from .usage import UsageMixin
from .usagealerts import UsageAlertsMixin
from .certwatch import CertWatchMixin
from .heartbeat import HeartbeatMixin
from .pwpolicy import PwPolicyMixin
from .aftercrash import AfterCrashMixin
from .ansible import AnsibleMixin
from .dockerhost import DockerHostMixin
from .diagram import DiagramMixin
from .versions import VersionsMixin
from .pipedefaults import PipelineDefaultsMixin
from .diagnose import DiagnoseMixin
from .assistant import AssistantMixin
from .autofix import AutoFixMixin
from .credentials import CredentialsMixin
from .actions import ActionsMixin
from .jobs import JobsMixin
from .composeapp import ComposeAppMixin
from .extvaults import ExtVaultsMixin
from .hostedvault import HostedVaultMixin
from .environments import EnvironmentsMixin
from .logsearch import LogSearchMixin
from .previews import PreviewsMixin
from .templates import TemplatesMixin
from .clients import ClientsMixin
from .clientaccess import ClientAccessMixin
from .networks import NetworksMixin
from .orgnet import OrgNetMixin
from .ports import PortsMixin
from .orgs import OrgsMixin
from .brand import BrandMixin
from .accounts import AccountMixin
from .prefs import PrefsMixin
from .terminal import TerminalMixin
from .stackrecipes import StackRecipesMixin
from .statuspage import StatusPageMixin
from .storage import StorageMixin
from .catalog import CatalogMixin
from .catalogstack import CatalogStackMixin
from .cataloginstall import CatalogInstallMixin
from .applogo import AppLogoMixin
from .apptech import AppTechMixin
from .cataloginstalled import CatalogInstalledMixin
from .serviceupdate import ServiceUpdateMixin
from .services import ServicesMixin
from .migration import MigrationMixin
from .migration_estimate import MigrationEstimateMixin
from .baseimages import BaseImagesMixin
from .search import SearchMixin
from .secops import SecOpsMixin
from .authx import AuthxMixin
from .infra import InfraMixin
from .files import FilesMixin
from .rollout import TrafficMixin
from .checks import ChecksMixin
from .errors import PanelError
from .users import UsersMixin
from .appdomains import AppDomainsMixin
from .offpage import OffPageMixin
from .visits import VisitsMixin
from .tunnel import TunnelMixin
from .apps import AppsMixin
from .apptests import AppTestsMixin
from .deploys import DeploysMixin
from .dbneeds import DbNeedsMixin
from .dbpage import DbPageMixin
from .deployqueue import DeployQueueMixin
from .duplicate import DuplicateMixin
from .projectsetup import ProjectSetupMixin
from .codechange import CodeChangeMixin
from .depfix import DepFixMixin
from .aifix import AiFixMixin
from .serverpage import ServerPageMixin
from .servers import ServersMixin
from .notifyconfig import NotifyConfigMixin
from .databases import DatabasesMixin
from .auditlog import AuditLogMixin
from .idletests import IdleTestsMixin
from .insights import InsightsMixin
from .toolbox import Toolbox
from .workqueue import WorkQueue
from .background import BackgroundMixin
from .config import Config
from .farm import Farm
from .db import DB
from .engine import DockerEngine


class Panel(AfterCrashMixin, UsersMixin, AppsMixin, AppLogoMixin, AppTechMixin, AppDomainsMixin, OffPageMixin, VisitsMixin, TunnelMixin, DeploysMixin, DeployQueueMixin, DuplicateMixin, ProjectSetupMixin, CodeChangeMixin, DepFixMixin, AiFixMixin, ServersMixin, ServerPageMixin, FilesMixin, NotifyConfigMixin, DatabasesMixin, DbNeedsMixin, DbPageMixin, InsightsMixin, SlowStageMixin, BusyMixin, PrepareMixin, LanMixin, AuditLogMixin, BackgroundMixin, AppConfigMixin, AppStopMixin, EnvChangesMixin, CertWatchMixin, HeartbeatMixin, UsageAlertsMixin, BackupsMixin, ServiceBackupMixin, RestoreTestMixin, PitrMixin, OffsiteMixin, RebuildMixin, RestoringMixin, MonitorMixin, ObservabilityMixin, MonStackMixin, MonVersionsMixin, GitHubMixin, GitHubAppMixin, GitAccountMixin, AnsibleMixin, ChecksMixin, DockerHostMixin, DiagramMixin, VersionsMixin, PipelineDefaultsMixin, DiagnoseMixin, AssistantMixin, AutoFixMixin, CredentialsMixin, ActionsMixin, JobsMixin, ComposeAppMixin, ExtVaultsMixin, HostedVaultMixin, TrafficMixin, PreviewsMixin, EnvironmentsMixin, AppTestsMixin, IdleTestsMixin, LogSearchMixin, TemplatesMixin, ClientsMixin, StatusPageMixin, ClientAccessMixin, OrgNetMixin, NetworksMixin, PortsMixin, OrgsMixin, InfraMixin, BrandMixin, AccountMixin, ApiTokensMixin, PrefsMixin, TerminalMixin, MigrationMixin, MigrationEstimateMixin, BaseImagesMixin, StackRecipesMixin, StorageMixin, CatalogMixin, CatalogStackMixin, CatalogInstallMixin, CatalogInstalledMixin, ServicesMixin, ServiceUpdateMixin, SecOpsMixin, AuthxMixin, HistoryMixin, AnsibleCfgMixin, InboxMixin, OtpMixin, DoctorMixin, ExtrasMixin, AboutMixin, FirstStepsMixin, CiViewMixin, UpdaterMixin, HookWizardMixin, UsageMixin, PublishMixin, PwPolicyMixin, SearchMixin):
    Error = PanelError
    owns_work = True                # um comando no terminal ou o processo das telas abrem o banco sem encerrar o que está em andamento
    simulated_vaults = False        # o cofre de mentira só existe na demonstração e nos testes

    def __init__(self, cfg: Config | None = None, engine=None):
        self.cfg = cfg or Config()
        self.cfg.ensure_dirs()
        self.db = DB(self.cfg.db_path)
        legacy.remember(self.db)
        if legacy.is_old(self.db) and not self.cfg.network_chosen:
            self.cfg.network = legacy.OLD       # o Docker não renomeia uma rede, e os bancos e as aplicações se acham por ela
        self.engine = engine or DockerEngine(self.cfg.network)
        self.limiter = security.LoginLimiter()
        self._terminal_init()
        self._migration_init()
        self.started_at = time.time()
        self._running, self._restarting, self._mu = set(), set(), threading.Lock()
        self._deploy_stops = {}          # publicação em andamento -> halt.Stop
        self._temp_ports = set()
        self._defaults_lock = threading.Lock()
        self._edit_mu = threading.RLock()        # conferir a versão lida e gravar, sem ninguém no meio
        self.threads = []
        self._pitr_jobs = {}
        self._gh_app_init()
        self._db_busy, self._db_mu = set(), threading.Lock()
        self.health_timeout = 45
        self.worker_grace = 5
        self.traffic = {}
        self.approval_timeout = 24 * 3600
        self.notifier = Notifier(self.db)
        self._authx_init()
        self._catalog_init()
        self._tech_init()
        self._adopt_catalog_databases()
        self._extvaults_init()
        self._health = {}
        self.stop_flag = threading.Event()
        self.tools = Toolbox(self.engine, self.cfg.data_dir / "ferramentas", self.cfg.tools_isolated and isinstance(self.engine, DockerEngine), self.cfg.release_memory)
        gitops.box = self.tools if self.tools.on else None
        self.work = WorkQueue(self.cfg.build_memory_mb, self.stop_flag)
        self.farm = Farm(self.cfg)
        self._svc_web = {}
        self._installs_init()
        self._extras_init()
        self.ansible_recover()
        self.tests_init()
        self.bootstrap_admin()
        for env, key in (("PANEL_GRAFANA_URL", "grafana_url"), ("PANEL_PROMETHEUS_URL", "prometheus_url"), ("PANEL_ALERTMANAGER_URL", "alertmanager_url"), ("PANEL_PUBLIC_URL", "public_url")):
            if os.environ.get(env) and not self.db.setting(key):
                self.db.set_setting(key, os.environ[env])


class Visitor(Panel):
    """Abre o banco ao lado do painel que está no ar, sem dar por interrompido o que ele está fazendo."""
    owns_work = False
