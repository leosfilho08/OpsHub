"""Conta Git conectada uma vez: o token de Integrações também baixa o código e lista os repositórios da conta.

Quem pode usar a conta: administrador sempre; desenvolvedor da equipe, se um administrador liberar; quem é de uma organização, nunca (veria os
repositórios da plataforma inteira). A autorização fica gravada na aplicação (`apps.git_account`) por quem escolheu o repositório, então a
publicação automática, sem ninguém logado, segue a mesma regra. Trocar o repositório refaz a conferência.
Quando quem escolheu foi alguém de uma organização, `git_account` vale -1: a aplicação usa só o token dela, para baixar o código e para consultar o CI,
e o endereço precisa ser da internet.
O token só vai por HTTPS e só para o servidor a que pertence."""
import urllib.parse
from typing import Any

from . import gitlab, gitops
from .area import Area
from .github import GitHub

PAGES = 5              # de 100 em 100, do mais recente para o mais antigo
DEVS = "git_account_devs"
BY_ORG = -1
DENIED = {401: "o token foi recusado: confira se venceu", 403: "o token não tem permissão para listar os repositórios", 0: "sem conexão com o servidor"}


class GitAccountMixin(Area):
    # ------------------------------------------------------------------ quem pode e qual token
    def may_use_account(self, actor) -> bool:
        """A pessoa pode usar a conta Git da plataforma?"""
        if actor.get("client_id") is not None or actor["role"] not in ("dev", "admin"):
            return False
        return actor["role"] == "admin" or self.db.setting(DEVS) == "1"

    def account_token(self, url):
        """O token de Integrações que serve para baixar este endereço, ou ""."""
        info = self.git_info(url) if str(url).startswith("https://") else None
        if not info:
            return ""
        if info["kind"] == "github":
            return self.github_app_token(info["owner"], info["repo"]) or self.db.setting("github_token")
        return self.db.setting("gitlab_token") if gitlab.host_trusts_global_token(info["host"], self.gitlab_hosts()) else ""

    def clone_token(self, app):
        """O token que baixa o código da aplicação: o dela vale mais que o da conta."""
        return app["git_token"] or (self.account_token(app["repo_url"]) if app["git_account"] == 1 else "")

    @staticmethod
    def repo_of(app):
        """O endereço para entregar ao git: o que veio de uma organização é conferido de novo a cada conexão."""
        return gitops.Public(app["repo_url"]) if app["git_account"] == BY_ORG else app["repo_url"]

    def account_for(self, actor, url):
        """Valor de `git_account` para um repositório escolhido por esta pessoa. O token pode ser cadastrado depois."""
        if actor.get("client_id") is not None:
            return BY_ORG
        return int(self.may_use_account(actor) and str(url).startswith("https://") and bool(self.git_info(url)))

    def git_account_share(self, actor, on) -> dict[str, Any]:
        """Libera (ou não) a conta para os desenvolvedores da equipe. O que já foi cadastrado continua como está."""
        self.require(actor, "admin")
        self.db.set_setting(DEVS, "1" if on else "")
        self.db.audit(actor["username"], "git.conta_para_devs", "", "liberada" if on else "só administradores")
        return {"devs": bool(on)}

    # ------------------------------------------------------------------ repositórios da conta
    def git_repos(self, actor) -> dict[str, Any]:
        """Os repositórios que os tokens de Integrações enxergam. Um provedor com problema não esconde o outro."""
        self.require(actor, "dev")
        out: dict[str, Any] = {"allowed": self.may_use_account(actor), "connected": [], "repos": [], "problems": []}
        if not out["allowed"]:
            return out
        sources = [("GitHub", self._github_all_repos)] if self.db.setting("github_token") or self.db.setting("github_app_id") else []
        if self.db.setting("gitlab_token"):
            for host in self.gitlab_hosts() or [gitlab.DEFAULT_HOST]:
                sources.append((f"GitLab ({host})", lambda host=host: self._gitlab_repos(self.db.setting("gitlab_token"), host)))      # type: ignore[misc]
        for name, load in sources:
            out["connected"].append(name)
            status, repos = load()
            out["repos"] += repos
            if status != 200:
                out["problems"].append(f"{name}: {DENIED.get(status, f'respondeu {status}')}")
        used = {}
        for a in self.db.q("SELECT id,name,repo_url FROM apps WHERE preview_of IS NULL ORDER BY id"):
            used.setdefault(self._repo_key(a["repo_url"]), {"id": a["id"], "name": a["name"]})
        for r in out["repos"]:
            r["app"] = used.get(self._repo_key(r["url"]))
        out["repos"].sort(key=lambda r: r["updated_at"], reverse=True)
        return out

    def _repo_key(self, url):
        info = self.git_info(url)
        return (info["host"], info["owner"].lower(), info["repo"].lower()) if info else (url,)

    @staticmethod
    def _pages(client, path):
        """(código da resposta que parou a leitura, itens lidos)."""
        rows = []
        for page in range(1, PAGES + 1):
            st, d, _ = client.request("GET", f"{path}&per_page=100&page={page}")
            if st != 200 or not isinstance(d, list):
                return st if st != 200 else 502, rows
            rows += d
            if len(d) < 100:
                break
        return 200, rows

    def _github_all_repos(self) -> tuple[Any, list[dict[str, Any]]]:
        """Os do aplicativo conectado pelo botão e os do token, sem repetir."""
        token, app = self.db.setting("github_token"), self.db.setting("github_app_id")
        st, rows = self.github_app_repos() if app else (200, [])
        if token:
            other, more = self._pages(GitHub(token, self.github_transport), "/user/repos?sort=pushed")
            st, rows = other if st == 200 else st, [*rows, *more]
        return st, self._github_rows({r["full_name"]: r for r in rows if r.get("full_name")}.values())

    @staticmethod
    def _github_rows(rows) -> list[dict[str, Any]]:
        return [{"provider": "github", "name": r["full_name"], "url": f"https://github.com/{r['full_name']}", "private": bool(r.get("private")),
                     "branch": r.get("default_branch") or "main", "updated_at": r.get("pushed_at") or ""} for r in rows if not r.get("archived")]

    def _gitlab_repos(self, token, host) -> tuple[Any, list[dict[str, Any]]]:
        st, rows = self._pages(gitlab.GitLab(token, host, self.github_transport), "/projects?membership=true&archived=false&order_by=last_activity_at")
        return st, [{"provider": "gitlab", "name": r["path_with_namespace"], "url": f"https://{host}/{urllib.parse.quote(r['path_with_namespace'])}", "private": r.get("visibility") != "public",
                     "branch": r.get("default_branch") or "main", "updated_at": r.get("last_activity_at") or ""} for r in rows if r.get("path_with_namespace")]
