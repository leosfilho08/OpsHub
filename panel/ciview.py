"""CI da própria aplicação dentro do painel: execuções do GitHub Actions / GitLab CI, jobs e passo que falhou.

Somente leitura: o painel consulta a API do provedor com o token já cadastrado, nunca roda nem altera workflows.
Segurança: tudo que vem do provedor é limitado, passa pelo removedor de segredos e é mostrado como TEXTO; links só são devolvidos se
forem https do próprio provedor; o id da execução é validado (só dígitos) e a consulta é sempre dentro do repositório da aplicação."""
import base64
import re
import threading
import time
import urllib.parse
from datetime import datetime
from typing import Any

from . import ciflow, diagnose, gitlab, inbox
from .area import Area
from .credentials import failure_kind

RUN_ID = re.compile(r"^\d{1,20}$")
SHA_RX = re.compile(r"^[0-9a-fA-F]{7,40}$")
CACHE_TTL = 12
RUN_TTL, DONE_TTL, FILE_TTL = 3, 15, 24 * 3600     # jobs de uma execução em andamento, já terminada, e arquivo do workflow (não muda no mesmo commit)
CACHE_MAX = 300
LOG_MAX = 200_000               # caracteres do fim do log de um job
WORKFLOW = re.compile(r"^\.github/workflows/[\w. -]+\.ya?ml$")
QUEUED = {"queued", "waiting", "pending", "requested", "created", "preparing", "scheduled", "waiting_for_resource", "waiting_for_callback"}
STATUS_PT = {"queued": "na fila", "running": "rodando", "success": "passou", "failed": "falhou", "cancelled": "cancelado", "skipped": "ignorado"}

# dica pelo nome do job/passo (heurística simples; o log completo continua no link do provedor)
HINTS = [
    (re.compile(r"\b(test|tests|pytest|jest|unit|spec)\b", re.I), "Os testes da aplicação falharam: rode-os localmente com o mesmo comando e corrija antes de publicar."),
    (re.compile(r"\b(lint|eslint|flake8|ruff|format|prettier)\b", re.I), "Falha de estilo/lint: rode o linter localmente e aplique a correção automática, se houver."),
    (re.compile(r"\b(build|compile|tsc|webpack|vite)\b", re.I), "O build quebrou: confira dependências (lockfile), versão do Node/Python e variáveis exigidas na compilação."),
    (re.compile(r"\b(docker|image|container)\b", re.I), "Falha ao construir a imagem: revise o Dockerfile (versão da imagem base, COPY, comandos RUN)."),
    (re.compile(r"\b(codeql|security|trivy|audit|snyk|scan)\b", re.I), "A verificação de segurança encontrou algo: abra o relatório no provedor e atualize a dependência apontada."),
    (re.compile(r"\b(deploy|release|publish)\b", re.I), "Falha ao publicar pelo próprio CI: lembre que a Opsteira também faz deploy; se ambos publicam, desative um deles."),
    (re.compile(r"\b(install|npm ci|pip|dependenc)", re.I), "Falha ao instalar dependências: confira o lockfile, a rede e se algum pacote foi removido."),
]


def _ts(s):
    try:
        return datetime.fromisoformat(str(s).replace("Z", "+00:00")).timestamp()
    except (ValueError, TypeError):
        return None


def _clean(t, n=120):
    return diagnose.redact(re.sub(r"[\r\n\t]+", " ", str(t or ""))).strip()[:n]


def _url_ok(url, hosts) -> str:
    try:
        u = urllib.parse.urlparse(str(url or ""))
    except ValueError:
        return ""
    return str(url)[:400] if u.scheme == "https" and u.hostname in hosts else ""


def _status(status, concl) -> str:
    if status in QUEUED:
        return "queued"
    if status in ("in_progress", "running", "canceling"):
        return "running"
    c = concl or status
    if c in ("success", "passed"):
        return "success"
    if c in ("cancelled", "canceled"):
        return "cancelled"
    if c in ("skipped", "neutral", "stale", "manual"):
        return "skipped"
    return "failed"


