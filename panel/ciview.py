"""CI da própria aplicação dentro do painel: execuções do GitHub Actions / GitLab CI, jobs e passo que falhou.

Somente leitura: o painel consulta a API do provedor com o token já cadastrado, nunca roda nem altera workflows.
Segurança: tudo que vem do provedor é limitado, passa pelo removedor de segredos e é mostrado como TEXTO; links só são devolvidos se
forem https do próprio provedor; o id da execução é validado (só dígitos) e a consulta é sempre dentro do repositório da aplicação."""
import re
import threading
import time
import urllib.parse
from datetime import datetime

from . import diagnose, inbox

RUN_ID = re.compile(r"^\d{1,20}$")
SHA_RX = re.compile(r"^[0-9a-fA-F]{7,40}$")
CACHE_TTL = 12
STATUS_PT = {"queued": "na fila", "running": "rodando", "success": "passou", "failed": "falhou", "cancelled": "cancelado", "skipped": "ignorado"}

# dica pelo nome do job/passo (heurística simples; o log completo continua no link do provedor)
HINTS = [
    (re.compile(r"\b(test|tests|pytest|jest|unit|spec)\b", re.I), "Os testes da aplicação falharam: rode-os localmente com o mesmo comando e corrija antes de publicar."),
    (re.compile(r"\b(lint|eslint|flake8|ruff|format|prettier)\b", re.I), "Falha de estilo/lint: rode o linter localmente e aplique a correção automática, se houver."),
    (re.compile(r"\b(build|compile|tsc|webpack|vite)\b", re.I), "O build quebrou: confira dependências (lockfile), versão do Node/Python e variáveis exigidas na compilação."),
    (re.compile(r"\b(docker|image|container)\b", re.I), "Falha ao construir a imagem: revise o Dockerfile (versão da imagem base, COPY, comandos RUN)."),
    (re.compile(r"\b(codeql|security|trivy|audit|snyk|scan)\b", re.I), "A verificação de segurança encontrou algo: abra o relatório no provedor e atualize a dependência apontada."),
    (re.compile(r"\b(deploy|release|publish)\b", re.I), "Falha ao publicar pelo próprio CI: lembre que o OpsHub também faz deploy; se ambos publicam, desative um deles."),
    (re.compile(r"\b(install|npm ci|pip|dependenc)", re.I), "Falha ao instalar dependências: confira o lockfile, a rede e se algum pacote foi removido."),
]


def _ts(s):
    try:
        return datetime.fromisoformat(str(s).replace("Z", "+00:00")).timestamp()
    except (ValueError, TypeError):
        return None


def _clean(t, n=120):
    return diagnose.redact(re.sub(r"[\r\n\t]+", " ", str(t or ""))).strip()[:n]


def _url_ok(url, hosts):
    try:
        u = urllib.parse.urlparse(str(url or ""))
    except ValueError:
        return ""
    return str(url)[:400] if u.scheme == "https" and u.hostname in hosts else ""


def _status(status, concl):
    if status == "queued" or status == "waiting" or status == "pending":
        return "queued"
    if status in ("in_progress", "running"):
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


