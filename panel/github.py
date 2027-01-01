"""Integração com GitHub e GitLab: status no commit, porta de qualidade do CI, métricas de pipelines/PRs(MRs) e verificação do webhook.

Usa apenas a API REST (urllib). O token fica em settings (github_token / gitlab_token) ou, se faltar, no token Git da aplicação.
O GitLab (gitlab.py) devolve respostas normalizadas, então todo o resto do painel trata os dois provedores do mesmo jeito.
O transporte HTTP é injetável (panel.github_transport) para os testes não dependerem da rede.
"""
import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any

from .area import Area
from .credentials import failure_kind
from . import halt, legacy, security
from .words import count

API = "https://api.github.com"
CONTEXT = "opsteira/deploy"
OWN_CONTEXTS = (CONTEXT, *legacy.COMMIT_STATUSES)       # o que o próprio painel publica não conta como CI
CACHE_TTL = 300


def parse_repo(url: str) -> tuple[Any, Any] | None:
    """https://github.com/org/repo(.git) ou git@github.com:org/repo.git -> (org, repo); outro host -> None."""
    m = re.match(r"^(?:https://(?:[^/@]+@)?github\.com/|git@github\.com:|ssh://git@github\.com/)([\w.-]+)/([\w.-]+?)(?:\.git)?/?$", url or "")
    return (m.group(1), m.group(2)) if m else None


class _SafeRedirect(urllib.request.HTTPRedirectHandler):
    """O log do GitHub Actions vem de outro servidor, por redirecionamento. O token fica só com quem o emitiu."""
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        new = super().redirect_request(req, fp, code, msg, headers, newurl)
        old, to = urllib.parse.urlsplit(req.full_url), urllib.parse.urlsplit(newurl)
        if new and (old.scheme, old.netloc) != (to.scheme, to.netloc):
            for name in ("Authorization", "Private-token"):
                new.remove_header(name)
        return new


_opener = urllib.request.build_opener(_SafeRedirect)


def urllib_transport(method, url, headers, body, timeout=15):
    req = urllib.request.Request(security.http_only(url), data=body, headers=headers, method=method)
    try:
        with _opener.open(req, timeout=timeout) as r:
            return r.status, r.read().decode(errors="replace"), dict(r.headers)
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode(errors="replace"), dict(e.headers)
    except Exception as e:  # noqa: BLE001
        return 0, str(e), {}


from . import gitlab  # noqa: E402  (depois de CONTEXT/urllib_transport, que o gitlab.py importa daqui)


