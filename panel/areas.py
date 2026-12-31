"""As áreas do painel. Cada uma junta as partes (mixins) de um assunto, e `needs` diz de quais outras ela depende.

Chamar uma área que não está em `needs` não passa em tests/panel/test_areas.py. A lista existe para a pergunta aparecer na hora de escrever:
esta regra precisa mesmo da outra área, ou está no lugar errado?"""
from .about import AboutMixin
from .accounts import AccountMixin
from .actions import ActionsMixin
from .aftercrash import AfterCrashMixin
from .aifix import AiFixMixin
from .ansible import AnsibleMixin
from .ansiblecfg import AnsibleCfgMixin
from .apitokens import ApiTokensMixin
from .appconfig import AppConfigMixin
from .appdomains import AppDomainsMixin
from .applogo import AppLogoMixin
from .apps import AppsMixin
from .appstop import AppStopMixin
from .apptech import AppTechMixin
from .apptests import AppTestsMixin
from .assistant import AssistantMixin
from .auditlog import AuditLogMixin
from .authx import AuthxMixin
from .autofix import AutoFixMixin
from .background import BackgroundMixin
from .backups import BackupsMixin
from .baseimages import BaseImagesMixin
from .brand import BrandMixin
from .busy import BusyMixin
from .catalog import CatalogMixin
from .cataloginstall import CatalogInstallMixin
from .cataloginstalled import CatalogInstalledMixin
from .catalogstack import CatalogStackMixin
from .certwatch import CertWatchMixin
from .checks import ChecksMixin
from .ciview import CiViewMixin
from .clientaccess import ClientAccessMixin
from .clients import ClientsMixin
from .codechange import CodeChangeMixin
from .composeapp import ComposeAppMixin
from .credentials import CredentialsMixin
from .databases import DatabasesMixin
from .dbneeds import DbNeedsMixin
from .dbpage import DbPageMixin
from .depfix import DepFixMixin
from .deployqueue import DeployQueueMixin
from .deploys import DeploysMixin
from .diagnose import DiagnoseMixin
from .diagram import DiagramMixin
from .dockerhost import DockerHostMixin
from .doctor import DoctorMixin
from .duplicate import DuplicateMixin
from .envchanges import EnvChangesMixin
from .environments import EnvironmentsMixin
from .extras import ExtrasMixin
from .extvaults import ExtVaultsMixin
from .files import FilesMixin
from .firststeps import FirstStepsMixin
from .gitaccount import GitAccountMixin
from .github import GitHubMixin
from .githubapp import GitHubAppMixin
from .heartbeat import HeartbeatMixin
from .history import HistoryMixin
from .hookwizard import HookWizardMixin
from .hostedvault import HostedVaultMixin
from .idletests import IdleTestsMixin
from .inbox import InboxMixin
from .infra import InfraMixin
from .insights import InsightsMixin
from .jobs import JobsMixin
from .lan import LanMixin
from .logsearch import LogSearchMixin
from .migration import MigrationMixin
from .migration_estimate import MigrationEstimateMixin
from .monitor import MonitorMixin
from .monstack import MonStackMixin
from .monversions import MonVersionsMixin
from .networks import NetworksMixin
from .notifyconfig import NotifyConfigMixin
from .observability import ObservabilityMixin
from .offpage import OffPageMixin
from .offsite import OffsiteMixin
from .orgnet import OrgNetMixin
from .orgs import OrgsMixin
from .otp import OtpMixin
from .pipedefaults import PipelineDefaultsMixin
from .pitr import PitrMixin
from .ports import PortsMixin
from .prefs import PrefsMixin
from .prepare import PrepareMixin
from .previews import PreviewsMixin
from .projectsetup import ProjectSetupMixin
from .publish import PublishMixin
from .pwpolicy import PwPolicyMixin
from .rebuild import RebuildMixin
from .restoretest import RestoreTestMixin
from .restoring import RestoringMixin
from .rollout import TrafficMixin
from .search import SearchMixin
from .secops import SecOpsMixin
from .serverpage import ServerPageMixin
from .servers import ServersMixin
from .servicebackup import ServiceBackupMixin
from .services import ServicesMixin
from .serviceupdate import ServiceUpdateMixin
from .slowstage import SlowStageMixin
from .stackrecipes import StackRecipesMixin
from .statuspage import StatusPageMixin
from .storage import StorageMixin
from .templates import TemplatesMixin
from .terminal import TerminalMixin
from .tunnel import TunnelMixin
from .updater import UpdaterMixin
from .usage import UsageMixin
from .usagealerts import UsageAlertsMixin
from .users import UsersMixin
from .versions import VersionsMixin
from .visits import VisitsMixin


class Access(UsersMixin, AccountMixin, ApiTokensMixin, AuthxMixin, OtpMixin, PwPolicyMixin, CredentialsMixin, PrefsMixin, AuditLogMixin, BrandMixin):
    """Quem entra: contas, login, senhas, segundo fator, tokens, credenciais guardadas, marca e auditoria."""
    needs = ("orgs", "network", "machines", "monitoring")


class Orgs(ClientsMixin, ClientAccessMixin, OrgsMixin, StatusPageMixin):
    """Organizações, equipes, o que cada pessoa enxerga e a página de situação pública."""
    needs = ("access", "apps", "network")