class CiViewMixin:
    _ci_cache = None

    def _ci_client(self, app):
        gh = self.github_for(app)
        if not gh:
            info = self.git_info(app)
            if not info:
                return None, "O repositório desta aplicação não é do GitHub nem do GitLab."
            return None, f"Cadastre o token do {self.git_label(app)} (menu GitHub e GitLab) para ver o CI da aplicação aqui."
        return gh, ""

    def _ci_hosts(self, app, client):
        return ("github.com",) if client.kind == "github" else (client.host,)

    # ------------------------------------------------------------------ lista de execuções
    def ci_runs(self, app_id, sha=""):
        app = self.get_app(app_id)
        if sha and not SHA_RX.match(sha):
            raise self.Error("commit inválido")
        gh, why = self._ci_client(app)
        if not gh:
            return {"available": False, "reason": why, "runs": []}
        client, owner, repo = gh
        key = (app_id, app["branch"])
        if self._ci_cache is None:
            self._ci_cache = {}
            self._ci_lock = threading.Lock()
        with self._ci_lock:
            hit = self._ci_cache.get(key)
        if hit and time.time() - hit[0] < CACHE_TTL:
            runs = hit[1]
        else:
            runs = self._ci_fetch(client, owner, repo, app["branch"], self._ci_hosts(app, client))
            if runs is not None:
                with self._ci_lock:
                    self._ci_cache[key] = (time.time(), runs)
        if runs is None:
            return {"available": False, "reason": f"Não foi possível ler o CI do {self.git_label(app)} (token sem permissão de leitura do Actions/Pipelines ou repositório inacessível).", "runs": []}
        if sha:
            runs = [r for r in runs if r["sha"] and sha.lower().startswith(r["sha"].lower()[:7])]
        return {"available": True, "provider": client.kind, "repo": f"{owner}/{repo}", "branch": app["branch"], "runs": runs,
                "running": sum(1 for r in runs if r["status"] in ("queued", "running"))}

    def _ci_fetch(self, client, owner, repo, branch, hosts):
        if client.kind == "github":
            st, d, _ = client.request("GET", f"/repos/{owner}/{repo}/actions/runs?branch={urllib.parse.quote(branch, safe='')}&per_page=20")
            if st != 200 or not isinstance(d, dict):
                return None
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
        st, d, _ = client.request("GET", f"/projects/{pid}/pipelines?ref={urllib.parse.quote(branch, safe='')}&per_page=20")
        if st != 200 or not isinstance(d, list):
            return None
        out = []
        for p in d[:20]:
            if p.get("source") == "external":
                continue
            start, upd = _ts(p.get("created_at")), _ts(p.get("updated_at"))
            st_ = _status(p.get("status"), None)
            out.append({"id": str(p.get("id")), "name": f"pipeline #{p.get('iid') or p.get('id')}", "status": st_, "sha": str(p.get("sha") or "")[:7], "branch": _clean(p.get("ref"), 60),
                        "event": _clean(p.get("source"), 30), "title": "", "started_at": start, "duration_s": int(upd - start) if (start and upd and st_ not in ("queued", "running")) else None,
                        "attempt": 1, "url": _url_ok(p.get("web_url"), hosts)})
        return out

    # ------------------------------------------------------------------ jobs de uma execução
    def ci_run(self, app_id, run_id):
        if not RUN_ID.match(str(run_id)):
            raise self.Error("execução inválida")
        app = self.get_app(app_id)
        gh, why = self._ci_client(app)
        if not gh:
            raise self.Error(why, 409)
        client, owner, repo = gh
        hosts = self._ci_hosts(app, client)
        jobs = []
        if client.kind == "github":
            st, d, _ = client.request("GET", f"/repos/{owner}/{repo}/actions/runs/{run_id}/jobs?per_page=100")
            if st == 404:
                raise self.Error("execução não encontrada neste repositório", 404)
            if st != 200 or not isinstance(d, dict):
                raise self.Error("não foi possível ler os jobs do CI (confira a permissão do token)", 502)
            for j in d.get("jobs", [])[:60]:
                s, e = _ts(j.get("started_at")), _ts(j.get("completed_at"))
                jobs.append({"name": _clean(j.get("name")), "group": "", "status": _status(j.get("status"), j.get("conclusion")), "duration_s": int(e - s) if s and e else None,
                             "url": _url_ok(j.get("html_url"), hosts), "allow_failure": False,
                             "steps": [{"n": x.get("number"), "name": _clean(x.get("name")), "status": _status(x.get("status"), x.get("conclusion"))} for x in (j.get("steps") or [])[:60]]})
        else:
            st, d, _ = client.request("GET", f"/projects/{client.pid(owner, repo)}/pipelines/{run_id}/jobs?per_page=100")
            if st == 404:
                raise self.Error("execução não encontrada neste repositório", 404)
            if st != 200 or not isinstance(d, list):
                raise self.Error("não foi possível ler os jobs do CI (confira a permissão do token)", 502)
            for j in d[:60]:
                jobs.append({"name": _clean(j.get("name")), "group": _clean(j.get("stage"), 40), "status": _status(j.get("status"), None), "duration_s": int(j["duration"]) if j.get("duration") else None,
                             "url": _url_ok(j.get("web_url"), hosts), "allow_failure": bool(j.get("allow_failure")), "steps": [], "reason": _clean(j.get("failure_reason"), 60)})
        bad = [j for j in jobs if j["status"] == "failed" and not j["allow_failure"]]
        first = bad[0] if bad else None
        step = next((s for s in (first or {}).get("steps", []) if s["status"] == "failed"), None)
        summary = ""
        if first:
            summary = f"Falhou no job «{first['name']}»" + (f", passo «{step['name']}»" if step else "") + (f" ({first['reason']})" if first.get("reason") else "")
        return {"jobs": jobs, "failed_job": first["name"] if first else "", "failed_step": step["name"] if step else "", "summary": summary,
                "hint": hint_for(step["name"] if step else "", first["name"] if first else "") if first else "", "log_url": first["url"] if first else ""}

    # ------------------------------------------------------------------ aviso quando o CI da aplicação quebra
    def ci_notify_failure(self, app, last):
        """Chamado pelo refresh do estado do CI com a última execução concluída. Avisa uma vez por execução; nunca avisa o passado ao ligar."""
        if not last or not last.get("id"):
            return
        key, rid = f"ci_last_{app['id']}", str(last["id"])
        prev = self.db.setting(key)
        if prev == rid:
            return
        self.db.set_setting(key, rid)
        if prev and last.get("conclusion") == "failure":
            inbox.record(self.db, "ci.failed", f"CI de {app['name']} falhou", f"Execução «{last.get('name') or rid}» no commit {last.get('sha') or ''}. Abra a aba Pipelines da aplicação para ver o job que falhou.",
                         f"#/apps/{app['id']}", "warning", app["id"])
