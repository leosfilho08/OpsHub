"""Aplicações: cadastro, validação, visão para as telas e variáveis de ambiente."""
import contextlib
import json
import re
import secrets
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

from . import gitops, jobs as jobsmod, proxy as proxymod, publishwindow, repoconfig, rollout as rolloutmod, security
from .area import Area
from .appfacts import AppFacts
from .appstate import app_state
from .db import ident, next_id
from .engine import port_free
from .appdomains import extras
from .editrev import changed_meanwhile, rev_of
from .errors import PanelError, whole
from .secretvault import is_ref

SLUG = re.compile(r"^[a-z0-9][a-z0-9-]{1,38}[a-z0-9]$")
ENVKEY = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,63}$")

# o que o formulário da tela Pipeline mostra e grava
PIPELINE_FIELDS = ("branch", "context_dir", "dockerfile", "health_path", "test_image", "test_command", "memory", "cpus", "release_command", "container_port", "trivy", "trivy_block",
                   "auto_deploy", "require_approval", "backup_before_deploy", "require_ci", "deploy_window", "custom_stages", "pipeline_follow", "pipeline_toml")


class AppsMixin(Area):
    # ------------------------------------------------------------------ portas
    def free_port(self, kind, offset=0):
        """Porta livre na faixa de `kind` (Rede, Ajustes). `offset` afasta os containers de teste uns dos outros."""
        first, last = self.p.network.port_range(kind)
        used = ({r["host_port"] for r in self.db.q("SELECT host_port FROM apps")} | {r["port"] for r in self.db.q("SELECT port FROM databases")}
                | {r["host_port"] for r in self.db.q("SELECT host_port FROM replicas")} | {r["host_port"] for r in self.db.q("SELECT host_port FROM service_ports")}
                | {d["host_port"] for a in self.db.q("SELECT doors FROM apps WHERE doors!=''") for d in self.app_doors(a)} | self.p._temp_ports | set(self.p.network.reserved_ports()))
        for p in range(first + offset if first + offset <= last else first, last + 1):
            if p not in used and port_free(p):
                return p
        raise PanelError(f"sem portas livres entre {first} e {last}; aumente a faixa em Rede, Ajustes", 500)

    @contextlib.contextmanager
    def temp_port(self, offset=0) -> Iterator[Any]:
        """Porta para um container temporário, reservada até ele iniciar: dois deploys ao mesmo tempo nunca recebem a mesma."""
        with self.p._mu:
            port = self.free_port("test", offset)
            self.p._temp_ports.add(port)
        try:
            yield port
        finally:
            with self.p._mu:
                self.p._temp_ports.discard(port)

    # ------------------------------------------------------------------ apps
    def _validate_app(self, d, partial=False) -> dict[Any, Any]:
        out = {}
        def need(k) -> bool: return d.get(k) is not None
        if need("repo_url") or not partial:
            err = gitops.validate_repo_url(str(d.get("repo_url", "")), self.cfg.allow_local_repos)
            if err:
                raise PanelError(err, 400, {"field": "repo_url"})
            out["repo_url"] = d["repo_url"].strip()
        for k, blank in (("context_dir", "."), ("dockerfile", "Dockerfile"), ("compose_file", "")):
            if need(k):
                v = str(d[k]).strip() or blank
                if v.startswith("/") or ".." in Path(v).parts or "\n" in v:
                    raise PanelError(f"{k} inválido (use caminho relativo dentro do repositório)")
                out[k] = v
        if need("branch"):
            if not re.match(r"^[A-Za-z0-9._/-]{1,80}$", str(d["branch"])) or str(d["branch"]).startswith("-"):
                raise PanelError("branch inválido", 400, {"field": "branch"})
            out["branch"] = d["branch"]
        if need("container_port"):
            try:
                p = int(d["container_port"])
            except (TypeError, ValueError):
                raise PanelError("porta do container inválida", 400, {"field": "container_port"})
            if not 1 <= p <= 65535:
                raise PanelError("porta do container inválida", 400, {"field": "container_port"})
            out["container_port"] = p
        if need("health_path"):
            if not str(d["health_path"]).startswith("/"):
                raise PanelError("o caminho do health check deve começar com /", 400, {"field": "health_path"})
            out["health_path"] = d["health_path"]
        for k in ("test_image", "test_command", "git_token"):
            if need(k):
                out[k] = str(d[k]).strip()[:500]
        if out.get("test_image") and not re.match(r"^[A-Za-z0-9._/:@-]+$", out["test_image"]):
            raise PanelError("imagem de teste inválida", 400, {"field": "test_image"})
        if need("release_command"):
            rc = str(d["release_command"]).strip()
            if len(rc) > 500 or "\n" in rc or "\r" in rc:
                raise PanelError("comando de release: até 500 caracteres, em uma linha", 400, {"field": "release_command"})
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
        if need("tags"):
            out["tags"] = json.dumps(self.clean_tags(d["tags"]), ensure_ascii=False)
        if need("deploy_window"):
            try:
                out["deploy_window"] = publishwindow.normalize(d["deploy_window"])
            except ValueError as e:
                raise PanelError(f"horário para publicar: {e}") from None
        for k in ("trivy", "trivy_block", "auto_deploy", "require_approval", "backup_before_deploy", "require_ci", "previews_enabled"):
            if need(k):
                out[k] = 1 if d[k] else 0
        if need("kind"):
            if d["kind"] not in jobsmod.KINDS:
                raise PanelError("tipo inválido (web, worker, cron ou compose)")
            out["kind"] = d["kind"]
        if need("compose_service"):
            svc = str(d["compose_service"]).strip()
            if svc and not re.match(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,60}$", svc):
                raise PanelError("nome do serviço principal inválido", 400, {"field": "compose_service"})
            out["compose_service"] = svc
        if need("run_command"):
            rc = str(d["run_command"]).strip()
            if len(rc) > 500 or "\n" in rc or "\r" in rc:
                raise PanelError("comando: até 500 caracteres, em uma linha", 400, {"field": "run_command"})
            out["run_command"] = rc
        if need("schedule"):
            out["schedule"] = self.p.testing.validate_schedule(d["schedule"]) if str(d["schedule"]).strip() else ""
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
                out["client_id"] = whole(d["client_id"], "organização", "client_id")
                if not self.db.one("SELECT id FROM clients WHERE id=?", (out["client_id"],)):
                    raise PanelError("organização não existe")
        if need("replicas"):
            try:
                n = int(d["replicas"])
            except (TypeError, ValueError):
                raise PanelError("réplicas inválido", 400, {"field": "replicas"})
            if not 1 <= n <= 10:
                raise PanelError("réplicas: de 1 a 10", 400, {"field": "replicas"})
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
                    raise PanelError("domínio inválido (ex.: app.exemplo.com.br ou meu-app.localhost)", 400, {"field": "domain"})
                other = self.p.network.domain_owner(dom, d.get("_app_id", 0))
                if other:
                    raise PanelError(f"o domínio já está em uso por {other}", 409, {"field": "domain"})
            out["domain"] = dom
        if need("memory"):
            if not re.match(r"^\d+[mg]$", str(d["memory"])):
                raise PanelError("memória: ex. 512m ou 1g", 400, {"field": "memory"})
            out["memory"] = d["memory"]
        if need("cpus"):
            try:
                float(d["cpus"])
            except ValueError:
                raise PanelError("cpus inválido", 400, {"field": "cpus"})
            out["cpus"] = str(d["cpus"])
        return out

    def create_app(self, actor, d) -> int:
        self.require(actor, "dev")
        name = str(d.get("name", "")).strip().lower()
        if not SLUG.match(name):
            raise PanelError("nome: 3 a 40 caracteres, minúsculas, números e hífen", 400, {"field": "name"})
        if self.db.one("SELECT id FROM apps WHERE slug=?", (name,)):
            raise PanelError("já existe uma aplicação com esse nome", 409, {"field": "name"})
        v = self._validate_app(d)
        self._check_kind(v)
        v.setdefault("branch", "main"); v.setdefault("context_dir", "."); v.setdefault("dockerfile", "Dockerfile")
        v.setdefault("container_port", 3000); v.setdefault("health_path", "/health")
        port = self.free_port("apps")
        if d.get("pipeline_follow") is not False:       # prévias e aplicativos do catálogo ficam fora do padrão
            self.p.deploys.follow_on_create(v)
        cols = {"name": name, "slug": name, "host_port": port, "webhook_secret": secrets.token_hex(20), "created_at": time.time(), **v}
        cols["git_account"] = self.p.git.account_for(actor, v["repo_url"])
        cols.setdefault("auto_deploy", 1)
        cols.setdefault("trivy", 1)              # procurar CVEs vem ligado; barrar a publicação por causa delas é escolha de cada aplicação
        cols.setdefault("trivy_block", 0)
        cols["webhook_secret"] = self.db.seal(cols["webhook_secret"])
        if cols.get("git_token"):
            cols["git_token"] = self.db.seal(cols["git_token"])
        aid = self.db.x(f"INSERT INTO apps(id,{','.join(ident(c) for c in cols)}) VALUES({next_id('apps', 'volume')},{','.join('?' * len(cols))})", tuple(cols.values()))
        self.db.audit(actor["username"], "app.criada", name, gitops.redact_url(v["repo_url"]))
        return aid

    def _check_kind(self, v, cur=None) -> None:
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
        if kind == "compose":
            self.check_compose_app({**(cur or {}), **v})
        if cur and cur["current_deployment_id"] and kind != cur["kind"] and "compose" in (kind, cur["kind"]):
            raise PanelError("esta aplicação já foi publicada: para trocar entre Docker Compose e outro tipo, crie uma aplicação nova", 409)

    def update_app(self, actor, app_id, d) -> None:
        """`seen`: o `pipeline_rev` que a tela Pipeline leu. Sem ele (API, linha de comando, ajustes de um campo só), grava direto."""
        self.require(actor, "dev")
        if d.get("seen") is None:
            return self._update_app(actor, app_id, d)
        with self.p._edit_mu:
            if d["seen"] != self.pipeline_rev(self.get_app(app_id)):
                raise changed_meanwhile("os ajustes da pipeline desta aplicação mudaram")
            return self._update_app(actor, app_id, d)

    @staticmethod
    def pipeline_rev(a) -> str:
        return rev_of([a[c] for c in PIPELINE_FIELDS])

    def _update_app(self, actor, app_id, d) -> None:
        cur = self.get_app(app_id)
        v = self._validate_app({**d, "_app_id": app_id}, partial=True)
        self.test_env_guard(cur, v)
        self._check_kind(v, cur)
        self.p.deploys.follow_on_update(cur, v, d.get("pipeline_follow"))
        if v.get("repo_url", cur["repo_url"]) != cur["repo_url"]:
            v["git_account"] = self.p.git.account_for(actor, v["repo_url"])
        elif d.get("git_account"):                  # “usar a conta conectada” em uma aplicação que já existia
            v["git_account"] = self.p.git.account_for(actor, cur["repo_url"])
        moved = "client_id" in v and not cur["preview_of"]
        if moved:
            self.p.network.assign_apps({app_id: v.pop("client_id")}, bool(d.get("force")))
        if "domain" in v:           # o principal novo pode ser um dos outros endereços; sem principal, os outros saem junto
            left = [x for x in extras(cur) if x["domain"] != v["domain"]] if v["domain"] else []
            v["extra_domains"] = json.dumps(left) if left else ""
        if v:
            sv = {k: (self.db.seal(x) if k == "git_token" and x else x) for k, x in v.items()}
            self.db.x(f"UPDATE apps SET {','.join(ident(k) + '=?' for k in sv)} WHERE id=?", (*sv.values(), app_id))
        self.db.audit(actor["username"], "app.alterada", str(app_id), ",".join([k for k in v if k != "git_token"] + ["client_id"] * moved))
        if "domain" in v:
            self.p.machines.sync_proxy()

    def delete_app(self, actor, app_id) -> None:
        self.require(actor, "admin")
        a = self.get_app(app_id)
        copies = self.db.q("SELECT * FROM apps WHERE preview_of=?", (app_id,))      # ambiente de teste e prévias saem junto
        if {app_id, *(c["id"] for c in copies)} & self.p._running:
            raise PanelError("há uma publicação em andamento", 409)
        for c in copies:
            self._drop_copy(c)
        act, stale = self.p.machines.placements(a, persist=False)
        for pl in act + stale:
            self.engine.for_server(pl["server"]).stop(pl["name"])
        if a["kind"] == "compose":
            self.compose_remove(a)
        for t in ("envs", "app_databases", "samples", "replicas", "app_env_groups", "app_volumes", "cron_runs", "gh_state", "scans", "usage_hourly", "app_visits", "app_pages", "app_countries", "commits", "code_changes", "app_logos"):
            self.db.x(f"DELETE FROM {t} WHERE app_id=?", (app_id,))
        for d in self.db.q("SELECT id FROM deployments WHERE app_id=?", (app_id,)):
            self.db.x("DELETE FROM stages WHERE deployment_id=?", (d["id"],))
            self.db.x("DELETE FROM rollout_steps WHERE deployment_id=?", (d["id"],))
            self.db.x("DELETE FROM deployment_commits WHERE deployment_id=?", (d["id"],))
        self.db.x("DELETE FROM deployments WHERE app_id=?", (app_id,))
        self.db.x("DELETE FROM tokens WHERE app_id=?", (app_id,))          # o número da aplicação pode ser de outra amanhã
        self.p.deploys._dequeue(app_id)
        self.p.testing._forget_tests(self.db.q("SELECT id,app_id FROM app_tests WHERE app_id=?", (app_id,)))
        self.db.x("DELETE FROM apps WHERE id=?", (app_id,))
        self.db.x("UPDATE inbox SET settled_at=? WHERE app_id=? AND settled_at IS NULL", (time.time(), app_id))
        self.db.x("DELETE FROM network_links WHERE kind='app' AND ref_id=?", (app_id,))
        self.p.monitoring.drop_app_alerts(app_id)
        self.p.machines.drop_kept_logs(a)
        self.db.audit(actor["username"], "app.removida", a["name"])
        self.p.machines.sync_proxy()

    def get_app(self, app_id):
        a = self.db.one("SELECT * FROM apps WHERE id=?", (app_id,))
        if not a:
            raise PanelError("aplicação não encontrada", 404)
        return a

    @staticmethod
    def code_ok(a, status) -> bool:
        """A resposta HTTP conta como saudável? Um aplicativo de loja não tem health check próprio: pedir senha (401) também é estar no ar."""
        return 200 <= status < (500 if a.get("store_item") else 400)

    def start_seconds(self, a):
        """Quanto esperar a aplicação responder. Aplicativos de loja criam banco e tabelas na primeira vez."""
        return max(self.p.health_timeout, 300) if a.get("store_item") else self.p.health_timeout

    def _app_url(self, a, replicas) -> str:
        """Endereço direto da primeira réplica. Num servidor remoto é o endereço dele; num cluster só se chega pelo domínio."""
        first = next((r for r in replicas if r["idx"] == 0), None) or {}
        return "" if first.get("kind") == "kubernetes" else self.p.network.app_address(a, first.get("host") or "127.0.0.1")

    def app_views(self, apps, user=None) -> list[dict[Any, Any]]:
        """A lista inteira com os fatos lidos de uma vez."""
        facts = AppFacts(self.db, apps)
        return [self.app_view(a, user, full=False, facts=facts) for a in apps]

    def app_view(self, a, user=None, full=True, facts=None) -> dict[Any, Any]:
        facts = facts or AppFacts(self.db, [a])
        v = {k: a[k] for k in ("id", "name", "slug", "branch", "context_dir", "dockerfile", "container_port", "host_port", "health_path",
                               "test_image", "test_command", "trivy", "trivy_block", "auto_deploy", "deploy_window", "memory", "cpus", "current_deployment_id", "last_seen_sha",
                               "replicas", "domain", "require_approval", "backup_before_deploy", "release_command", "require_ci", "kind", "schedule", "run_command", "compose_file", "compose_service", "store_item", "strategy", "client_id", "preview_of", "pr_number", "pr_title", "previews_enabled")}
        v["rollout"] = rolloutmod.normalize(json.loads(a["rollout"] or "{}"))
        v["custom_stages"] = json.loads(a["custom_stages"] or "[]")
        v["compose_services"] = json.loads(a["compose_services"] or "[]")
        v["org"] = facts.org(a)
        v["volumes"] = facts.volumes(a)
        v["env_group_ids"] = facts.groups(a)
        v["server_ids"] = [int(x) for x in (a["server_ids"] or "").split(",") if x]
        v["repo_url"] = gitops.redact_url(a["repo_url"])
        v["has_git_token"], v["git_account"] = bool(a["git_token"]), a["git_account"] == 1
        replicas = facts.replicas(a)
        v["url"] = self._app_url(a, replicas)
        if a["domain"]:
            v["domain_url"] = f"https://{a['domain']}"
        v["other_domains"], v["access_user"] = extras(a), a["access_user"]
        if full:
            v["lan"] = self.p.network.app_lan_view(a)
        v["replica_list"] = [{"idx": r["idx"], "server": r["name"] or "local", "port": r["host_port"]} for r in replicas]
        v["awaiting_approval"] = facts.waiting(a)
        v["running_pipeline"] = a["id"] in self.p._running
        v["current"], v["last_deployment"], v["sample"] = cur, last, s = facts.current(a), facts.last(a), facts.sample(a)
        v["state"] = app_state(kind=a["kind"], current=bool(cur), running=v["running_pipeline"], awaiting_approval=bool(v["awaiting_approval"]),
                               last_status=(last or {}).get("status"), healthy=bool(s["healthy"]) if s else None, stopped=bool(a["stopped_at"]))
        if full:
            v["pipeline_rev"] = self.pipeline_rev(a)
        v["stopped_at"], v["maintenance_at"], v["maintenance_text"] = a["stopped_at"], a["maintenance_at"], a["maintenance_text"]
        v["environment"] = a["environment"]
        v["test_env"] = None if a["preview_of"] else self.test_env_link(a, facts.test_env(a))
        v["tags"] = json.loads(facts.tags(a) or "[]")
        v["publish_window"] = self.p.deploys.window_view(a, user, facts.queued(a)) if user else None
        v["db_env"] = self.db_envs(a)
        if full:
            v["env_waiting"] = self.env_waiting(a)
        if full and user and user.get("client_id") is None:
            v["pipeline"] = self.p.deploys.pipeline_link(a)
            v.update(uses_registry=bool(self.db.setting("image_publish_ref")), tests_before=bool(self.p.testing.tests_for(a, "before")), tests_after=self.p.testing.tests_after(a))
        if full and user and security.ROLES[user["role"]] >= security.ROLES["dev"]:
            v["webhook_secret"] = a["webhook_secret"]
        info = self.p.git.git_info(a, facts.gitlab_hosts())
        v["git_provider"] = info["kind"] if info else None
        return v

    # ------------------------------------------------------------------ variáveis
    def get_env(self, actor, app_id, reveal=False) -> list[dict[str, Any]]:
        self.get_app(app_id)
        if reveal:
            self.require(actor, "admin")
            self.db.audit(actor["username"], "env.revelada", str(app_id))
        rows = self.db.q("SELECT key,value,secret,updated_at FROM envs WHERE app_id=? ORDER BY key", (app_id,))
        return [{"key": r["key"], "value": r["value"] if (reveal or not r["secret"] or is_ref(r["value"])) else "••••••••", "secret": bool(r["secret"]), "vault": is_ref(r["value"]), "at": r["updated_at"]} for r in rows]

    def set_env(self, actor, app_id, items, delete=(), seen=None) -> None:
        """`seen`: {nome: `at` que a tela leu, ou None para variável nova}. Se outra pessoa mudou uma delas, nada é gravado."""
        self.require(actor, "dev")
        with self.p._edit_mu:
            self._env_unchanged(app_id, seen or {}, set(delete))
            self._set_env(actor, app_id, items, delete)

    def _env_unchanged(self, app_id, seen, delete) -> None:
        if not isinstance(seen, dict):
            raise PanelError("versão lida inválida")
        now = {r["key"]: r["updated_at"] for r in self.db.q("SELECT key,updated_at FROM envs WHERE app_id=?", (app_id,))}
        # apagar o que outra pessoa já apagou não é conflito
        stale = sorted(k for k, at in seen.items() if now.get(k) != at and not (k in delete and k not in now))
        if stale:
            raise changed_meanwhile(f"{', '.join(stale[:5])} {'mudou' if len(stale) == 1 else 'mudaram'}")

    def _set_env(self, actor, app_id, items, delete) -> None:
        a = self.get_app(app_id)
        old = {r["key"]: r["value"] for r in self.db.q("SELECT key,value FROM envs WHERE app_id=?", (app_id,))}
        for it in items:
            self.p.vaults.check_env_ref(actor, str(it.get("value", "")), a, old.get(str(it.get("key", ""))))
        new = {}
        for it in items:
            k = str(it.get("key", ""))
            if not ENVKEY.match(k):
                raise PanelError(f"nome de variável inválido: {k}")
            if "\n" in str(it.get("value", "")) or "\r" in str(it.get("value", "")):
                raise PanelError(f"o valor de {k} não pode ter quebra de linha")
            if str(it.get("value", "")) == "••••••••":
                continue  # não alterado na interface
            new[k] = str(it.get("value", ""))
            self.db.x("INSERT INTO envs(app_id,key,value,secret,updated_at) VALUES(?,?,?,?,?) ON CONFLICT(app_id,key) DO UPDATE SET value=excluded.value, secret=excluded.secret, updated_at=excluded.updated_at",
                      (app_id, k, self.db.seal(str(it.get("value", ""))), 1 if it.get("secret", True) else 0, time.time()))
        for k in delete:
            self.db.x("DELETE FROM envs WHERE app_id=? AND key=?", (app_id, k))
        said = self.env_diff(old, new, delete)
        if said:
            self.db.audit(actor["username"], "env.alterada", str(app_id), said)

    def version_env(self, dep) -> dict[str, Any]:
        return {"APP_VERSION": (dep.get("commit_sha") or "")[:7] or "dev"}