def hint_for(*names):
    for n in names:
        for rx, text in HINTS:
            if rx.search(n or ""):
                return text
    return ""


NO_PROVIDER = "O repositório desta aplicação não é do GitHub nem do GitLab."


def worked(jobs) -> int | None:
    """Segundos em que havia job rodando. Fica de fora a espera entre eles, que pode durar dias (ex.: um job manual)."""
    if any(j["status"] in ("queued", "running", "pending") for j in jobs):
        return None
    total, end = 0, 0
    for a, b in sorted((j["started_at"], j["finished_at"]) for j in jobs if j.get("started_at") and j.get("finished_at")):
        total, end = total + max(0, b - max(a, end)), max(end, b)
    return int(total) or None


_CACHE_LOCK = threading.Lock()


class CiViewMixin(Area):
    _ci_cache = None

    def _ci_client(self, app):
        gh = self.github_for(app)
        if not gh:
            info = self.git_info(app)
            if not info:
                other = gitlab.split_url(app["repo_url"])
                if not other:
                    return None, NO_PROVIDER
                return None, (f"O painel não conhece o servidor {other[0]}. Se for um GitLab próprio, um administrador cadastra este endereço em Integrações, GitHub e GitLab. "
                              "De outros servidores o painel publica, mas não mostra o CI.")
            if info["kind"] == "gitlab" and not gitlab.host_trusts_global_token(info["host"], self.gitlab_hosts()):
                return None, f"O endereço {info['host']} ainda não está cadastrado. Preencha “GitLab próprio” e o token em Integrações, GitHub e GitLab para ver o CI aqui."
            if app.get("git_account") == -1:
                return None, f"Para ver o CI aqui, preencha o token do {self.git_label(app)} em Configurar, nesta aplicação."
            return None, f"Cadastre o token do {self.git_label(app)} (Integrações, GitHub e GitLab) para ver o CI da aplicação aqui."
        return gh, ""

    def _ci_refused(self, app, client, answer):
        """Por que o provedor não entregou o CI, em uma frase que diz o que fazer."""
        st, d, hdr = answer
        who = "GitHub" if client.kind == "github" else "GitLab"
        said = str(d.get("message") or "") if isinstance(d, dict) else ""
        left = {str(k).lower(): str(v) for k, v in (hdr or {}).items()}.get("x-ratelimit-remaining")
        kind = "rate_limited" if st == 403 and (left == "0" or "rate limit" in said.lower()) else failure_kind(st)
        shared = self.db.setting(f"{client.kind}_token") == client.token
        where = "em Integrações, GitHub e GitLab" if shared else "do Git na aba Configurar desta aplicação"
        reads = "Actions e Contents" if client.kind == "github" else "read_api"
        text = {"network": f"O painel não conseguiu se conectar ao {who}. Confira a internet do servidor. O token continua salvo.",
                "provider_down": f"O {who} está fora do ar agora (erro {st}). O token continua salvo; tente de novo em alguns minutos.",
                "rate_limited": f"O limite de consultas do {who} acabou por enquanto. Ele volta sozinho em alguns minutos."}.get(kind)
        if not text:
            text = {401: f"O {who} recusou o token: ele venceu, foi apagado ou está incompleto. Troque o token {where}.",
                    403: f"O token do {who} não tem permissão para ler o CI. Dê a ele leitura de {reads}, ou troque o token {where}.",
                    404: f"O {who} não achou este repositório. Confira o endereço, e se o token enxerga o repositório, quando ele é privado."}.get(
                        st, f"O {who} não entregou o CI agora (resposta {st}). Tente de novo em alguns minutos.")
        return self.Error(text, 502, extra={"kind": kind})

    def _ci_hosts(self, app, client):
        return ("github.com",) if client.kind == "github" else (client.host,)

    # ------------------------------------------------------------------ lista de execuções
    def ci_runs(self, app_id, sha="") -> dict[str, Any]:
        app = self.p.apps.get_app(app_id)
        if sha and not SHA_RX.match(sha):
            raise self.Error("commit inválido")
        gh, why = self._ci_client(app)
        if not gh:
            return {"available": False, "reason": why, "runs": []}
        client, owner, repo = gh
        hosts = self._ci_hosts(app, client)
        try:
            runs = self._ci_cached(("runs", app_id, app["branch"]), lambda _: CACHE_TTL, lambda: self._ci_fetch(app, client, owner, repo, hosts))
            if sha:
                runs = [r for r in runs if r["sha"] and sha.lower().startswith(r["sha"].lower()[:7])]
                if not runs and len(sha) == 40:         # commit antigo: já saiu das 20 execuções mais recentes
                    runs = self._ci_cached(("runs", app_id, sha), lambda _: CACHE_TTL, lambda: self._ci_fetch(app, client, owner, repo, hosts, sha))
        except self.Error as e:
            return {"available": False, "provider": client.kind, "reason": str(e), "runs": []}
        return {"available": True, "provider": client.kind, "repo": f"{owner}/{repo}", "branch": app["branch"], "runs": runs,
                "running": sum(1 for r in runs if r["status"] in ("queued", "running"))}

    def _ci_cached(self, key, ttl, make):
        """Resposta do provedor guardada por `ttl(valor)` segundos. Falha (None) não é guardada."""
        with _CACHE_LOCK:
            if self._ci_cache is None:
                self._ci_cache = {}
            hit = self._ci_cache.get(key)
        if hit and time.time() < hit[0]:
            return hit[1]
        val = make()
        if val is not None:
            with _CACHE_LOCK:
                if len(self._ci_cache) >= CACHE_MAX:
                    now = time.time()
                    self._ci_cache = {k: v for k, v in self._ci_cache.items() if v[0] > now} if any(v[0] <= now for v in self._ci_cache.values()) else {}
                self._ci_cache[key] = (time.time() + ttl(val), val)
        return val

    def _ci_fetch(self, app, client, owner, repo, hosts, sha="") -> list[Any]:
        branch = app["branch"]
        if client.kind == "github":
            st, d, hdr = client.request("GET", f"/repos/{owner}/{repo}/actions/runs?{'head_sha=' + sha if sha else 'branch=' + urllib.parse.quote(branch, safe='')}&per_page=20")
            if st != 200 or not isinstance(d, dict):
                raise self._ci_refused(app, client, (st, d, hdr))
            out = []
            for r in d.get("workflow_runs", [])[:20]:
                start, upd = _ts(r.get("run_started_at") or r.get("created_at")), _ts(r.get("updated_at"))
                st_ = _status(r.get("status"), r.get("conclusion"))
                out.append({"id": str(r.get("id")), "name": _clean(r.get("name") or r.get("display_title")), "status": st_, "sha": str(r.get("head_sha") or "")[:7],
                            "branch": _clean(r.get("head_branch"), 60), "event": _clean(r.get("event"), 30), "title": _clean((r.get("display_title") or "")),
                            "started_at": start, "duration_s": int(upd - start) if (start and upd and st_ not in ("queued", "running")) else None,
                            "attempt": r.get("run_attempt") or 1, "url": _url_ok(r.get("html_url"), hosts)})
            return out
        pid = client.pid(owner, repo)
        st, d, hdr = client.request("GET", f"/projects/{pid}/pipelines?{'sha=' + sha if sha else 'ref=' + urllib.parse.quote(branch, safe='')}&per_page=20")
        if st != 200 or not isinstance(d, list):
            raise self._ci_refused(app, client, (st, d, hdr))
        out = []
        for p in d[:20]:
            if p.get("source") == "external":
                continue
            out.append({"id": str(p.get("id")), "name": f"pipeline #{p.get('iid') or p.get('id')}", "status": _status(p.get("status"), None), "sha": str(p.get("sha") or "")[:7], "branch": _clean(p.get("ref"), 60),
                        "event": _clean(p.get("source"), 30), "title": "", "started_at": _ts(p.get("created_at")), "duration_s": None,      # a lista do GitLab não traz o tempo; ele sai dos jobs, em ci_run
                        "attempt": 1, "url": _url_ok(p.get("web_url"), hosts)})
        return out

    # ------------------------------------------------------------------ jobs de uma execução
    def ci_run(self, app_id, run_id):
        if not RUN_ID.match(str(run_id)):
            raise self.Error("execução inválida")
        app = self.p.apps.get_app(app_id)
        gh, why = self._ci_client(app)
        if not gh:
            raise self.Error(why, 409)
        client, owner, repo = gh
        hosts = self._ci_hosts(app, client)
        fetch = self._ci_github_run if client.kind == "github" else self._ci_gitlab_run
        return self._ci_cached(("run", app_id, str(run_id)), lambda r: RUN_TTL if any(j["status"] in ("queued", "running", "pending") for j in r["jobs"]) else DONE_TTL,
                               lambda: self._ci_summary(fetch(app, client, owner, repo, str(run_id), hosts)))

    def _ci_list(self, app, client, answer, field=None):
        st, d, _ = answer
        if st == 404:
            raise self.Error("execução não encontrada neste repositório", 404)
        if st != 200 or not isinstance(d, dict if field else list):
            raise self._ci_refused(app, client, answer)
        return (d.get(field) or [] if field else d)[:ciflow.MAX_JOBS]      # type: ignore[union-attr]

    def _ci_github_run(self, app, client, owner, repo, run_id, hosts):
        jobs = []
        for j in self._ci_list(app, client, client.request("GET", f"/repos/{owner}/{repo}/actions/runs/{run_id}/jobs?per_page=100"), "jobs"):
            s, e = _ts(j.get("started_at")), _ts(j.get("completed_at"))
            state = _status(j.get("status"), j.get("conclusion"))
            jobs.append({"id": str(j.get("id") or ""), "name": _clean(j.get("name")), "group": "", "status": state, "duration_s": int(e - s) if s and e else None,
                         "started_at": s if state != "queued" else None, "finished_at": e, "url": _url_ok(j.get("html_url"), hosts), "allow_failure": False,
                         "steps": [{"n": x.get("number"), "name": _clean(x.get("name")), "status": _status(x.get("status"), x.get("conclusion")),
                                    "started_at": _ts(x.get("started_at")), "finished_at": _ts(x.get("completed_at"))} for x in (j.get("steps") or [])[:60]]})
        spec, finished = self._ci_workflow(client, owner, repo, run_id)
        return ciflow.arrange_github(jobs, spec, finished)

    def _ci_workflow(self, client, owner, repo, run_id):
        """(jobs do arquivo do workflow, a execução já terminou?). Sem acesso ao arquivo devolve ({}, …) e a tela avisa que não conhece a ordem."""
        st, run, _ = client.request("GET", f"/repos/{owner}/{repo}/actions/runs/{run_id}")
        if st != 200 or not isinstance(run, dict):
            return {}, True
        finished = run.get("status") == "completed"
        path, sha = str(run.get("path") or "").split("@")[0], str(run.get("head_sha") or "")
        if not WORKFLOW.match(path) or not SHA_RX.match(sha):       # ex.: análise automática do próprio GitHub, que não tem arquivo no repositório
            return {}, finished

        def read() -> dict[Any, Any] | None:
            code, d, _ = client.request("GET", f"/repos/{owner}/{repo}/contents/{urllib.parse.quote(path)}?ref={sha}")
            if code != 200 or not isinstance(d, dict):
                return None
            try:
                text = base64.b64decode(d.get("content") or "").decode("utf-8", "replace")
            except ValueError:
                return None
            return {_clean(k): {"name": _clean(j["name"]), "needs": [_clean(n) for n in j["needs"]]} for k, j in ciflow.workflow_jobs(text).items()}
        return self._ci_cached(("workflow", owner, repo, path, sha), lambda _: FILE_TTL, read) or {}, finished

    def _ci_gitlab_run(self, app, client, owner, repo, run_id, hosts):
        base = f"/projects/{client.pid(owner, repo)}/pipelines/{run_id}"
        rows = self._ci_list(app, client, client.request("GET", f"{base}/jobs?per_page=100"))
        st, bridges, _ = client.request("GET", f"{base}/bridges?per_page=100")        # jobs que disparam outra pipeline
        rows = [(j, True) for j in rows] + [(j, False) for j in (bridges if st == 200 and isinstance(bridges, list) else [])]
        jobs = []
        for j, has_log in rows[:ciflow.MAX_JOBS]:
            state = _status(j.get("status"), None)
            jobs.append({"id": str(j.get("id") or ""), "name": _clean(j.get("name")), "group": _clean(j.get("stage"), 40), "status": state, "duration_s": int(j["duration"]) if j.get("duration") else None,
                         "started_at": _ts(j.get("started_at")), "finished_at": _ts(j.get("finished_at")), "url": _url_ok(j.get("web_url"), hosts), "allow_failure": bool(j.get("allow_failure")),
                         "steps": [], "reason": _clean(j.get("failure_reason"), 60), "has_log": has_log})
        stages, needs = client.graph(owner, repo, run_id)
        return ciflow.arrange_gitlab(jobs, [_clean(s, 40) for s in stages], {_clean(k): [_clean(n) for n in v] for k, v in needs.items()})

    @staticmethod
    def _ci_summary(flow) -> dict[str, Any]:
        jobs = flow["jobs"]
        bad = [j for j in jobs if j["status"] == "failed" and not j["allow_failure"]]
        first = bad[0] if bad else None
        step = next((s for s in (first or {}).get("steps", []) if s["status"] == "failed"), None)
        summary = ""
        if first:
            summary = f"Falhou no job «{first['name']}»" + (f", passo «{step['name']}»" if step else "") + (f" ({first['reason']})" if first.get("reason") else "")
        return {**flow, "duration_s": worked(jobs), "failed_job": first["name"] if first else "", "failed_step": step["name"] if step else "", "summary": summary,
                "hint": hint_for(step["name"] if step else "", first["name"] if first else "") if first else "", "log_url": first["url"] if first else ""}

    # ------------------------------------------------------------------ log de um job
    def ci_job_log(self, app_id, job_id) -> dict[str, Any]:
        if not RUN_ID.match(str(job_id)):
            raise self.Error("job inválido")
        app = self.p.apps.get_app(app_id)
        gh, why = self._ci_client(app)
        if not gh:
            raise self.Error(why, 409)
        client, owner, repo = gh
        label = self.git_label(app)
        st, text = client.job_log(owner, repo, job_id)
        if st == 200:
            text = diagnose.redact(ciflow.clean_log(text))
            return {"available": True, "log": text[-LOG_MAX:], "truncated": len(text) > LOG_MAX, "reason": ""}
        reason = {404: f"O {label} só entrega o log depois que o job termina." if client.kind == "github" else "Este job ainda não tem log.",
                  410: f"O {label} já apagou este log, por ser antigo.", 401: f"O {label} recusou o token.",
                  403: f"O token não tem permissão para ler o log no {label}."}.get(st, f"O {label} não entregou o log agora. Tente de novo em instantes.")
        return {"available": False, "log": "", "truncated": False, "reason": reason}

    # ------------------------------------------------------------------ aviso quando o CI da aplicação quebra
    def ci_notify_failure(self, app, last) -> None:
        """Chamado pelo refresh do estado do CI com a última execução concluída. Avisa uma vez por execução; nunca avisa o passado ao ligar."""
        if not last or not last.get("id"):
            return
        key, rid = f"ci_last_{app['id']}", str(last["id"])
        prev = self.db.setting(key)
        if prev == rid:
            return
        self.db.set_setting(key, rid)
        about = f"ci:{app['id']}"
        inbox.settle(self.db, about)
        if prev and last.get("conclusion") == "failure":
            inbox.record(self.db, "ci.failed", f"CI de {app['name']} falhou", f"Execução «{last.get('name') or rid}» no commit {last.get('sha') or ''}. Abra a aba Publicações da aplicação para ver o job que falhou.",
                         f"#/apps/{app['id']}", "warning", app["id"], about=about)
