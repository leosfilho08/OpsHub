"""Regras de negócio do painel: apps, variáveis, deploys, rollback, bancos de dados, métricas e acesso."""
import contextlib
import json
import os
import re
import secrets
import threading
import time
from pathlib import Path

from . import gitops, pipeline, repoconfig, proxy as proxymod, security
from .appstate import app_state
from .notify import EVENTS, Notifier
from .appconfig import AppConfigMixin
from .backups import BackupsMixin
from .monitor import MonitorMixin
from .github import GitHubMixin
from .history import HistoryMixin
from .ansiblecfg import AnsibleCfgMixin
from .inbox import InboxMixin
from .otp import OtpMixin
from .doctor import DoctorMixin
from .ciview import CiViewMixin
from .updater import UpdaterMixin
from .hookwizard import HookWizardMixin
from .usage import UsageMixin
from .pwpolicy import PwPolicyMixin
from .ansible import AnsibleMixin
from .dockerhost import DockerHostMixin
from .diagram import DiagramMixin
from .versions import VersionsMixin
from .diagnose import DiagnoseMixin
from .actions import ActionsMixin
from .jobs import JobsMixin
from .previews import PreviewsMixin
from .templates import TemplatesMixin
from .clients import ClientsMixin
from .brand import BrandMixin
from .accounts import AccountMixin
from .terminal import TerminalMixin
from .storage import StorageMixin
from .catalog import CatalogMixin
from .migration import MigrationMixin
from .migration_estimate import MigrationEstimateMixin
from .baseimages import BaseImagesMixin
from .secops import SecOpsMixin
from .authx import AuthxMixin
from .infra import InfraMixin
from . import jobs as jobsmod, rollout as rolloutmod
from .rollout import TrafficMixin
from .checks import ChecksMixin
from .config import Config
from .db import DB, ident
from .engine import DockerEngine, port_free


class PanelError(Exception):
    def __init__(self, msg, status=400, extra=None):
        super().__init__(msg)
        self.status = status
        self.extra = extra or {}


SLUG = re.compile(r"^[a-z0-9][a-z0-9-]{1,38}[a-z0-9]$")
ENVKEY = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,63}$")
DB_ENGINES = {
    "postgres": dict(image="postgres:16-alpine", port=5432, mount="/var/lib/postgresql/data", scheme="postgres"),
    "mysql": dict(image="mysql:8.4", port=3306, mount="/var/lib/mysql", scheme="mysql"),
    "redis": dict(image="redis:7-alpine", port=6379, mount="/data", scheme="redis"),
}