class GitHub:
    kind = "github"

    def __init__(self, token, transport=None) -> None:
        self.token, self.transport = token, transport or urllib_transport

    def request(self, method, path, payload=None) -> tuple[Any, Any, Any]:
        headers = {"Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28", "User-Agent": "opsteira-panel",
                   "Authorization": f"Bearer {self.token}"}
        body = None
        if payload is not None:
            body = json.dumps(payload).encode()
            headers["Content-Type"] = "application/json"
        status, text, hdr = self.transport(method, API + path, headers, body)
        try:
            data = json.loads(text) if text else {}
        except ValueError:
            data = {"message": text[:200]}
        return status, data, hdr

    def whoami(self) -> tuple[Any, Any, Any]:
        st, d, hdr = self.request("GET", "/user")
        return st, d, hdr

    def set_status(self, owner, repo, sha, state, target_url="", description="") -> tuple[Any, Any, Any]:
        payload = {"state": state, "context": CONTEXT, "description": description[:140]}
        if target_url:
            payload["target_url"] = target_url
        return self.request("POST", f"/repos/{owner}/{repo}/statuses/{sha}", payload)

    def ci_state(self, owner, repo, sha) -> tuple[str, str]:
        """Resume o CI do commit: success | failure | pending | none, ignorando o status do próprio painel."""
        checks, st1 = [], 0
        st1, d1, _ = self.request("GET", f"/repos/{owner}/{repo}/commits/{sha}/check-runs?per_page=100")
        if st1 == 200:
            checks = d1.get("check_runs", [])
        st2, d2, _ = self.request("GET", f"/repos/{owner}/{repo}/commits/{sha}/status")
        statuses = [s for s in d2.get("statuses", []) if s.get("context") not in OWN_CONTEXTS] if st2 == 200 else []
        if st1 not in (200, 404) and st2 not in (200, 404):
            return "error", f"GitHub respondeu {st1 or st2}: {(d1 or d2).get('message', 'sem resposta')}"
        if not checks and not statuses:
            return "none", "nenhum check ou status de CI neste commit"
        bad = [c["name"] for c in checks if c.get("status") == "completed" and c.get("conclusion") in ("failure", "timed_out", "cancelled", "action_required", "startup_failure")]
        bad += [s["context"] for s in statuses if s.get("state") in ("failure", "error")]
        if bad:
            return "failure", "CI falhou: " + ", ".join(sorted(set(bad))[:5])
        pending = [c["name"] for c in checks if c.get("status") != "completed"] + [s["context"] for s in statuses if s.get("state") == "pending"]
        if pending:
            return "pending", "aguardando: " + ", ".join(sorted(set(pending))[:5])
        return "success", count(len(checks) + len(statuses), "verificação do CI aprovada", "verificações do CI aprovadas")

    def runs(self, owner, repo, branch, n=20):
        st, d, _ = self.request("GET", f"/repos/{owner}/{repo}/actions/runs?branch={branch}&per_page={n}")
        return d.get("workflow_runs", []) if st == 200 else None

    def job_log(self, owner, repo, job_id) -> tuple[Any, Any]:
        """(código, texto) do log de um job do Actions; 404 enquanto ele não termina."""
        st, text, _ = self.transport("GET", f"{API}/repos/{owner}/{repo}/actions/jobs/{job_id}/logs",
                                     {"Accept": "application/vnd.github+json", "User-Agent": "opsteira-panel", "Authorization": f"Bearer {self.token}"}, None)
        return st, text

    def open_pulls(self, owner, repo) -> int | None:
        st, d, _ = self.request("GET", f"/repos/{owner}/{repo}/pulls?state=open&per_page=100")
        return len(d) if st == 200 and isinstance(d, list) else None

    def list_pulls(self, owner, repo):
        st, d, _ = self.request("GET", f"/repos/{owner}/{repo}/pulls?state=open&per_page=100")
        return d if st == 200 and isinstance(d, list) else None

    def comment(self, owner, repo, number, text):
        st, d, _ = self.request("POST", f"/repos/{owner}/{repo}/issues/{number}/comments", {"body": text})
        return d.get("id") if st in (200, 201) else None

    def edit_comment(self, owner, repo, cid, text, number=None) -> bool:
        st, _, _ = self.request("PATCH", f"/repos/{owner}/{repo}/issues/comments/{cid}", {"body": text})
        return st == 200

    def hooks(self, owner, repo):
        st, d, _ = self.request("GET", f"/repos/{owner}/{repo}/hooks")
        return d if st == 200 and isinstance(d, list) else None


def a_enabled(app) -> bool:
    return bool(app.get("previews_enabled"))