class Apps(AppsMixin, AppLogoMixin, AppTechMixin, AppConfigMixin, AppStopMixin, EnvChangesMixin, DuplicateMixin, ProjectSetupMixin, EnvironmentsMixin, PreviewsMixin, TemplatesMixin, ComposeAppMixin, DbNeedsMixin):
    """As aplicações: cadastro, variáveis, ambientes, prévias, modelos e Docker Compose."""
    needs = ("orgs", "deploys", "testing", "network", "machines", "data", "copies", "monitoring", "git", "vaults")


class Deploys(DeploysMixin, DeployQueueMixin, AfterCrashMixin, RestoringMixin, PublishMixin, VersionsMixin, HistoryMixin, ActionsMixin, SlowStageMixin, PipelineDefaultsMixin):
    """Publicar: a fila, as etapas, a volta de versão, o histórico e o padrão da pipeline."""
    needs = ("apps", "testing", "network", "machines", "copies", "git", "assistant", "security", "vaults")


class Testing(AppTestsMixin, IdleTestsMixin, JobsMixin):
    """Os testes das aplicações e as tarefas agendadas."""
    needs = ("apps", "deploys", "machines", "monitoring", "git", "security", "vaults")


class Network(AppDomainsMixin, OffPageMixin, TunnelMixin, NetworksMixin, OrgNetMixin, PortsMixin, LanMixin, TrafficMixin, CertWatchMixin, VisitsMixin):
    """Domínios, portas, redes do Docker, túnel, rede local, certificados e visitas."""
    needs = ("access", "orgs", "apps", "deploys", "machines", "monitoring", "git", "security", "vaults", "catalog")


class Machines(ServersMixin, ServerPageMixin, DockerHostMixin, DiagramMixin, FilesMixin, LogSearchMixin, TerminalMixin, StorageMixin):
    """Os servidores e o que está neles: containers, proxy, terminal, arquivos, logs e discos."""
    needs = ("access", "apps", "testing", "network", "catalog")


class Data(DatabasesMixin, DbPageMixin, PitrMixin):
    """Os bancos de dados e a volta a um minuto exato."""
    needs = ("apps", "deploys", "testing", "network", "machines", "copies", "monitoring", "security")


class Copies(BackupsMixin, ServiceBackupMixin, RestoreTestMixin, OffsiteMixin, RebuildMixin):
    """Backups, restauração, a cópia de fora e a reconstrução em outra máquina."""
    needs = ("apps", "deploys", "machines", "data", "monitoring", "vaults", "catalog")


class Monitoring(MonitorMixin, ObservabilityMixin, MonStackMixin, MonVersionsMixin, HeartbeatMixin, UsageAlertsMixin, UsageMixin, ChecksMixin, BusyMixin, NotifyConfigMixin, InboxMixin):
    """Medidas, alertas, conferências, avisos e notificações."""
    needs = ("access", "orgs", "apps", "machines", "data", "copies", "git", "security", "catalog", "ansible", "system")


class Git(GitHubMixin, GitHubAppMixin, GitAccountMixin, HookWizardMixin, CiViewMixin, CodeChangeMixin):
    """GitHub e GitLab: contas, repositórios, webhooks e as pipelines de lá."""
    needs = ("access", "apps", "network", "monitoring")


class Assistant(AssistantMixin, DiagnoseMixin, AutoFixMixin, AiFixMixin, DepFixMixin):
    """O assistente de IA, o diagnóstico de falhas e as correções automáticas."""
    needs = ("access", "orgs", "apps", "deploys", "git", "security")


class Security(SecOpsMixin, BaseImagesMixin):
    """Política de segurança, assinatura e varredura de imagens, e o que roda fora do esperado."""
    needs = ("access", "apps", "network", "machines")


class Vaults(ExtVaultsMixin, HostedVaultMixin):
    """Cofres de segredos: os de fora e o que o painel instala."""
    needs = ("apps", "network", "machines", "copies", "monitoring", "security")


class Catalog(CatalogMixin, CatalogStackMixin, CatalogInstallMixin, CatalogInstalledMixin, ServicesMixin, ServiceUpdateMixin):
    """O catálogo e os serviços instalados por ele."""
    needs = ("orgs", "apps", "deploys", "network", "machines", "data", "copies", "monitoring", "security")


class Ansible(AnsibleMixin, AnsibleCfgMixin):
    """Ansible: inventário, repositórios, modelos, agenda e execuções."""
    needs = ("testing", "monitoring", "system")


class Cloud(InfraMixin, MigrationMixin, MigrationEstimateMixin):
    """Infraestrutura como código e a migração da AWS."""
    needs = ("apps", "machines", "vaults")


class System(UpdaterMixin, DoctorMixin, ExtrasMixin, PrepareMixin, AboutMixin, FirstStepsMixin, StackRecipesMixin, BackgroundMixin, SearchMixin, InsightsMixin):
    """O próprio painel: rotinas de fundo, atualização, diagnóstico, ferramentas, busca e visão geral."""
    needs = ("access", "orgs", "apps", "deploys", "testing", "network", "machines", "data", "copies", "monitoring", "git", "assistant", "vaults", "catalog", "ansible")


AREAS = {"access": Access, "orgs": Orgs, "apps": Apps, "deploys": Deploys, "testing": Testing, "network": Network, "machines": Machines, "data": Data, "copies": Copies, "monitoring": Monitoring, "git": Git, "assistant": Assistant, "security": Security, "vaults": Vaults, "catalog": Catalog, "ansible": Ansible, "cloud": Cloud, "system": System}