class Panel(AppConfigMixin, BackupsMixin, MonitorMixin, GitHubMixin, AnsibleMixin, ChecksMixin, DockerHostMixin, DiagramMixin, VersionsMixin, DiagnoseMixin, ActionsMixin, JobsMixin, TrafficMixin, PreviewsMixin, TemplatesMixin, ClientsMixin, InfraMixin, BrandMixin, AccountMixin, TerminalMixin, MigrationMixin, MigrationEstimateMixin, BaseImagesMixin, StorageMixin, CatalogMixin, SecOpsMixin, AuthxMixin, HistoryMixin, AnsibleCfgMixin, InboxMixin, OtpMixin, DoctorMixin, CiViewMixin, UpdaterMixin, HookWizardMixin, UsageMixin, PwPolicyMixin):
    Error = PanelError

    def __init__(self, cfg: Config | None = None, engine=None):
        self.cfg = cfg or Config()
        self.cfg.ensure_dirs()
        self.db = DB(self.cfg.db_path)
        self.engine = engine or DockerEngine(self.cfg.network)
        self.limiter = security.LoginLimiter()
        self._terminal_init()
        self._migration_init()
        self.started_at = time.time()
        self._running, self._restarting, self._mu = set(), set(), threading.Lock()
        self.threads = []
        self.health_timeout = 45
        self.worker_grace = 5
        self.traffic = {}
        self.approval_timeout = 24 * 3600
        self.notifier = Notifier(self.db)
        self._authx_init()
        self._catalog_init()
        self._health = {}
        self.stop_flag = threading.Event()
        self.bootstrap_admin()
        for env, key in (("PANEL_GRAFANA_URL", "grafana_url"), ("PANEL_PROMETHEUS_URL", "prometheus_url"), ("PANEL_ALERTMANAGER_URL", "alertmanager_url"), ("PANEL_PUBLIC_URL", "public_url")):
            if os.environ.get(env) and not self.db.setting(key):
                self.db.set_setting(key, os.environ[env])

    # ------------------------------------------------------------------ acesso
    def bootstrap_admin(self):
        if self.db.one("SELECT id FROM users LIMIT 1"):
            return
        pw = self.cfg.admin_password or secrets.token_urlsafe(12) + "Aa1"
        self.db.x("INSERT INTO users(username,pass_hash,role,created_at) VALUES(?,?,?,?)",
                  (self.cfg.admin_user, security.hash_password(pw), "admin", time.time()))
        self.generated_admin_password = None if self.cfg.admin_password else pw
        self.db.audit("sistema", "usuario.admin_criado", self.cfg.admin_user)

    def login(self, username, password, ip="", code="", ua="", captcha=None):
        username = self._login_name(username)
        key = (username.lower(), ip)
        if self.limiter.blocked(key):
            raise PanelError("muitas tentativas; aguarde 15 minutos", 429)
        self._login_gate(username, ip, captcha, key)
        u = self.db.one("SELECT * FROM users WHERE username=? AND disabled=0", (username,))
        if not u or not security.verify_password(password, u["pass_hash"]):
            self._login_failed(username, ip, key)
            self.db.audit(username, "login.falhou", "", "", ip)
            raise PanelError("usuário ou senha inválidos", 401)
        if u["totp_enabled"]:
            # a senha já foi conferida (e o captcha, se exigido, consumido): o ticket permite mandar só o código na etapa seguinte
            if not code:
                raise PanelError("informe o código de verificação em duas etapas", 401, {"need_2fa": True, "mfa_ticket": self._ticket_new("mfa", u["id"], {}, 300, ip)})
            if not self._check_2fa(u, code):
                self._login_failed(username, ip, key)
                self.db.audit(username, "login.2fa_falhou", "", "", ip)
                raise PanelError("código de verificação inválido", 401, {"need_2fa": True, "mfa_ticket": self._ticket_new("mfa", u["id"], {}, 300, ip)})
        self.limiter.ok(key)
        self._cap_user.ok(username.lower())
        if self._otp_needed(u, False):
            raise PanelError(f"enviamos um código de 6 dígitos para {self.otp_hint(u)}", 401, self.otp_challenge(u, ip, False))
        return self._open_session(u, ip, ua, "2fa" if u["totp_enabled"] else "")

    def auth(self, token):
        if not token:
            return None
        th = security.token_hash(token)
        r = self.db.one("SELECT u.username, u.role, u.id, u.totp_enabled, t.expires_at, t.token_hash, t.last_seen, t.kind FROM tokens t JOIN users u ON u.id=t.user_id WHERE t.token_hash=? AND u.disabled=0", (th,))
        now = time.time()
        if not r or r["expires_at"] < now:
            return None
        if r["kind"] == "session":
            idle = self.cfg.idle_minutes * 60
            if idle and r["last_seen"] and now - r["last_seen"] > idle:
                self.db.x("DELETE FROM tokens WHERE token_hash=?", (th,))
                return None
            if not r["last_seen"] or now - r["last_seen"] > 60:
                self.db.x("UPDATE tokens SET last_seen=? WHERE token_hash=?", (now, th))
        r["must_2fa"] = r["kind"] == "session" and self._must_2fa(r)
        return r

    def logout(self, token):
        self.db.x("DELETE FROM tokens WHERE token_hash=?", (security.token_hash(token),))

    @staticmethod
    def require(user, role):
        if security.ROLES[user["role"]] < security.ROLES[role]:
            raise PanelError("sem permissão para esta ação", 403)

    def create_user(self, actor, username, password, role, email=""):
        self.require(actor, "admin")
        if not re.match(r"^[a-zA-Z0-9_.-]{3,32}$", username):
            raise PanelError("usuário: 3 a 32 caracteres (letras, números, . _ -)")
        if role not in security.ROLES:
            raise PanelError("perfil inválido")
        email = self._valid_email(email) if email else ""
        if not password and email:
            password = secrets.token_urlsafe(48) + "Aa1"      # sem senha definida: a pessoa entra pelo Google ou usa "Esqueci minha senha"
        err = security.check_password_policy(password, self.pw_policy(), username)
        if err:
            raise PanelError(err)
        if self.db.one("SELECT id FROM users WHERE username=?", (username,)):
            raise PanelError("usuário já existe", 409)
        self.db.x("INSERT INTO users(username,pass_hash,role,created_at,email,email_verified) VALUES(?,?,?,?,?,?)", (username, security.hash_password(password), role, time.time(), email, 1 if email else 0))
        self.db.audit(actor["username"], "usuario.criado", username, f"perfil {role}{' com e-mail' if email else ''}")

    def set_user(self, actor, username, role=None, disabled=None, password=None, email=None):
        self.require(actor, "admin")
        u = self.db.one("SELECT * FROM users WHERE username=?", (username,))
        if not u:
            raise PanelError("usuário não encontrado", 404)
        if username == actor["username"] and (disabled or (role and role != "admin")):
            raise PanelError("você não pode rebaixar nem desativar a si mesmo")
        if role:
            if role not in security.ROLES:
                raise PanelError("perfil inválido")
            self.db.x("UPDATE users SET role=? WHERE id=?", (role, u["id"]))
        if disabled is not None:
            self.db.x("UPDATE users SET disabled=? WHERE id=?", (1 if disabled else 0, u["id"]))
            if disabled:
                self.db.x("DELETE FROM tokens WHERE user_id=?", (u["id"],))
        if password:
            err = security.check_password_policy(password, self.pw_policy(), username)
            if err:
                raise PanelError(err)
            self.db.x("UPDATE users SET pass_hash=?, pw_changed_at=? WHERE id=?", (security.hash_password(password), time.time(), u["id"]))
            self.db.x("DELETE FROM tokens WHERE user_id=?", (u["id"],))
        if email is not None:
            em = self._valid_email(email, u["id"]) if str(email).strip() else ""
            self.db.x("UPDATE users SET email=?, email_verified=? WHERE id=?", (em, 1 if em else 0, u["id"]))   # cadastrado pelo administrador = confirmado
        self.db.audit(actor["username"], "usuario.alterado", username, f"role={role} disabled={disabled} senha={'sim' if password else 'não'}{' email' if email is not None else ''}")

    def change_own_password(self, actor, old, new):
        u = self.db.one("SELECT * FROM users WHERE id=?", (actor["id"],))
        if not security.verify_password(old, u["pass_hash"]):
            raise PanelError("senha atual incorreta", 401)
        err = security.check_password_policy(new, self.pw_policy(), actor["username"])
        if err:
            raise PanelError(err)
        self.db.x("UPDATE users SET pass_hash=? WHERE id=?", (security.hash_password(new), u["id"]))
        self.db.x("DELETE FROM tokens WHERE user_id=? AND kind='session' AND token_hash<>?", (u["id"], actor.get("token_hash", "")))
        self.db.audit(actor["username"], "senha.alterada", "", "outras sessões encerradas")

    def create_api_token(self, actor, label):
        self.require(actor, "dev")
        tok, h = security.new_token()
        self.db.x("INSERT INTO tokens(token_hash,user_id,expires_at,kind,label) VALUES(?,?,?, 'api', ?)", (h, actor["id"], time.time() + 90 * 86400, label[:60]))
        self.db.audit(actor["username"], "token_api.criado", label[:60])
        return tok

    # ------------------------------------------------------------------ portas
    def free_port(self, start):
        used = ({r["host_port"] for r in self.db.q("SELECT host_port FROM apps")} | {r["port"] for r in self.db.q("SELECT port FROM databases")}
                | {r["host_port"] for r in self.db.q("SELECT host_port FROM replicas")} | {r["host_port"] for r in self.db.q("SELECT host_port FROM service_ports")})
        for p in range(start, start + 2000):
            if p not in used and port_free(p):
                return p
        raise PanelError("sem portas livres", 500)

    # ------------------------------------------------------------------ apps
    def _validate_app(self, d, partial=False):
        out = {}
        def need(k): return d.get(k) is not None
        if need("repo_url") or not partial:
            err = gitops.validate_repo_url(str(d.get("repo_url", "")), self.cfg.allow_local_repos)
            if err:
                raise PanelError(err)
            out["repo_url"] = d["repo_url"].strip()
        for k in ("context_dir", "dockerfile"):
            if need(k):
                v = str(d[k]).strip() or ("." if k == "context_dir" else "Dockerfile")
                if v.startswith("/") or ".." in Path(v).parts or "\n" in v:
                    raise PanelError(f"{k} inválido (use caminho relativo dentro do repositório)")
                out[k] = v
        if need("branch"):
            if not re.match(r"^[A-Za-z0-9._/-]{1,80}$", str(d["branch"])) or str(d["branch"]).startswith("-"):
                raise PanelError("branch inválido")
            out["branch"] = d["branch"]
        if need("container_port"):
            try:
                p = int(d["container_port"])
            except (TypeError, ValueError):
                raise PanelError("porta do container inválida")
            if not 1 <= p <= 65535:
                raise PanelError("porta do container inválida")
            out["container_port"] = p
        if need("health_path"):
            if not str(d["health_path"]).startswith("/"):
                raise PanelError("o caminho do health check deve começar com /")
            out["health_path"] = d["health_path"]
        for k in ("test_image", "test_command", "git_token"):
            if need(k):
                out[k] = str(d[k]).strip()[:500]
        if out.get("test_image") and not re.match(r"^[A-Za-z0-9._/:@-]+$", out["test_image"]):
            raise PanelError("imagem de teste inválida")
        if need("release_command"):
            rc = str(d["release_command"]).strip()
            if len(rc) > 500 or "\n" in rc or "\r" in rc:
                raise PanelError("comando de release: até 500 caracteres, em uma linha")
            out["release_command"] = rc
        if need("custom_stages"):
            cs = d["custom_stages"]
            if isinstance(cs, str):
                try:
                    cs = json.loads(cs or "[]")
                except ValueError:
                    raise PanelError("etapas personalizadas inválidas") from None
            if not isinstance(cs, list):
                raise PanelError("etapas personalizadas inválidas")
            norm, errs = repoconfig.normalize_stages(cs)
            if errs:
                raise PanelError("; ".join(errs))
            out["custom_stages"] = json.dumps(norm)
        for k in ("trivy", "auto_deploy", "require_approval", "backup_before_deploy", "require_ci", "previews_enabled"):
            if need(k):
                out[k] = 1 if d[k] else 0
        if need("kind"):
            if d["kind"] not in jobsmod.KINDS:
                raise PanelError("tipo inválido (web, worker ou cron)")
            out["kind"] = d["kind"]
        if need("run_command"):
            rc = str(d["run_command"]).strip()
            if len(rc) > 500 or "\n" in rc or "\r" in rc:
                raise PanelError("comando: até 500 caracteres, em uma linha")
            out["run_command"] = rc
        if need("schedule"):
            out["schedule"] = self.validate_schedule(d["schedule"]) if str(d["schedule"]).strip() else ""
        if need("strategy"):
            if d["strategy"] not in ("rolling", "canary", "bluegreen"):
                raise PanelError("estratégia inválida (rolling, canary ou bluegreen)")
            out["strategy"] = d["strategy"]
        if need("rollout"):
            ro = d["rollout"]
            if isinstance(ro, str):
                try:
                    ro = json.loads(ro or "{}")
                except ValueError:
                    raise PanelError("configuração do rollout inválida") from None
            try:
                out["rollout"] = json.dumps(rolloutmod.normalize(ro))
            except ValueError as e:
                raise PanelError(f"rollout: {e}") from None
        if need("client_id"):
            if d["client_id"] in ("", None, 0):
                out["client_id"] = None
            else:
                if not self.db.one("SELECT id FROM clients WHERE id=?", (int(d["client_id"]),)):
                    raise PanelError("cliente não existe")
                out["client_id"] = int(d["client_id"])
        if need("replicas"):
            try:
                n = int(d["replicas"])
            except (TypeError, ValueError):
                raise PanelError("réplicas inválido")
            if not 1 <= n <= 10:
                raise PanelError("réplicas: de 1 a 10")
            out["replicas"] = n
        if need("server_ids"):
            ids = d["server_ids"] if isinstance(d["server_ids"], list) else [x for x in str(d["server_ids"]).split(",") if x.strip()]
            try:
                ids = sorted({int(x) for x in ids})
            except (TypeError, ValueError):
                raise PanelError("servidores inválidos")
            kinds = []
            for i in ids:
                sv = self.db.one("SELECT id, kind FROM servers WHERE id=?", (i,))
                if not sv:
                    raise PanelError(f"servidor {i} não existe")
                kinds.append(sv["kind"])
            if "kubernetes" in kinds and len(ids) > 1:
                raise PanelError("um cluster Kubernetes não pode ser combinado com outros servidores: escolha só o cluster")
            out["server_ids"] = ",".join(str(i) for i in ids)
        if need("domain"):
            dom = str(d["domain"]).strip().lower()
            if dom:
                if not proxymod.valid_domain(dom):
                    raise PanelError("domínio inválido (ex.: app.exemplo.com.br ou meu-app.localhost)")
                other = self.db.one("SELECT name FROM apps WHERE domain=? AND id!=?", (dom, d.get("_app_id", 0)))
                if other:
                    raise PanelError(f"o domínio já está em uso por {other['name']}", 409)
            out["domain"] = dom
        if need("memory"):
            if not re.match(r"^\d+[mg]$", str(d["memory"])):
                raise PanelError("memória: ex. 512m ou 1g")
            out["memory"] = d["memory"]
        if need("cpus"):
            try:
                float(d["cpus"])
            except ValueError:
                raise PanelError("cpus inválido")
            out["cpus"] = str(d["cpus"])
        return out

    def create_app(self, actor, d):
        self.require(actor, "dev")
        name = str(d.get("name", "")).strip().lower()
        if not SLUG.match(name):
            raise PanelError("nome: 3 a 40 caracteres, minúsculas, números e hífen")
        if self.db.one("SELECT id FROM apps WHERE slug=?", (name,)):
            raise PanelError("já existe uma aplicação com esse nome", 409)
        v = self._validate_app(d)
        self._check_kind(v)
        v.setdefault("branch", "main"); v.setdefault("context_dir", "."); v.setdefault("dockerfile", "Dockerfile")
        v.setdefault("container_port", 3000); v.setdefault("health_path", "/health")
        port = self.free_port(self.cfg.port_base)
        cols = {"name": name, "slug": name, "host_port": port, "webhook_secret": secrets.token_hex(20), "created_at": time.time(), **v}
        cols.setdefault("auto_deploy", 1)
        cols["webhook_secret"] = self.db.seal(cols["webhook_secret"])
        if cols.get("git_token"):
            cols["git_token"] = self.db.seal(cols["git_token"])
        aid = self.db.x(f"INSERT INTO apps({','.join(ident(c) for c in cols)}) VALUES({','.join('?' * len(cols))})", tuple(cols.values()))
        self.db.audit(actor["username"], "app.criada", name, gitops.redact_url(v["repo_url"]))
        return aid

    def _check_kind(self, v, cur=None):
        kind = v.get("kind", (cur or {}).get("kind", "web"))
        run = v.get("run_command", (cur or {}).get("run_command", ""))
        sched = v.get("schedule", (cur or {}).get("schedule", ""))
        if kind == "cron":
            if not sched:
                raise PanelError("cron job precisa de um agendamento (ex.: 0 3 * * * = todo dia às 03:00)")
            if not run:
                raise PanelError("cron job precisa do comando a executar")
        if kind == "worker" and v.get("domain"):
            raise PanelError("worker não recebe tráfego HTTP: remova o domínio")
        if kind != "web" and v.get("strategy", "rolling") != "rolling":
            raise PanelError("canário e blue-green só valem para aplicações web")

    def update_app(self, actor, app_id, d):
        self.require(actor, "dev")
        cur = self.get_app(app_id)
        v = self._validate_app({**d, "_app_id": app_id}, partial=True)
        self._check_kind(v, cur)
        if v:
            sv = {k: (self.db.seal(x) if k == "git_token" and x else x) for k, x in v.items()}
            self.db.x(f"UPDATE apps SET {','.join(ident(k) + '=?' for k in sv)} WHERE id=?", (*sv.values(), app_id))
        self.db.audit(actor["username"], "app.alterada", str(app_id), ",".join(k for k in v if k != "git_token"))
        if "domain" in v:
            self.sync_proxy()

    def delete_app(self, actor, app_id):
        self.require(actor, "admin")
        a = self.get_app(app_id)
        if app_id in self._running:
            raise PanelError("há um deploy em andamento", 409)
        act, stale = self.placements(a, persist=False)
        for pl in act + stale:
            self.engine.for_server(pl["server"]).stop(pl["name"])
        for t in ("envs", "app_databases", "samples", "replicas", "app_env_groups", "app_volumes", "cron_runs", "gh_state", "scans", "usage_hourly", "commits"):
            self.db.x(f"DELETE FROM {t} WHERE app_id=?", (app_id,))
        for d in self.db.q("SELECT id FROM deployments WHERE app_id=?", (app_id,)):
            self.db.x("DELETE FROM stages WHERE deployment_id=?", (d["id"],))
            self.db.x("DELETE FROM rollout_steps WHERE deployment_id=?", (d["id"],))
            self.db.x("DELETE FROM deployment_commits WHERE deployment_id=?", (d["id"],))
        self.db.x("DELETE FROM deployments WHERE app_id=?", (app_id,))
        self.db.x("DELETE FROM apps WHERE id=?", (app_id,))
        self.db.audit(actor["username"], "app.removida", a["name"])
        self.sync_proxy()

    def get_app(self, app_id):
        a = self.db.one("SELECT * FROM apps WHERE id=?", (app_id,))
        if not a:
            raise PanelError("aplicação não encontrada", 404)
        return a

    def app_view(self, a, user=None, full=True):
        v = {k: a[k] for k in ("id", "name", "slug", "branch", "context_dir", "dockerfile", "container_port", "host_port", "health_path",
                               "test_image", "test_command", "trivy", "auto_deploy", "memory", "cpus", "current_deployment_id", "last_seen_sha",
                               "replicas", "domain", "require_approval", "backup_before_deploy", "release_command", "require_ci", "kind", "schedule", "run_command", "strategy", "client_id", "preview_of", "pr_number", "pr_title", "previews_enabled")}
        v["rollout"] = rolloutmod.normalize(json.loads(a["rollout"] or "{}"))
        v["custom_stages"] = json.loads(a["custom_stages"] or "[]")
        v["volumes"] = self.volumes(a["id"])
        v["env_group_ids"] = self.app_env_groups(a["id"])
        v["server_ids"] = [int(x) for x in (a["server_ids"] or "").split(",") if x]
        v["repo_url"] = gitops.redact_url(a["repo_url"])
        v["has_git_token"] = bool(a["git_token"])
        v["url"] = f"http://127.0.0.1:{a['host_port']}"
        if a["domain"]:
            v["domain_url"] = f"https://{a['domain']}"
        v["replica_list"] = [{"idx": r["idx"], "server": (self.db.one("SELECT name FROM servers WHERE id=?", (r["server_id"],)) or {"name": "local"})["name"] if r["server_id"] else "local",
                              "port": r["host_port"]} for r in self.db.q("SELECT * FROM replicas WHERE app_id=? ORDER BY idx", (a["id"],))]
        v["awaiting_approval"] = [r["id"] for r in self.db.q("SELECT id FROM deployments WHERE app_id=? AND approval='pending'", (a["id"],))]
        v["running_pipeline"] = a["id"] in self._running
        cur = self.db.one("SELECT id,commit_sha,commit_msg,status,finished_at,image FROM deployments WHERE id=?", (a["current_deployment_id"],)) if a["current_deployment_id"] else None
        v["current"] = cur
        last = self.db.one("SELECT id,status,trigger,started_at,finished_at,commit_sha FROM deployments WHERE app_id=? ORDER BY id DESC LIMIT 1", (a["id"],))
        v["last_deployment"] = last
        s = self.db.one("SELECT cpu,mem_mb,healthy,latency_ms,ts,up,total FROM samples WHERE app_id=? ORDER BY ts DESC LIMIT 1", (a["id"],))
        v["sample"] = s
        v["state"] = app_state(kind=a["kind"], current=bool(cur), running=v["running_pipeline"], awaiting_approval=bool(v["awaiting_approval"]),
                               last_status=(last or {}).get("status"), healthy=bool(s["healthy"]) if s else None)
        if full and user and security.ROLES[user["role"]] >= security.ROLES["dev"]:
            v["webhook_secret"] = a["webhook_secret"]
        info = self.git_info(a)
        v["git_provider"] = info["kind"] if info else None
        return v

    # ------------------------------------------------------------------ variáveis
    def get_env(self, actor, app_id, reveal=False):
        self.get_app(app_id)
        if reveal:
            self.require(actor, "admin")
            self.db.audit(actor["username"], "env.revelada", str(app_id))
        rows = self.db.q("SELECT key,value,secret FROM envs WHERE app_id=? ORDER BY key", (app_id,))
        return [{"key": r["key"], "value": r["value"] if (reveal or not r["secret"]) else "••••••••", "secret": bool(r["secret"])} for r in rows]

    def set_env(self, actor, app_id, items, delete=()):
        self.require(actor, "dev")
        self.get_app(app_id)
        for it in items:
            k = str(it.get("key", ""))
            if not ENVKEY.match(k):
                raise PanelError(f"nome de variável inválido: {k}")
            if "\n" in str(it.get("value", "")) or "\r" in str(it.get("value", "")):
                raise PanelError(f"o valor de {k} não pode ter quebra de linha")
            if str(it.get("value", "")) == "••••••••":
                continue  # não alterado na interface
            self.db.x("INSERT INTO envs(app_id,key,value,secret,updated_at) VALUES(?,?,?,?,?) ON CONFLICT(app_id,key) DO UPDATE SET value=excluded.value, secret=excluded.secret, updated_at=excluded.updated_at",
                      (app_id, k, self.db.seal(str(it.get("value", ""))), 1 if it.get("secret", True) else 0, time.time()))
        for k in delete:
            self.db.x("DELETE FROM envs WHERE app_id=? AND key=?", (app_id, k))
        self.db.audit(actor["username"], "env.alterada", str(app_id), ",".join([i["key"] for i in items] + [f"-{k}" for k in delete]))

    def version_env(self, dep):
        return {"APP_VERSION": (dep.get("commit_sha") or "")[:7] or "dev"}

    # ------------------------------------------------------------------ deploy / rollback
    def release(self, app_id):
        with self._mu:
            self._running.discard(app_id)

    def _claim(self, app_id):
        with self._mu:
            if app_id in self._running:
                raise PanelError("já existe um pipeline em andamento para esta aplicação", 409)
            self._running.add(app_id)

    def _stages_for(self, a):
        return pipeline.stage_names(a["require_approval"], [e["name"] for e in json.loads(a["custom_stages"] or "[]")], backup=a["backup_before_deploy"], release=bool(a["release_command"]), ci=bool(a.get("require_ci")), strategy=("rolling" if (self.placements(a, persist=False)[0][0].get("k8s")) else a["strategy"]) if a.get("kind", "web") == "web" else "rolling")

    def _new_deployment(self, a, trigger, user, stages, **extra):
        did = self.db.x("INSERT INTO deployments(app_id,branch,trigger,status,started_at,created_by,commit_sha,commit_msg,commit_author,image,rollback_of) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                        (a["id"], a["branch"], trigger, "queued", time.time(), user, extra.get("sha", ""), extra.get("msg", ""), extra.get("author", ""), extra.get("image", ""), extra.get("rollback_of")))
        for i, s in enumerate(stages):
            self.db.x("INSERT INTO stages(deployment_id,ord,name) VALUES(?,?,?)", (did, i, s))
        return did

    def _spawn(self, did, image_override=None):
        def go():
            try:
                pipeline.Run(self, did).execute(image_override)
            except Exception as e:  # noqa: BLE001
                self.db.x("UPDATE deployments SET status='failed', finished_at=?, note=? WHERE id=?", (time.time(), f"erro interno: {e}", did))
                self.release(self.db.one("SELECT app_id FROM deployments WHERE id=?", (did,))["app_id"])
        t = threading.Thread(target=go, daemon=True, name=f"pipeline-{did}")
        t.start()
        self.threads.append(t)

    def start_deploy(self, actor_name, app_id, trigger="manual", sha=None):
        a = self.get_app(app_id)
        stages = self._stages_for(a)
        if trigger == "check":
            stages = [x for x in stages if x in pipeline.CHECK_STAGES or x not in pipeline.STAGE_LABELS][:20]
        self._claim(app_id)
        try:
            did = self._new_deployment(a, trigger, actor_name, stages)
            if sha:
                self.db.x("UPDATE deployments SET target_sha=? WHERE id=?", (sha, did))
        except Exception:
            self.release(app_id)
            raise
        self.db.audit(actor_name, "deploy.iniciado" if trigger != "check" else "pipeline.validacao", a["name"], f"#{did} ({trigger})" + (f" commit {sha[:7]}" if sha else ""))
        self._spawn(did)
        return did

    def resolve_commit(self, app_id, sha):
        a = self.get_app(app_id)
        sha = str(sha or "").strip().lower()
        if not re.match(r"^[0-9a-f]{7,40}$", sha):
            raise PanelError("commit inválido")
        dest = self.cfg.repos_dir / a["slug"]
        gitops.refresh(a["repo_url"], a["git_token"], dest)
        known = [c["sha"] for c in gitops.commits(dest, days=3650, limit=2000, ref=f"origin/{a['branch']}") if c["sha"].startswith(sha)]
        if len(known) != 1:
            raise PanelError("commit não encontrado no histórico da branch (faça um pipeline antes para sincronizar)", 404)
        return known[0]

    def start_commit(self, actor, app_id, sha, validate_only=False):
        """Roda a pipeline completa (testes, build, segurança, portões) para um commit específico, sem precisar de nada no servidor."""
        self.require(actor, "dev")
        full = self.resolve_commit(app_id, sha)
        return self.start_deploy(actor["username"], app_id, "check" if validate_only else "manual", sha=full)

    def start_rollback(self, actor, app_id, target_id=None, backup_first=False):
        self.require(actor, "dev")
        a = self.get_app(app_id)
        if target_id:
            t = self.db.one("SELECT * FROM deployments WHERE id=? AND app_id=? AND status='success' AND image!=''", (target_id, app_id))
        else:
            t = self.db.one("SELECT * FROM deployments WHERE app_id=? AND status='success' AND image!='' AND id<? ORDER BY id DESC LIMIT 1",
                            (app_id, a["current_deployment_id"] or 10**12))
        if not t:
            raise PanelError("não há versão anterior com sucesso para voltar", 404)
        if t["id"] == a["current_deployment_id"]:
            raise PanelError("esta já é a versão em produção")
        if not self.engine.image_exists(t["image"]):
            raise PanelError("a imagem dessa versão foi removida; faça um novo deploy daquele commit", 410)
        plan = self.rollback_plan(app_id, t["id"])
        if not plan["safe"]:
            raise PanelError("rollback bloqueado: " + "; ".join(c["title"] for c in plan["checks"] if c["level"] == "fail"), 409)
        if backup_first:
            for d in self.db.q("SELECT d.id FROM app_databases ad JOIN databases d ON d.id=ad.database_id WHERE ad.app_id=?", (app_id,)):
                self.backup_database(actor, d["id"])
        self._claim(app_id)
        try:
            did = self._new_deployment(a, "rollback", actor["username"], self._stages_for(a), sha=t["commit_sha"], msg=t["commit_msg"],
                                       author=t["commit_author"], image=t["image"], rollback_of=t["id"])
        except Exception:
            self.release(app_id)
            raise
        self.db.audit(actor["username"], "rollback.iniciado", a["name"], f"para #{t['id']} ({(t['commit_sha'] or '')[:7]})")
        self._spawn(did, image_override=t["image"])
        return did

    @contextlib.contextmanager
    def _restart_slot(self, app_id):
        """Um reinício ao mesmo tempo que um pipeline (ou outro reinício) disputaria os mesmos containers e portas.
        Pipeline pausado à espera de aprovação não impede: ele não está mexendo em nada."""
        busy = app_id in self.busy_apps()
        with self._mu:
            if busy or app_id in self._restarting:
                raise PanelError("já existe um pipeline ou reinício em andamento para esta aplicação", 409)
            self._restarting.add(app_id)
        try:
            yield
        finally:
            with self._mu:
                self._restarting.discard(app_id)

    def restart_app(self, actor, app_id):
        """Aplica novas variáveis/bancos reiniciando todas as réplicas com a mesma imagem."""
        self.require(actor, "dev")
        a = self.get_app(app_id)
        cur = self.db.one("SELECT * FROM deployments WHERE id=?", (a["current_deployment_id"],)) if a["current_deployment_id"] else None
        if not cur:
            raise PanelError("a aplicação ainda não foi publicada", 409)
        env = {**self.effective_env(app_id), **self.version_env(cur)}
        env.setdefault("PORT", str(a["container_port"]))
        act, _ = self.placements(a, persist=False)
        fails = []
        pol = self.effective_policy(a)
        with self._restart_slot(app_id):
            for pl in act:
                kw = {"k8s": {"replicas": pl["replicas"], "health_path": a["health_path"], "domain": a["domain"]}} if pl.get("k8s") else {}
                eng = self.engine.for_server(pl["server"])
                if not pl.get("k8s"):
                    self.gate_artifact(a, cur["image"], eng, pol, lambda m: None, "reinício")
                ok, out = eng.start(pl["name"], cur["image"], env, pl["port"], a["container_port"] if a["kind"] == "web" else 0, memory=a["memory"], cpus=a["cpus"], bind=pl["bind"], volumes=self.volume_mounts(app_id),
                                    runtime=self.runtime_for(a, eng, local=not pl["server"]), **kw)
                if not ok:
                    fails.append(f"{pl['name']}: {out[:120]}")
        self.db.audit(actor["username"], "app.reiniciada", a["name"], "ok" if not fails else "; ".join(fails))
        if fails:
            raise PanelError("falha ao reiniciar: " + "; ".join(fails), 502)

    def start_scale(self, actor, app_id, replicas=None, server_ids=None):
        """Muda réplicas/servidores e reaplica a versão atual (sem rebuild), registrado como um deploy."""
        self.require(actor, "dev")
        a = self.get_app(app_id)
        change = {}
        if replicas is not None:
            change["replicas"] = replicas
        if server_ids is not None:
            change["server_ids"] = server_ids
        if change:
            v = self._validate_app(change, partial=True)
            self.db.x(f"UPDATE apps SET {','.join(ident(k) + '=?' for k in v)} WHERE id=?", (*v.values(), app_id))
            a = self.get_app(app_id)
        cur = self.db.one("SELECT * FROM deployments WHERE id=?", (a["current_deployment_id"],)) if a["current_deployment_id"] else None
        self.db.audit(actor["username"], "app.escala", a["name"], f"réplicas={a['replicas']} servidores={a['server_ids'] or 'local'}")
        if not cur:
            return None  # ainda sem versão publicada: vale a partir do primeiro deploy
        if not self.engine.image_exists(cur["image"]):
            raise PanelError("a imagem atual foi removida; faça um novo deploy", 410)
        self._claim(app_id)
        try:
            did = self._new_deployment(a, "scale", actor["username"], self._stages_for(a), sha=cur["commit_sha"], msg=cur["commit_msg"],
                                       author=cur["commit_author"], image=cur["image"], rollback_of=cur["id"])
        except Exception:
            self.release(app_id)
            raise
        self._spawn(did, image_override=cur["image"])
        return did

    def approve_deployment(self, actor, dep_id, approve=True):
        self.require(actor, "admin")
        d = self.db.one("SELECT * FROM deployments WHERE id=?", (dep_id,))
        if not d:
            raise PanelError("deploy não encontrado", 404)
        if d["approval"] != "pending":
            raise PanelError("este deploy não está aguardando aprovação", 409)
        self.db.x("UPDATE deployments SET approval=?, approved_by=? WHERE id=?", ("approved" if approve else "rejected", actor["username"], dep_id))
        self.db.audit(actor["username"], "deploy.aprovado" if approve else "deploy.rejeitado", f"#{dep_id}")

    # ------------------------------------------------------------------ réplicas e servidores
    def placements(self, a, persist=True):
        """Onde cada réplica roda: distribui em rodízio entre os servidores escolhidos (vazio = este computador).
        Em um cluster Kubernetes há UM só item (o Deployment), e o número de réplicas vai dentro dele."""
        ids = [int(x) for x in (a["server_ids"] or "").split(",") if x]
        servers = [self.db.one("SELECT * FROM servers WHERE id=?", (i,)) for i in ids]
        servers = [x for x in servers if x] or [None]
        rows = {r["idx"]: r for r in self.db.q("SELECT * FROM replicas WHERE app_id=?", (a["id"],))}
        if servers[0] and servers[0].get("kind") == "kubernetes":
            kube = servers[0]
            r0 = rows.get(0)
            port = r0["host_port"] if r0 else a["host_port"]
            if persist and (not r0 or r0["server_id"] != kube["id"]):
                self.db.x("INSERT OR REPLACE INTO replicas(app_id,idx,server_id,host_port) VALUES(?,?,?,?)", (a["id"], 0, kube["id"], port))
            pl = self._placement(a, 0, kube, port)
            pl.update(k8s=True, replicas=a["replicas"], where=f"cluster {kube['name']}", host=kube["name"])
            stale = []
            for idx, r in rows.items():
                if idx >= 1 or (idx == 0 and r["server_id"] != kube["id"]):
                    srv = self.db.one("SELECT * FROM servers WHERE id=?", (r["server_id"],)) if r["server_id"] else None
                    sp = self._placement(a, idx, srv, r["host_port"])
                    if idx == 0:
                        sp["keep_row"] = True
                    stale.append(sp)
            return [pl], stale
        act = []
        stale = []
        for idx in range(a["replicas"]):
            srv = servers[idx % len(servers)]
            r = rows.get(idx)
            port = r["host_port"] if r else (a["host_port"] if idx == 0 else self.free_port(self.cfg.port_base))
            if r and r["server_id"] and r["server_id"] != (srv["id"] if srv else None):
                old = self.db.one("SELECT * FROM servers WHERE id=?", (r["server_id"],))
                if old and old.get("kind") == "kubernetes":      # a aplicação saiu do cluster: remove o Deployment antigo
                    sp = self._placement(a, idx, old, r["host_port"])
                    sp.update(keep_row=True, k8s=True)
                    stale.append(sp)
            if persist and (not r or r["server_id"] != (srv["id"] if srv else None) or r["host_port"] != port):
                self.db.x("INSERT OR REPLACE INTO replicas(app_id,idx,server_id,host_port) VALUES(?,?,?,?)", (a["id"], idx, srv["id"] if srv else None, port))
            act.append(self._placement(a, idx, srv, port))
        for idx, r in rows.items():
            if idx >= a["replicas"]:
                srv = self.db.one("SELECT * FROM servers WHERE id=?", (r["server_id"],)) if r["server_id"] else None
                stale.append(self._placement(a, idx, srv, r["host_port"]))
        return act, stale

    @staticmethod
    def _placement(a, idx, srv, port):
        return {"idx": idx, "server": srv, "port": port, "name": f"tb-{a['slug']}" if idx == 0 else f"tb-{a['slug']}-r{idx}",
                "bind": "0.0.0.0" if srv else "127.0.0.1", "host": srv["host"] if srv else "127.0.0.1", "where": srv["name"] if srv else "este computador"}

    def remove_replicas(self, app_id, stale):
        for pl in stale:
            self.engine.for_server(pl["server"]).stop(pl["name"])
            if not pl.get("keep_row"):
                self.db.x("DELETE FROM replicas WHERE app_id=? AND idx=?", (app_id, pl["idx"]))

    HOST = re.compile(r"^[A-Za-z0-9]([A-Za-z0-9.-]{0,251}[A-Za-z0-9])?$")

    def add_server(self, actor, name, host, ssh_user, ssh_port=22):
        self.require(actor, "admin")
        name = name.strip().lower()
        if not SLUG.match(name):
            raise PanelError("nome: 3 a 40 caracteres, minúsculas, números e hífen")
        host, ssh_user = host.strip(), ssh_user.strip()
        if not self.HOST.match(host) or host.startswith("-"):
            raise PanelError("endereço do servidor inválido (nome DNS ou IP)")
        if not re.match(r"^[a-z_][a-z0-9_-]{0,31}$", ssh_user):
            raise PanelError("usuário SSH inválido")
        try:
            ssh_port = int(ssh_port)
        except (TypeError, ValueError):
            raise PanelError("porta SSH inválida")
        if not 1 <= ssh_port <= 65535:
            raise PanelError("porta SSH inválida")
        if self.db.one("SELECT id FROM servers WHERE name=?", (name,)):
            raise PanelError("já existe um servidor com esse nome", 409)
        sid = self.db.x("INSERT INTO servers(name,host,ssh_user,ssh_port,created_at) VALUES(?,?,?,?,?)", (name, host, ssh_user, ssh_port, time.time()))
        self.db.audit(actor["username"], "servidor.adicionado", name, f"{ssh_user}@{host}:{ssh_port}")
        self.check_server(actor, sid)
        return sid

    KUBE_CTX = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._@:/-]{0,127}$")
    KUBE_REG = re.compile(r"^[a-z0-9][a-z0-9.:/_-]{0,200}$")
    KUBE_NAME = re.compile(r"^[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?$")

    def add_cluster(self, actor, d):
        """Registra um cluster Kubernetes (contexto do kubeconfig da máquina do painel) como destino de deploy."""
        self.require(actor, "admin")
        name = str(d.get("name", "")).strip().lower()
        if not SLUG.match(name):
            raise PanelError("nome: 3 a 40 caracteres, minúsculas, números e hífen")
        ctx = str(d.get("context", "")).strip()
        if not self.KUBE_CTX.match(ctx):
            raise PanelError("contexto do kubeconfig inválido (veja: kubectl config get-contexts)")
        ns = str(d.get("namespace") or "terabits").strip()
        if not self.KUBE_NAME.match(ns):
            raise PanelError("namespace inválido")
        reg = str(d.get("registry", "")).strip().rstrip("/")
        if reg and (not self.KUBE_REG.match(reg) or "://" in reg):
            raise PanelError("registry inválido (ex.: ghcr.io/empresa ou localhost:5001)")
        mode = str(d.get("load_mode") or ("registry" if reg else "none"))
        if mode not in ("registry", "kind", "minikube", "none"):
            raise PanelError("modo de envio de imagem inválido")
        if mode == "registry" and not reg:
            raise PanelError("informe o registry para enviar as imagens")
        ing = str(d.get("ingress_class", "")).strip()
        if ing and not self.KUBE_NAME.match(ing):
            raise PanelError("classe de Ingress inválida")
        iss = str(d.get("issuer", "")).strip()
        if iss and not self.KUBE_NAME.match(iss):
            raise PanelError("ClusterIssuer inválido")
        if self.db.one("SELECT id FROM servers WHERE name=?", (name,)):
            raise PanelError("já existe um servidor com esse nome", 409)
        sid = self.db.x("INSERT INTO servers(name,host,ssh_user,ssh_port,created_at,kind,kube_context,kube_namespace,kube_registry,kube_load_mode,kube_ingress_class,kube_issuer) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                        (name, ctx, "-", 0, time.time(), "kubernetes", ctx, ns, reg, mode, ing, iss))
        self.db.audit(actor["username"], "cluster.adicionado", name, f"contexto={ctx} namespace={ns}")
        self.check_server(actor, sid)
        return sid

    def check_server(self, actor, server_id):
        self.require(actor, "dev")
        srv = self.db.one("SELECT * FROM servers WHERE id=?", (server_id,))
        if not srv:
            raise PanelError("servidor não encontrado", 404)
        eng = self.engine.for_server(srv)
        ok, detail = eng.available()
        if ok:
            eng.ensure_network()
        self.db.x("UPDATE servers SET status=?, detail=?, checked_at=? WHERE id=?", ("online" if ok else "offline", str(detail)[:300], time.time(), server_id))
        return {"status": "online" if ok else "offline", "detail": detail}

    def servers(self):
        rows = self.db.q("SELECT * FROM servers ORDER BY name")
        for r in rows:
            r["apps"] = [x["name"] for x in self.db.q("SELECT DISTINCT a.name FROM replicas rp JOIN apps a ON a.id=rp.app_id WHERE rp.server_id=?", (r["id"],))]
        return rows

    def delete_server(self, actor, server_id):
        self.require(actor, "admin")
        srv = self.db.one("SELECT * FROM servers WHERE id=?", (server_id,))
        if not srv:
            raise PanelError("servidor não encontrado", 404)
        users = [a["name"] for a in self.db.q("SELECT name,server_ids FROM apps") if str(server_id) in (a["server_ids"] or "").split(",")]
        if users:
            raise PanelError("servidor em uso por: " + ", ".join(users), 409)
        self.db.x("DELETE FROM servers WHERE id=?", (server_id,))
        self.db.audit(actor["username"], "servidor.removido", srv["name"])

    # ------------------------------------------------------------------ domínios e HTTPS (proxy Caddy)
    def proxy_status(self):
        g = self.db.setting
        return {"enabled": g("proxy_enabled") == "1", "http_port": int(g("proxy_http_port") or 80), "https_port": int(g("proxy_https_port") or 443), "email": g("proxy_email"),
                "running": self.engine.status("tb-proxy") == "running" if g("proxy_enabled") == "1" else False,
                "domains": [{"app": a["name"], "domain": a["domain"], "internal": proxymod.is_internal(a["domain"])} for a in self.db.q("SELECT name,domain FROM apps WHERE domain!='' ORDER BY name")]}

    def proxy_configure(self, actor, enabled, http_port=80, https_port=443, email=""):
        self.require(actor, "admin")
        try:
            http_port, https_port = int(http_port), int(https_port)
        except (TypeError, ValueError):
            raise PanelError("portas inválidas")
        if not (1 <= http_port <= 65535 and 1 <= https_port <= 65535) or http_port == https_port:
            raise PanelError("portas inválidas")
        email = (email or "").strip()
        if email and not re.match(r"^[^@\s]+@[^@\s]+\.[^@\s]+$", email):
            raise PanelError("e-mail inválido")
        for k, v in (("proxy_enabled", "1" if enabled else "0"), ("proxy_http_port", str(http_port)), ("proxy_https_port", str(https_port)), ("proxy_email", email)):
            self.db.set_setting(k, v)
        self.db.audit(actor["username"], "proxy.configurado", "", f"ativo={enabled} http={http_port} https={https_port}")
        if not enabled:
            self.engine.remove_proxy()
            return {"ok": True}
        ok, msg = self.sync_proxy(force=True)
        if not ok:
            raise PanelError(f"proxy não iniciou: {msg}", 500)
        return {"ok": True}

    def proxy_entries(self):
        out = []
        for a in self.db.q("SELECT * FROM apps WHERE domain!='' AND current_deployment_id IS NOT NULL AND kind='web' ORDER BY name"):
            ups = []
            act, _ = self.placements(a, persist=False)
            if act and act[0].get("k8s"):
                continue                      # em cluster, o domínio é servido pelo Ingress
            for pl in act:
                ups.append(f"{pl['host']}:{pl['port']}" if pl["server"] else f"{pl['name']}:{a['container_port']}")
            ups, weights = self.traffic_entry(a["id"], ups)
            out.append({"domain": a["domain"], "upstreams": ups, "health_path": a["health_path"], **({"weights": weights} if weights else {})})
        return out

    def sync_proxy(self, force=False):
        if self.db.setting("proxy_enabled") != "1":
            return True, "proxy desativado"
        pdir = self.cfg.data_dir / "proxy"
        pdir.mkdir(parents=True, exist_ok=True)
        f = pdir / "Caddyfile"
        f.write_text(proxymod.render(self.proxy_entries(), self.db.setting("proxy_email")))
        try:
            if force or self.engine.status("tb-proxy") != "running":
                self.engine.ensure_network()
                ok, msg = self.engine.ensure_proxy(str(f.resolve()), int(self.db.setting("proxy_http_port") or 80), int(self.db.setting("proxy_https_port") or 443))
                if ok and force:
                    self.engine.reload_proxy()
                return ok, msg
            return self.engine.reload_proxy()
        except Exception as e:  # noqa: BLE001
            return False, str(e)

    # ------------------------------------------------------------------ notificações
    def notify_settings(self, actor):
        self.require(actor, "admin")
        c = self.notifier.config()
        hook = c["webhook"]
        wa = self.notifier.whatsapp()
        urls = hook.split()
        return {"webhook": ("\n".join((u[:28] + "••••") for u in urls)), "has_webhook": bool(hook), "channels": [self.notifier.kind_of(u) for u in urls],
                "whatsapp": {"phone_id": wa["phone_id"], "has_token": bool(wa["token"]), "to": ",".join(wa["to"]), "ready": wa["ready"]}, "public_url": self.db.setting("public_url"), "smtp_host": c["smtp_host"], "smtp_port": c["smtp_port"],
                "smtp_user": c["smtp_user"], "has_smtp_password": bool(c["smtp_password"]), "smtp_from": c["smtp_from"], "smtp_to": ",".join(c["smtp_to"]),
                "events": c["events"], "all_events": list(EVENTS)}

    def notify_configure(self, actor, d):
        self.require(actor, "admin")
        hook = d.get("webhook")
        if hook is not None and "••••" not in hook:
            urls = hook.split()
            for u in urls:
                if not re.match(r"^https?://[^\s]+$", u):
                    raise PanelError("cada webhook deve começar com http:// ou https:// (um por linha)")
            self.db.set_setting("notify_webhook", " ".join(urls))
        w = d.get("whatsapp")
        if isinstance(w, dict):
            if w.get("phone_id") is not None:
                if w["phone_id"] and not str(w["phone_id"]).isdigit():
                    raise PanelError("ID do número do WhatsApp deve ter só dígitos")
                self.db.set_setting("wa_phone_id", str(w["phone_id"]))
            if w.get("to") is not None:
                nums = [x.strip() for x in str(w["to"]).replace(";", ",").split(",") if x.strip()]
                if any(not n.isdigit() or not 8 <= len(n) <= 15 for n in nums):
                    raise PanelError("números do WhatsApp: só dígitos com DDI e DDD, ex.: 5581999990000")
                self.db.set_setting("wa_to", ",".join(nums))
            if w.get("token") and w["token"] != "••••":
                self.db.set_setting("wa_token", str(w["token"]).strip())
        pu = d.get("public_url")
        if pu is not None:
            pu = str(pu).strip().rstrip("/")
            if pu and not re.match(r"^https?://[^\s/]+(:\d+)?$", pu):
                raise PanelError("URL pública do painel: ex. https://painel.exemplo.com.br")
            self.db.set_setting("public_url", pu)
        for k in ("smtp_host", "smtp_user", "smtp_from", "smtp_to"):
            if d.get(k) is not None:
                if k == "smtp_to":
                    for m in [x.strip() for x in str(d[k]).split(",") if x.strip()]:
                        if not re.match(r"^[^@\s]+@[^@\s]+\.[^@\s]+$", m):
                            raise PanelError(f"e-mail inválido: {m}")
                self.db.set_setting(k, str(d[k]).strip())
        if d.get("smtp_port") not in (None, ""):
            try:
                self.db.set_setting("smtp_port", str(int(d["smtp_port"])))
            except (TypeError, ValueError):
                raise PanelError("porta SMTP inválida")
        if d.get("smtp_password"):
            self.db.set_setting("smtp_password", str(d["smtp_password"]))
        if d.get("events") is not None:
            ev = [e for e in d["events"] if e in EVENTS]
            self.db.set_setting("notify_events", ",".join(ev) if ev else "-")
        self.db.audit(actor["username"], "notificacoes.configuradas")

    def notify_test(self, actor):
        self.require(actor, "admin")
        self.notifier.send("test", "Teste do OpsHub", f"Mensagem de teste enviada por {actor['username']}.")

    def prune_images(self, app_id, keep=10):
        a = self.get_app(app_id)
        rows = self.db.q("SELECT image FROM deployments WHERE app_id=? AND image!='' ORDER BY id DESC", (app_id,))
        seen = []
        for r in rows:
            if r["image"] not in seen:
                seen.append(r["image"])
        for img in seen[keep:]:
            self.engine.remove_image(img)

    def deployment_view(self, dep_id):
        d = self.db.one("SELECT * FROM deployments WHERE id=?", (dep_id,))
        if not d:
            raise PanelError("deploy não encontrado", 404)
        d["stages"] = self.db.q("SELECT id,ord,name,status,started_at,finished_at,log FROM stages WHERE deployment_id=? ORDER BY ord", (dep_id,))
        d["rollout"] = self.rollout_view(dep_id)
        d["diagnosis"] = json.loads(d["diagnosis"]) if d.get("diagnosis") else (self.diagnosis_for(dep_id) if d["status"] in ("failed", "check_failed") else None)
        for s in d["stages"]:
            s["label"] = pipeline.STAGE_LABELS.get(s["name"], s["name"])
        return d

    def deployments(self, app_id, limit=30):
        a = self.get_app(app_id)
        rows = self.db.q("""SELECT d.id,d.commit_sha,d.commit_msg,d.commit_author,d.trigger,d.status,d.image,d.started_at,d.finished_at,d.created_by,d.rollback_of,d.note,d.approval,d.approved_by
                            FROM deployments d WHERE app_id=? ORDER BY id DESC LIMIT ?""", (app_id, limit))
        for r in rows:
            r["current"] = r["id"] == a["current_deployment_id"]
            r["stages"] = self.db.q("SELECT name,status FROM stages WHERE deployment_id=? ORDER BY ord", (r["id"],))
            r["rollbackable"] = bool(r["status"] == "success" and r["image"] and not r["current"])
        counts = self.history_counts([r["id"] for r in rows])
        for r in rows:
            r["commit_count"] = counts.get(r["id"], 0)
        return rows

    # ------------------------------------------------------------------ bancos de dados
    def db_url(self, d):
        spec = DB_ENGINES[d["engine"]]
        host = d["container"]
        if d["engine"] == "redis":
            return f"redis://:{d['db_password']}@{host}:{spec['port']}/0"
        return f"{spec['scheme']}://{d['db_user']}:{d['db_password']}@{host}:{spec['port']}/{d['db_name']}"

    IMAGE_REF = re.compile(r"^[a-z0-9][a-z0-9._/-]{0,120}(:[A-Za-z0-9._-]{1,80})?(@sha256:[a-f0-9]{64})?$")

    def create_database(self, actor, name, engine_name, storage_id=None, image=None, mount=None):
        """Cria o banco. Com `storage_id`, os dados ficam em <local>/terabits/db-<nome>/data (bind mount); sem ele, num volume nomeado do Docker."""
        self.require(actor, "dev")
        if engine_name not in DB_ENGINES:
            raise PanelError("motor inválido (postgres, mysql ou redis)")
        name = name.strip().lower()
        if not SLUG.match(name):
            raise PanelError("nome: 3 a 40 caracteres, minúsculas, números e hífen")
        if self.db.one("SELECT id FROM databases WHERE name=?", (name,)):
            raise PanelError("já existe um banco com esse nome", 409)
        spec = DB_ENGINES[engine_name]
        image = image or spec["image"]
        mount = mount or spec["mount"]
        if not self.IMAGE_REF.match(image) or not re.match(r"^/[A-Za-z0-9._/-]{1,120}$", mount):
            raise PanelError("imagem ou pasta de dados inválida")
        self.image_policy_gate(image)
        loc = self.storage_check_for_install(int(storage_id)) if storage_id else None
        pw = secrets.token_urlsafe(18)
        user, dbn = "app", name.replace("-", "_")
        container, volume, data_base = f"tb-db-{name}", f"tb-db-{name}", ""
        if loc:
            ok, out = self.engine.ensure_dirs(loc["path"], [f"terabits/db-{name}/data"], image)
            if not ok:
                raise PanelError(f"não consegui criar a pasta de dados em {loc['path']}: {out}", 500)
            data_base, volume = f"{loc['path']}/terabits/db-{name}", f"{loc['path']}/terabits/db-{name}/data"
        port = self.free_port(15000)
        env, cmd = {}, None
        if engine_name == "postgres":
            env = {"POSTGRES_USER": user, "POSTGRES_PASSWORD": pw, "POSTGRES_DB": dbn}
        elif engine_name == "mysql":
            env = {"MYSQL_ROOT_PASSWORD": pw, "MYSQL_DATABASE": dbn, "MYSQL_USER": user, "MYSQL_PASSWORD": pw}
        else:
            env = {"REDISCLI_AUTH": pw}
            cmd = ["redis-server", "--requirepass", pw, "--save", "300", "1", "--save", "60", "1000", "--appendonly", "no"]
        did = self.db.x("INSERT INTO databases(name,engine,container,volume,db_name,db_user,db_password,port,status,created_at,storage_id,data_base,image,mount) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                        (name, engine_name, container, volume, dbn, user, self.db.seal(pw), port, "starting", time.time(), loc["id"] if loc else None, data_base, image, mount))
        ok, out = self.engine.start_db(container, image, env, volume, mount, port, spec["port"], cmd)
        self.db.x("UPDATE databases SET status=? WHERE id=?", ("running" if ok else "error", did))
        self.db.audit(actor["username"], "banco.criado", name, f"{engine_name} {image}" + (f" em {loc['name']} ({loc['path']})" if loc else ""))
        if not ok:
            raise PanelError(f"banco criado, mas falhou ao iniciar: {out}", 500)
        return did

    def _storage_label(self, sid):
        r = self.db.one("SELECT name, path FROM storage_locations WHERE id=?", (sid,)) if sid else None
        return {"id": sid, "name": r["name"], "path": r["path"]} if r else None

    def databases(self, actor):
        rows = self.db.q("SELECT * FROM databases ORDER BY name")
        out = []
        for d in rows:
            links = self.db.q("SELECT a.id,a.name,ad.env_name FROM app_databases ad JOIN apps a ON a.id=ad.app_id WHERE ad.database_id=?", (d["id"],))
            out.append({"id": d["id"], "name": d["name"], "engine": d["engine"], "status": self.engine.status(d["container"]) if d["status"] != "error" else "error",
                        "host": d["container"], "port": d["port"], "local_port": d["port"], "links": links, "created_at": d["created_at"], "image": d["image"] or DB_ENGINES[d["engine"]]["image"],
                        "storage": self._storage_label(d["storage_id"]), "data_path": d["volume"] if str(d["volume"]).startswith("/") else "",
                        "url_masked": re.sub(r"(://[^:]*:)[^@]+@", r"\1••••@", self.db_url(d))})
        return out

    def _db(self, db_id):
        d = self.db.one("SELECT * FROM databases WHERE id=?", (db_id,))
        if not d:
            raise PanelError("banco não encontrado", 404)
        return d

    def database_action(self, actor, db_id, action):
        self.require(actor, "dev")
        d = self._db(db_id)
        if action not in ("start", "stop", "restart"):
            raise PanelError("ação inválida")
        if action in ("start", "restart") and self.engine.status(d["container"]) == "absent":
            # o container não existe (falhou ao criar ou foi removido): recria com o mesmo volume e a mesma senha
            spec, pw, user, dbn = DB_ENGINES[d["engine"]], d["db_password"], d["db_user"], d["db_name"]
            env, cmd = {}, None
            if d["engine"] == "postgres":
                env = {"POSTGRES_USER": user, "POSTGRES_PASSWORD": pw, "POSTGRES_DB": dbn}
            elif d["engine"] == "mysql":
                env = {"MYSQL_ROOT_PASSWORD": pw, "MYSQL_DATABASE": dbn, "MYSQL_USER": user, "MYSQL_PASSWORD": pw}
            else:
                env = {"REDISCLI_AUTH": pw}
                cmd = ["redis-server", "--requirepass", pw, "--save", "300", "1", "--save", "60", "1000", "--appendonly", "no"]
            ok, out = self.engine.start_db(d["container"], d["image"] or spec["image"], env, d["volume"], d["mount"] or spec["mount"], d["port"], spec["port"], cmd)
        else:
            ok, out = self.engine.container_action(d["container"], action)
        self.db.audit(actor["username"], f"banco.{action}", d["name"], "" if ok else out)
        if not ok:
            raise PanelError(f"falhou: {out}", 500)
        self.db.x("UPDATE databases SET status=? WHERE id=?", ("stopped" if action == "stop" else "running", db_id))
        return {"ok": True}

    def database_logs(self, actor, db_id):
        self.require(actor, "dev")
        return {"logs": self.engine.logs(self._db(db_id)["container"], 300)}

    def database_update(self, actor, db_id, d):
        """Edita o banco: limite de memória/CPU e política de reinício do container (os dados não são tocados)."""
        self.require(actor, "admin")
        row = self._db(db_id)
        out = self.docker_update(actor, row["container"], d)
        self.db.audit(actor["username"], "banco.editado", row["name"], str({k: d.get(k) for k in ("memory_mb", "cpus", "restart")}))
        return out

    def database_detail(self, actor, db_id):
        d = self._db(db_id)
        return {"limits": self.engine.container_limits(d["container"]), "links": self.db.q("SELECT a.id,a.name,ad.env_name FROM app_databases ad JOIN apps a ON a.id=ad.app_id WHERE ad.database_id=?", (db_id,))}

    def database_reveal(self, actor, db_id):
        self.require(actor, "admin")
        d = self._db(db_id)
        self.db.audit(actor["username"], "banco.senha_revelada", d["name"])
        internal = self.db_url(d)
        local = internal.replace(f"@{d['container']}:{DB_ENGINES[d['engine']]['port']}", f"@127.0.0.1:{d['port']}")
        return {"url_internal": internal, "url_local": local, "user": d["db_user"], "password": d["db_password"], "database": d["db_name"]}

    def link_database(self, actor, app_id, db_id, env_name=None):
        self.require(actor, "dev")
        a = self.get_app(app_id)
        d = self.db.one("SELECT * FROM databases WHERE id=?", (db_id,))
        if not d:
            raise PanelError("banco não encontrado", 404)
        env_name = env_name or ("REDIS_URL" if d["engine"] == "redis" else "DATABASE_URL")
        if not ENVKEY.match(env_name):
            raise PanelError("nome de variável inválido")
        self.db.x("INSERT OR REPLACE INTO app_databases(app_id,database_id,env_name) VALUES(?,?,?)", (app_id, db_id, env_name))
        self.db.audit(actor["username"], "banco.vinculado", f"{a['name']}↔{d['name']}", env_name)

    def unlink_database(self, actor, app_id, db_id):
        self.require(actor, "dev")
        self.db.x("DELETE FROM app_databases WHERE app_id=? AND database_id=?", (app_id, db_id))
        self.db.audit(actor["username"], "banco.desvinculado", f"{app_id}↔{db_id}")

    def delete_database(self, actor, db_id, delete_data=False):
        self.require(actor, "admin")
        d = self.db.one("SELECT * FROM databases WHERE id=?", (db_id,))
        if not d:
            raise PanelError("banco não encontrado", 404)
        if self.db.one("SELECT 1 FROM app_databases WHERE database_id=?", (db_id,)):
            raise PanelError("desvincule o banco das aplicações antes de remover", 409)
        self.engine.stop(d["container"])
        note = "dados preservados"
        if delete_data and d["data_base"] and d["storage_id"]:
            loc = self.db.one("SELECT * FROM storage_locations WHERE id=?", (d["storage_id"],))
            if loc and d["data_base"] == f"{loc['path']}/terabits/db-{d['name']}":
                ok, out = self.engine.remove_dirs(loc["path"], f"terabits/db-{d['name']}", d["image"] or None)
                if not ok:
                    raise PanelError(f"o banco foi parado, mas não consegui apagar os dados: {out}", 500)
                note = "dados APAGADOS do disco"
        self.db.x("DELETE FROM databases WHERE id=?", (db_id,))
        self.db.audit(actor["username"], "banco.removido", d["name"], note + (f" ({d['data_base']})" if d["data_base"] else ""))

    # ------------------------------------------------------------------ métricas e commits
    def commits(self, app_id):
        a = self.get_app(app_id)
        rows = gitops.commits(self.cfg.repos_dir / a["slug"])
        deployed = {r["commit_sha"]: r for r in self.db.q("SELECT commit_sha, status, id FROM deployments WHERE app_id=? AND status IN ('success','failed') ORDER BY id", (app_id,))}
        per_day, authors = {}, {}
        for c in rows:
            per_day[c["date"][:10]] = per_day.get(c["date"][:10], 0) + 1
            authors[c["author"]] = authors.get(c["author"], 0) + 1
            d = deployed.get(c["sha"])
            c["deploy"] = {"id": d["id"], "status": d["status"]} if d else None
        return {"commits": rows[:50], "per_day": per_day, "authors": authors, "total": len(rows)}

    def metrics(self, app_id, hours=6):
        self.get_app(app_id)
        return self.db.q("SELECT ts,cpu,mem_mb,healthy,latency_ms,up,total FROM samples WHERE app_id=? AND ts>? ORDER BY ts", (app_id, time.time() - hours * 3600))

    def overview(self, actor):
        apps = [self.app_view(a, actor, full=False) for a in self.db.q("SELECT * FROM apps ORDER BY name")]
        for a in apps:      # "grade de bits": os 8 últimos pipelines de cada app, do mais antigo ao mais recente
            last = self.db.q("SELECT id,status FROM deployments WHERE app_id=? ORDER BY id DESC LIMIT 8", (a["id"],))
            a["recent"] = [{"id": d["id"], "status": d["status"]} for d in reversed(last)]
        since = time.time() - 30 * 86400
        deps = self.db.q("SELECT status,trigger,started_at,finished_at FROM deployments WHERE started_at>? AND status IN ('success','failed')", (since,))
        ok = [d for d in deps if d["status"] == "success"]
        dur = [d["finished_at"] - d["started_at"] for d in deps if d["finished_at"]]
        return {"apps": apps,
                "dora": {"deploys_30d": len(deps), "success_rate": round(100 * len(ok) / len(deps)) if deps else None,
                         "rollbacks_30d": len([d for d in deps if d["trigger"] == "rollback"]),
                         "avg_pipeline_s": round(sum(dur) / len(dur)) if dur else None},
                "databases": len(self.db.q("SELECT id FROM databases")), "running_pipelines": len([a for a in apps if a["state"] == "running"])}

    def security_overview(self):
        rows = []
        for a in self.db.q("SELECT * FROM apps ORDER BY name"):
            s = self.db.one("""SELECT s.status, s.log, d.id AS dep, d.commit_sha FROM stages s JOIN deployments d ON d.id=s.deployment_id
                               WHERE d.app_id=? AND s.name='security' AND s.status!='skipped' ORDER BY d.id DESC LIMIT 1""", (a["id"],))
            rows.append({"app": a["name"], "app_id": a["id"], "trivy": bool(a["trivy"]), "scan": s})
        checks = [
            {"name": "Painel acessível só no próprio computador", "ok": self.cfg.bind in ("127.0.0.1", "localhost"), "hint": "defina PANEL_BIND=127.0.0.1 e publique atrás de HTTPS (proxy) para acesso remoto"},
            {"name": "Políticas de senha ativas (10+ caracteres, maiúscula, minúscula, número)", "ok": True, "hint": ""},
            {"name": "Bloqueio após 5 falhas de login", "ok": True, "hint": ""},
            {"name": "Containers das apps com no-new-privileges e capacidades mínimas", "ok": True, "hint": ""},
            {"name": "Webhooks do GitHub (HMAC) e do GitLab (token) verificados em tempo constante", "ok": True, "hint": ""},
            {"name": "Trivy ativo em todas as aplicações", "ok": all(r["trivy"] for r in rows) if rows else False, "hint": "ative nas configurações de cada aplicação"},
        ]
        return {"apps": rows, "checks": checks, "failed_logins_24h": len(self.db.q("SELECT id FROM audit WHERE action='login.falhou' AND ts>?", (time.time() - 86400,)))}

    def audit_log(self, limit=200):
        return self.db.q("SELECT ts,user,action,target,detail,ip FROM audit ORDER BY id DESC LIMIT ?", (limit,))

    # ------------------------------------------------------------------ webhook GitHub
    def webhook(self, app_id, headers, body, provider="github"):
        a = self.db.one("SELECT * FROM apps WHERE id=?", (app_id,))
        if provider == "gitlab":
            ok = bool(a) and security.verify_gitlab_token(a["webhook_secret"], headers.get("X-Gitlab-Token", ""))
            ev = {"Push Hook": "push", "Merge Request Hook": "pull_request", "Pipeline Hook": "pipeline", "Tag Push Hook": "tag"}.get(headers.get("X-Gitlab-Event", ""), headers.get("X-Gitlab-Event", ""))
        else:
            ok = bool(a) and security.verify_github_signature(a["webhook_secret"], body, headers.get("X-Hub-Signature-256", ""))
            ev = headers.get("X-GitHub-Event", "")
        if not ok:
            self.db.audit(provider, "webhook.rejeitado", str(app_id))
            raise PanelError("assinatura inválida" if provider == "github" else "token do webhook inválido", 401)
        if ev == "ping":
            return {"ok": True, "msg": "pong"}
        import json
        try:
            payload = json.loads(body)
        except ValueError:
            raise PanelError("payload inválido")
        if ev == "pipeline":      # GitLab: Pipeline Hook concluído = CI mudou
            st = (payload.get("object_attributes") or {}).get("status")
            ev, payload = "workflow_run", {"action": "completed" if st in ("success", "failed", "canceled", "skipped") else "in_progress"}
        if ev != "push":
            return self.github_webhook_event(a, ev, payload) or {"ok": True, "msg": f"evento {ev} ignorado"}
        if payload.get("ref") != f"refs/heads/{a['branch']}":
            return {"ok": True, "msg": "branch diferente; ignorado"}
        if not a["auto_deploy"]:
            return {"ok": True, "msg": "deploy automático desativado"}
        did = self.start_deploy(provider, app_id, "webhook")
        return {"ok": True, "deployment": did}

    # ------------------------------------------------------------------ rotinas em segundo plano
    def _probe(self, a, pl):
        """(status HTTP, ms) do health check: direto na porta do container ou pelo proxy do API server quando é cluster."""
        if pl.get("k8s"):
            st, _, ms = self.engine.for_server(pl["server"]).probe(pl["name"], a["container_port"], a["health_path"], 3)
            return st, ms
        st, _, ms = pipeline.http_get(pl["port"], a["health_path"], timeout=2, host=pl["host"])
        return st, ms

    def sample_once(self):
        now = time.time()
        stats_by = {}
        for a in self.db.q("SELECT * FROM apps WHERE current_deployment_id IS NOT NULL AND kind!='cron'"):
            act, _ = self.placements(a, persist=False)
            up, cpu, mem, lat = 0, 0.0, 0.0, 0.0
            codes = []      # uma sondagem por réplica e por ciclo (antes eram duas: metade das chamadas HTTP e ao Docker)
            for pl in act:
                key = pl["where"]
                if key not in stats_by:
                    try:
                        stats_by[key] = self.engine.for_server(pl["server"]).stats()
                    except Exception:  # noqa: BLE001
                        stats_by[key] = {}
                if a["kind"] == "worker":
                    st, ms = (200 if self.engine.for_server(pl["server"]).status(pl["name"]) == "running" else 0), 0.0
                else:
                    st, ms = self._probe(a, pl)
                codes.append(st)
                if 200 <= st < 400:
                    up += 1
                    lat = max(lat, ms)
                c, m = stats_by[key].get(pl["name"], (0.0, 0.0))
                cpu, mem = cpu + c, mem + m
            total = len(act)
            for pl, code in zip(act, codes):
                c, m = stats_by[pl["where"]].get(pl["name"], (0.0, 0.0))
                self.db.x("INSERT INTO ctr_samples(ts,kind,ref_id,name,server,cpu,mem_mb,up) VALUES(?,?,?,?,?,?,?,?)",
                          (now, "app", a["id"], pl["name"], pl["where"], c, m, 1 if 200 <= code < 400 else 0))
            self.db.x("INSERT INTO samples(ts,app_id,cpu,mem_mb,healthy,latency_ms,up,total) VALUES(?,?,?,?,?,?,?,?)", (now, a["id"], cpu, mem, 1 if up else 0, lat, up, total))
            self._health_alert(a, up, total)
            self._usage_add(a, now, cpu, mem, up, total, lat)
        self.sample_host(now)
        try:
            self.sample_databases(now, self.engine.stats())
        except Exception:  # noqa: BLE001
            pass
        for t in ("samples", "host_samples", "ctr_samples"):
            self.db.x(f"DELETE FROM {t} WHERE ts<?", (now - 7 * 86400 if t != "samples" else now - 86400,))
        self.db.x("DELETE FROM usage_hourly WHERE hour<?", (int((now - 400 * 86400) // 3600),))
        self.db.x("DELETE FROM tokens WHERE expires_at<?", (now,))
        try:
            self.terminal_cleanup()
        except Exception:  # noqa: BLE001
            pass
        self.db.seal_existing()   # rede de segurança: cifra qualquer segredo que tenha entrado em texto puro
        self.evaluate_alerts()

    def _health_alert(self, a, up, total):
        """Aplicação fora do ar (2 amostras seguidas sem resposta, evita alarme falso) ou degradada (parte das réplicas)."""
        st = self._health.setdefault(a["id"], {"fails": 0})
        st["fails"] = st["fails"] + 1 if up == 0 else 0
        self.set_alert(f"app.down:{a['id']}", st["fails"] >= 2, "critical", f"{a['name']} está fora do ar",
                       f"nenhuma das {total} réplica(s) respondeu ao health check {a['health_path']}", "health.down", "health.up")
        self.set_alert(f"app.degraded:{a['id']}", 0 < up < total, "warning", f"{a['name']} com réplicas fora do ar", f"{up}/{total} réplicas saudáveis")

    def poll_once(self):
        for a in self.db.q("SELECT * FROM apps WHERE auto_deploy=1"):
            try:
                head = gitops.remote_head(a["repo_url"], a["git_token"], a["branch"])
            except gitops.GitError:
                continue
            if not head:
                continue
            if not a["last_seen_sha"]:
                self.db.x("UPDATE apps SET last_seen_sha=? WHERE id=?", (head, a["id"]))
            elif head != a["last_seen_sha"]:
                self.db.x("UPDATE apps SET last_seen_sha=? WHERE id=?", (head, a["id"]))
                try:
                    self.start_deploy("github-poll", a["id"], "poll")
                except PanelError:
                    pass

    def start_background(self):
        def loop(fn, every, stretch=1):
            # modo econômico: sem ninguém usando o painel, as rotinas que não precisam de pressa rodam menos vezes
            while not self.stop_flag.wait(every * (self.eco_factor() if stretch else 1)):
                try:
                    fn()
                except Exception:  # noqa: BLE001
                    pass
        for fn, every in ((self.sample_once, self.cfg.sample_seconds), (self.poll_once, self.cfg.poll_seconds), (self.backup_tick, 60), (self.check_servers_tick, 300), (self.github_tick, 300), (self.checks_tick, 300), (self.cron_tick, 20), (self.previews_tick, 120), (self.ansible_drift_tick, 3600)):
            threading.Thread(target=loop, args=(fn, every, 0 if fn in (self.backup_tick, self.cron_tick) else 1), daemon=True).start()

    # ------------------------------------------------------------------ modo econômico
    _last_activity = 0.0

    def touch(self):
        """Chamado a cada requisição autenticada: marca que há alguém usando o painel agora."""
        self._last_activity = time.time()

    def eco_factor(self):
        """1 com o painel em uso (ou com alerta aberto); N vezes mais espaçado quando está ocioso. PANEL_ECO_IDLE_FACTOR=1 desliga."""
        n = int(getattr(self.cfg, "eco_idle_factor", 1) or 1)
        if n <= 1 or time.time() - self._last_activity < 300:
            return 1
        try:
            if self.db.one("SELECT 1 FROM alerts WHERE resolved_at IS NULL AND severity='critical' LIMIT 1"):
                return 1
        except Exception:  # noqa: BLE001
            pass
        return n

    def busy_apps(self):
        """Pipelines que estão mesmo trabalhando: os pausados à espera de aprovação podem ficar assim por horas e não contam."""
        paused = {r["app_id"] for r in self.db.q("SELECT app_id FROM deployments WHERE approval='pending'")}
        return self._running - paused

    def wait_idle(self, timeout=60, paused_ok=False):
        """Espera os pipelines terminarem; com `paused_ok`, os pausados à espera de aprovação não seguram a espera."""
        end = time.time() + timeout
        while time.time() < end:
            if not (self.busy_apps() if paused_ok else self._running):
                return True
            time.sleep(0.05)
        return False