class GitHubMixin(Area):
    github_transport = None
    ci_timeout = 15 * 60
    ci_poll = 10

    # ------------------------------------------------------------------ configuração
    @staticmethod
    def _only_own_token(app) -> bool:
        """O repositório foi escolhido por uma organização: com o token da plataforma, ela leria o CI de qualquer repositório da conta."""
        return bool(app) and app.get("git_account") == -1

    def github_token(self, app=None):
        if self._only_own_token(app):
            return app["git_token"] or ""
        repo = parse_repo(app["repo_url"]) if app else None
        return (self.github_app_token(*repo) if repo else "") or self.db.setting("github_token") or (app["git_token"] if app and app["git_token"] else "")

    def gitlab_hosts(self):
        return gitlab.parse_hosts(self.db.setting("gitlab_hosts"))

    def git_info(self, app_or_url, hosts=None) -> dict[str, Any] | None:
        """{'kind': 'github'|'gitlab', 'host', 'owner', 'repo'} ou None (repositório local/outro provedor). `hosts`: os de `gitlab_hosts`, já lidos."""
        url = app_or_url if isinstance(app_or_url, str) else app_or_url["repo_url"]
        pr = parse_repo(url)
        if pr:
            return {"kind": "github", "host": "github.com", "owner": pr[0], "repo": pr[1]}
        gl = gitlab.parse_repo(url, self.gitlab_hosts() if hosts is None else hosts)
        if gl:
            return {"kind": "gitlab", "host": gl[0], "owner": gl[1], "repo": gl[2]}
        return None

    def git_token(self, info, app=None):
        """Token para falar com a API do provedor. O token global do GitLab só vai para gitlab.com/hosts cadastrados."""
        if info["kind"] == "github":
            return self.github_token(app) or ("" if app else self.github_app_token(info["owner"], info["repo"]))
        if gitlab.host_trusts_global_token(info["host"], self.gitlab_hosts()) and not self._only_own_token(app):
            return self.db.setting("gitlab_token") or (app["git_token"] if app and app["git_token"] else "")
        return app["git_token"] if app and app["git_token"] else ""

    def git_client(self, info, token):
        if info["kind"] == "github":
            return GitHub(token, self.github_transport)
        return gitlab.GitLab(token, info["host"], self.github_transport)

    def github_for(self, app) -> tuple[Any, Any, Any] | None:
        """(cliente, owner, repo) ou None se o repositório não é do GitHub/GitLab ou falta token (vale para os dois provedores)."""
        info = self.git_info(app)
        if not info:
            return None
        tok = self.git_token(info, app)
        if not tok:
            return None
        return self.git_client(info, tok), info["owner"], info["repo"]

    def git_commit_url(self, app, sha) -> str:
        info = self.git_info(app)
        if not info or not sha:
            return ""
        if info["kind"] == "github":
            return f"https://github.com/{info['owner']}/{info['repo']}/commit/{sha}"
        return f"https://{info['host']}/{info['owner']}/{info['repo']}/-/commit/{sha}"

    def git_label(self, app):
        info = self.git_info(app)
        return {"github": "GitHub", "gitlab": "GitLab"}.get(info["kind"] if info else "", "Git")

    def github_settings(self) -> dict[str, Any]:
        t = self.db.setting("github_token")
        g = self.db.setting("gitlab_token")
        return {"token_set": bool(t), "app_set": bool(self.db.setting("github_app_id")), "devs": self.db.setting("git_account_devs") == "1", "token_hint": ("…" + t[-4:]) if t else "", "credential": self.p.access.credential_info("github", "github_token"), "public_url": self.db.setting("public_url"),
                "gitlab": {"token_set": bool(g), "token_hint": ("…" + g[-4:]) if g else "", "credential": self.p.access.credential_info("gitlab", "gitlab_token"), "hosts": self.gitlab_hosts()}}

    def github_configure(self, actor, d) -> dict[str, Any]:
        self.require(actor, "admin")
        # O GitLab passou a gerar tokens com dois pontos no fim (glpat-<dados>.01.<verificação>), de até 333 caracteres.
        for key, name, rx in (("token", "GitHub", r"[\w-]{20,255}"), ("gitlab_token", "GitLab", r"[A-Za-z0-9_.-]{20,333}")):
            if key in d:
                tok = str(d[key]).strip()
                if tok and not re.fullmatch(rx, tok):
                    raise self.Error(f"token do {name} com formato inválido (cole o token inteiro, sem espaços)")
                self.db.set_setting("github_token" if key == "token" else "gitlab_token", tok)
        if "gitlab_hosts" in d:
            raw = d["gitlab_hosts"]
            raw = ",".join(raw) if isinstance(raw, list) else str(raw)
            hosts = gitlab.parse_hosts(raw)
            if len([x for x in re.split(r"[\s,;]+", raw.strip()) if x]) != len(hosts):
                raise self.Error("host do GitLab inválido (use só o domínio, ex.: gitlab.suaempresa.com)")
            self.db.set_setting("gitlab_hosts", ",".join(hosts))
        if "public_url" in d:
            u = str(d["public_url"]).strip().rstrip("/")
            if u and not re.match(r"^https?://[^\s]+$", u):
                raise self.Error("public_url: use http:// ou https://")
            self.db.set_setting("public_url", u)
        self.db.audit(actor["username"], "github.configurado", "", ",".join(k for k in d if k not in ("token", "gitlab_token")) + (" token" if "token" in d else "") + (" gitlab_token" if "gitlab_token" in d else ""))
        return self.github_settings()

    def github_test(self, actor, d=None) -> dict[str, Any]:
        """Pergunta ao provedor de quem é o token e guarda o resultado; o token salvo não muda, dê certo ou não."""
        self.require(actor, "admin")
        d = d or {}
        name = "gitlab" if d.get("provider") == "gitlab" else "github"
        with self.p.access.credential_checked(actor, name) as check:
            r = self._git_whoami(d)
            check["detail"] = "conectado como " + str(r["login"]) + (f" em {r['host']}" if r.get("host") else "")
        return r

    def _git_whoami(self, d) -> dict[str, Any]:
        if d.get("provider") == "gitlab":
            tok = self.db.setting("gitlab_token")
            if not tok:
                raise self.Error("cadastre o token do GitLab primeiro")
            host = str(d.get("host") or (self.gitlab_hosts() or [gitlab.DEFAULT_HOST])[0]).lower()
            if host not in {gitlab.DEFAULT_HOST, *self.gitlab_hosts()}:
                raise self.Error("host não cadastrado (adicione-o em “hosts do GitLab” antes de testar)")
            st, r, hdr = gitlab.GitLab(tok, host, self.github_transport).whoami()
            if st != 200:
                raise self._git_refused(f"GitLab ({host})", st, r)
            return {"login": r.get("login"), "host": host, "rate_remaining": hdr.get("X-RateLimit-Remaining") or None, "scopes": ""}
        tok = self.db.setting("github_token")
        if not tok:
            raise self.Error("cadastre o token do GitHub primeiro")
        st, r, hdr = GitHub(tok, self.github_transport).whoami()
        if st != 200:
            raise self._git_refused("GitHub", st, r)
        return {"login": r.get("login"), "rate_remaining": hdr.get("X-RateLimit-Remaining"), "scopes": hdr.get("X-OAuth-Scopes", "")}

    def _git_refused(self, who, status, r):
        kind = failure_kind(status)
        said = f": {r.get('message', '')}" if isinstance(r, dict) and r.get("message") else ""
        text = {"network": f"sem conexão com o {who}; o token continua salvo", "provider_down": f"o {who} está fora do ar agora ({status}); o token continua salvo",
                "rate_limited": f"limite de requisições do {who} atingido; tente de novo em alguns minutos"}
        return self.Error(text.get(kind, f"o {who} recusou o token ({status}){said}"), extra={"kind": kind})

    # ------------------------------------------------------------------ status do commit (aparece no PR e no commit)
    def github_report(self, app, dep_id, state, description, sha=None) -> bool:
        sha = sha or (self.db.one("SELECT commit_sha FROM deployments WHERE id=?", (dep_id,)) or {}).get("commit_sha")
        gh = self.github_for(app)
        if not gh or not sha:
            return False
        client, owner, repo = gh
        base = self.db.setting("public_url")
        target = f"{base}/#/apps/{app['id']}/pipelines/{dep_id}" if base else ""
        try:
            st, d, _ = client.set_status(owner, repo, sha, state, target, f"Opsteira #{dep_id}: {description}")
        except Exception as e:  # noqa: BLE001
            st, d = 0, {"message": str(e)}
        if st not in (200, 201):
            self.db.audit("sistema", "github.status.falhou", app["name"], f"{st} {d.get('message', '')}"[:200])
            return False
        return True

    # ------------------------------------------------------------------ porta de qualidade (estágio "ci")
    def github_wait_ci(self, app, sha, log):
        gh = self.github_for(app)
        if not gh:
            return "failure", f"CI obrigatório, mas o {self.git_label(app)} não está configurado (cadastre o token em Integrações, GitHub e GitLab; o repositório precisa ser do GitHub ou GitLab)"
        client, owner, repo = gh
        end = time.time() + self.ci_timeout
        last = ""
        while True:
            state, detail = client.ci_state(owner, repo, sha)
            if detail != last:
                log(f"CI do commit {sha[:7]}: {state} — {detail}")
                last = detail
            if state == "success":
                return "success", detail
            if state == "failure":
                return "failure", detail
            if state == "none":
                log("nenhum CI encontrado para este commit; seguindo (crie um workflow no GitHub Actions ou um .gitlab-ci.yml para ter a porta de qualidade)")
                return "skipped", detail
            if state == "error":
                return "failure", detail
            if time.time() >= end or self.p.stop_flag.is_set():
                return "failure", f"tempo esgotado esperando o CI ({self.ci_timeout // 60} min): {detail}"
            halt.sleep(self.ci_poll)

    # ------------------------------------------------------------------ métricas e saúde do CI por aplicação
    def github_refresh(self, app) -> dict[str, Any] | None:
        gh = self.github_for(app)
        if not gh:
            return None
        client, owner, repo = gh
        runs = client.runs(owner, repo, app["branch"], 20)
        if runs is None:
            data: dict[str, Any] = {"error": f"não foi possível ler o CI do {self.git_label(app)} (token sem permissão ou repositório privado?)", "repo": f"{owner}/{repo}"}
        else:
            done = [r for r in runs if r.get("status") == "completed"]
            ok = [r for r in done if r.get("conclusion") == "success"]
            last = done[0] if done else None
            data = {"provider": client.kind, "repo": f"{owner}/{repo}", "runs": len(done), "success_ratio": round(len(ok) / len(done), 3) if done else None,
                    "last": {"name": last.get("name"), "conclusion": last.get("conclusion"), "url": last.get("html_url"), "sha": (last.get("head_sha") or "")[:7],
                             "at": last.get("updated_at")} if last else None,
                    "running": len([r for r in runs if r.get("status") in ("queued", "in_progress")]), "open_pulls": client.open_pulls(owner, repo)}
        data["updated_at"] = time.time()
        data.setdefault("provider", client.kind)
        if runs:
            try:
                lr = next((r for r in runs if r.get("status") == "completed"), None)
                if lr:
                    self.ci_notify_failure(app, {"id": lr.get("id"), "name": lr.get("name"), "conclusion": lr.get("conclusion"), "sha": (lr.get("head_sha") or "")[:7]})
            except Exception:  # noqa: BLE001
                pass
        self.db.x("INSERT INTO gh_state(app_id,data,updated_at) VALUES(?,?,?) ON CONFLICT(app_id) DO UPDATE SET data=excluded.data, updated_at=excluded.updated_at",
                  (app["id"], json.dumps(data), time.time()))
        failing = bool(data.get("last")) and data["last"]["conclusion"] not in ("success", "skipped", "neutral")
        self.p.monitoring.set_alert(f"github.ci:{app['id']}", failing, "warning", f"CI do {self.git_label(app)} falhando em {app['name']}",
                       f"último workflow “{(data.get('last') or {}).get('name')}” em {app['branch']} terminou com {(data.get('last') or {}).get('conclusion')}")
        return data

    def github_tick(self) -> None:
        for a in self.db.q("SELECT * FROM apps"):
            try:
                self.github_refresh(a)
            except Exception:  # noqa: BLE001
                continue

    def github_overview(self, refresh=False) -> dict[str, Any]:
        rows = []
        for a in self.db.q("SELECT * FROM apps ORDER BY name"):
            row = self.db.one("SELECT data, updated_at FROM gh_state WHERE app_id=?", (a["id"],))
            if refresh or (not row and self.github_for(a)) or (row and time.time() - row["updated_at"] > CACHE_TTL * 4):
                try:
                    data = self.github_refresh(a)
                except Exception:  # noqa: BLE001
                    data = None
            else:
                data = json.loads(row["data"]) if row else None
            info = self.git_info(a)
            rows.append({"app_id": a["id"], "app": a["name"], "repo_url": a["repo_url"], "is_github": bool(info and info["kind"] == "github"),
                         "provider": info["kind"] if info else None, "is_git": bool(info), "has_token": bool(info and self.git_token(info, a)),
                         "require_ci": bool(a["require_ci"]), "state": data})
        return {"settings": self.github_settings(), "apps": rows}

    def github_check_webhook(self, app) -> bool | None:
        """True/False se o webhook do painel está cadastrado no repositório; None se não deu para saber."""
        gh = self.github_for(app)
        base = self.db.setting("public_url")
        if not gh or not base:
            return None
        hooks = gh[0].hooks(gh[1], gh[2])
        if hooks is None:
            return None
        want = f"/api/webhooks/{gh[0].kind}/{app['id']}"
        return any(want in (h.get("config", {}).get("url", "")) and h.get("active") for h in hooks)

    def github_webhook_event(self, app, event, payload) -> dict[str, Any] | None:
        """workflow_run/check_suite (GitHub) e Pipeline Hook (GitLab) concluídos atualizam o estado do CI na hora."""
        if event == "pull_request" and a_enabled(app):
            try:
                self.p.apps.previews_sync(app["id"])
            except Exception:  # noqa: BLE001
                pass
            return {"ok": True, "msg": "previews sincronizados"}
        if event in ("workflow_run", "check_suite", "check_run") and (payload.get("action") == "completed"):
            try:
                self.github_refresh(app)
            except Exception:  # noqa: BLE001
                pass
            return {"ok": True, "msg": "estado do CI atualizado"}
        return None

    def github_prometheus(self) -> dict[str, Any]:
        rows = {"ratio": [], "ok": [], "pulls": []}
        for a in self.db.q("SELECT * FROM apps"):
            r = self.db.one("SELECT data FROM gh_state WHERE app_id=?", (a["id"],))
            if not r:
                continue
            d = json.loads(r["data"])
            lab = {"app": a["name"]}   # mesmos nomes de métrica para GitHub e GitLab (painéis e alertas continuam valendo)
            if d.get("success_ratio") is not None:
                rows["ratio"].append((lab, d["success_ratio"]))
            if d.get("last"):
                rows["ok"].append((lab, 1 if d["last"]["conclusion"] in ("success", "skipped", "neutral") else 0))
            if d.get("open_pulls") is not None:
                rows["pulls"].append((lab, d["open_pulls"]))
        return rows
