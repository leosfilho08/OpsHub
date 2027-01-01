"""Integração com o GitLab (gitlab.com e GitLab self-managed): mesma interface do cliente do GitHub.

O cliente devolve as respostas já normalizadas no formato que o resto do painel conhece (PR = MR, workflow run = pipeline),
então pipeline, previews e métricas funcionam igual para os dois provedores. O transporte é injetável (testes sem rede).
Regra de segurança: o token global do GitLab só é enviado para gitlab.com ou para os hosts cadastrados pelo administrador.
"""
import json
import re
import urllib.parse
from typing import Any

from .github import CONTEXT, OWN_CONTEXTS, urllib_transport
from .words import count

DEFAULT_HOST = "gitlab.com"
HOST_RE = re.compile(r"^[a-z0-9]([a-z0-9.-]{0,251}[a-z0-9])?(:\d{1,5})?$")
PATH_PART = re.compile(r"^[\w.-]+$")


def parse_hosts(text: str) -> list[Any]:
    """'gitlab.empresa.com, git.exemplo.org' -> lista de hosts válidos (minúsculos, sem duplicar)."""
    out = []
    for h in re.split(r"[\s,;]+", (text or "").strip().lower()):
        h = re.sub(r"^https?://", "", h).strip("/")
        if h and HOST_RE.match(h) and h not in out:
            out.append(h)
    return out


def split_url(url: str) -> tuple[Any, Any] | None:
    """Endereço de repositório em (host, caminho), de qualquer servidor Git. Pasta local -> None."""
    url = (url or "").strip()
    m = (re.match(r"^https?://(?:[^/@]+@)?([^/:@]+(?::\d+)?)/(.+?)/?$", url)
         or re.match(r"^ssh://(?:[^@/]+@)?([^/:@]+)(?::\d+)?/(.+?)/?$", url)
         or re.match(r"^(?:[\w.-]+@)([^/:@]+):(.+?)/?$", url))
    return (m.group(1).lower(), m.group(2)) if m else None


def parse_repo(url: str, hosts=()) -> tuple[Any, str, Any] | None:
    """https://gitlab.com/grupo/sub/projeto(.git) | git@host:grupo/projeto.git -> (host, 'grupo/sub', 'projeto').
    Reconhece gitlab.com, os hosts cadastrados e qualquer host que comece com 'gitlab.'. Outro host -> None."""
    found = split_url(url)
    if not found:
        return None
    host, path = found
    known = {DEFAULT_HOST, *hosts}
    if host not in known and not host.split(":")[0].startswith("gitlab."):
        return None
    path = re.sub(r"\.git$", "", path)
    parts = path.split("/")
    if len(parts) < 2 or any(not PATH_PART.match(p) or p in (".", "..") for p in parts) or "/-/" in f"/{path}/":
        return None
    return host, "/".join(parts[:-1]), parts[-1]


def host_trusts_global_token(host: str, hosts=()) -> bool:
    return host in {DEFAULT_HOST, *hosts}


_STATE = {"success": "success", "pending": "running", "failure": "failed", "error": "failed"}
_PENDING = {"created", "pending", "running", "waiting_for_resource", "preparing", "scheduled"}


class GitLab:
    kind = "gitlab"

    def __init__(self, token, host=DEFAULT_HOST, transport=None) -> None:
        self.token, self.host, self.transport = token, host, transport or urllib_transport

    def request(self, method, path, payload=None) -> tuple[Any, Any, Any]:
        headers = {"Accept": "application/json", "User-Agent": "opsteira-panel", "PRIVATE-TOKEN": self.token}
        body = None
        if payload is not None:
            body = json.dumps(payload).encode()
            headers["Content-Type"] = "application/json"
        status, text, hdr = self.transport(method, self._url("/v4" + path), headers, body)
        try:
            data = json.loads(text) if text else {}
        except ValueError:
            data = {"message": text[:200]}
        if isinstance(data, dict) and "message" in data and not isinstance(data["message"], str):
            data["message"] = json.dumps(data["message"])[:200]
        return status, data, hdr

    @staticmethod
    def pid(owner, repo) -> str:
        return urllib.parse.quote(f"{owner}/{repo}", safe="")

    def whoami(self) -> tuple[Any, Any, dict[str, Any]]:
        st, d, hdr = self.request("GET", "/user")
        if st == 200 and isinstance(d, dict):
            d = {**d, "login": d.get("username")}
        return st, d, {"X-RateLimit-Remaining": hdr.get("RateLimit-Remaining", ""), "X-OAuth-Scopes": ""}

    def set_status(self, owner, repo, sha, state, target_url="", description="") -> tuple[Any, Any, Any]:
        payload = {"state": _STATE.get(state, "failed"), "name": CONTEXT, "description": description[:140]}
        if target_url:
            payload["target_url"] = target_url
        return self.request("POST", f"/projects/{self.pid(owner, repo)}/statuses/{sha}", payload)

    def ci_state(self, owner, repo, sha) -> tuple[str, str]:
        """success | failure | pending | none | error, ignorando o status do próprio painel e jobs com allow_failure."""
        st, d, _ = self.request("GET", f"/projects/{self.pid(owner, repo)}/repository/commits/{sha}/statuses?per_page=100")
        if st == 404:
            return "none", "nenhum pipeline ou status de CI neste commit"
        if st != 200 or not isinstance(d, list):
            return "error", f"GitLab respondeu {st}: {(d or {}).get('message', 'sem resposta') if isinstance(d, dict) else 'resposta inesperada'}"
        items = [s for s in d if s.get("name") not in OWN_CONTEXTS]
        if not items:
            return "none", "nenhum pipeline ou status de CI neste commit"
        bad = [s["name"] for s in items if s.get("status") in ("failed", "canceled") and not s.get("allow_failure")]
        if bad:
            return "failure", "CI falhou: " + ", ".join(sorted(set(bad))[:5])
        pending = [s["name"] for s in items if s.get("status") in _PENDING]
        if pending:
            return "pending", "aguardando: " + ", ".join(sorted(set(pending))[:5])
        return "success", count(len(items), "verificação do CI aprovada", "verificações do CI aprovadas")

    def runs(self, owner, repo, branch, n=20) -> list[Any] | None:
        st, d, _ = self.request("GET", f"/projects/{self.pid(owner, repo)}/pipelines?ref={urllib.parse.quote(branch, safe='')}&per_page={n}")
        if st != 200 or not isinstance(d, list):
            return None
        out = []
        for p in d:
            if p.get("source") == "external":     # status postado pelo próprio painel, não é CI do projeto
                continue
            s = p.get("status")
            if s in ("success", "failed", "canceled", "skipped"):
                status, concl = "completed", {"success": "success", "failed": "failure", "canceled": "cancelled", "skipped": "skipped"}[s]
            elif s == "running":
                status, concl = "in_progress", None
            elif s in _PENDING:
                status, concl = "queued", None
            else:                                 # manual etc.: não conta como execução concluída
                continue
            out.append({"id": p.get("id"), "name": f"pipeline #{p.get('iid') or p.get('id')}", "status": status, "conclusion": concl, "html_url": p.get("web_url"),
                        "head_sha": p.get("sha"), "updated_at": p.get("updated_at")})
        return out

    def _url(self, path) -> str:
        return f"{'http' if self.host.startswith(('localhost', '127.')) else 'https'}://{self.host}/api{path}"

    def job_log(self, owner, repo, job_id) -> tuple[Any, Any]:
        """(código, texto) do log de um job; também funciona com o job rodando."""
        st, text, _ = self.transport("GET", self._url(f"/v4/projects/{self.pid(owner, repo)}/jobs/{job_id}/trace"),
                                     {"User-Agent": "opsteira-panel", "PRIVATE-TOKEN": self.token}, None)
        return st, text

    def graph(self, owner, repo, run_id) -> tuple[list[Any], dict[Any, Any]]:
        """(estágios na ordem, {job: [jobs de que depende]}). A API REST não traz isso; sem o GraphQL devolve ([], {})."""
        query = """query($path: ID!, $id: CiPipelineID!) { project(fullPath: $path) { pipeline(id: $id) {
          stages { nodes { name } } jobs(first: 100) { nodes { name needs { nodes { name } } } } } } }"""
        body = json.dumps({"query": query, "variables": {"path": f"{owner}/{repo}", "id": f"gid://gitlab/Ci::Pipeline/{run_id}"}}).encode()
        st, text, _ = self.transport("POST", self._url("/graphql"), {"Accept": "application/json", "Content-Type": "application/json", "User-Agent": "opsteira-panel", "PRIVATE-TOKEN": self.token}, body)
        try:
            pipe = json.loads(text)["data"]["project"]["pipeline"] if st == 200 else {}
            return ([s["name"] for s in pipe["stages"]["nodes"]],
                    {j["name"]: [n["name"] for n in j["needs"]["nodes"]] for j in pipe["jobs"]["nodes"] if j["needs"]["nodes"]})
        except (ValueError, KeyError, TypeError):
            return [], {}

    def _mrs(self, owner, repo):
        st, d, _ = self.request("GET", f"/projects/{self.pid(owner, repo)}/merge_requests?state=opened&per_page=100")
        return d if st == 200 and isinstance(d, list) else None

    def open_pulls(self, owner, repo) -> int | None:
        d = self._mrs(owner, repo)
        return len(d) if d is not None else None

    def list_pulls(self, owner, repo) -> list[Any] | None:
        """Merge requests abertos no formato de PR do GitHub (fork = projeto de origem diferente do destino)."""
        d = self._mrs(owner, repo)
        if d is None:
            return None
        out = []
        for m in d:
            same = m.get("source_project_id") == m.get("target_project_id") and m.get("source_project_id") is not None
            out.append({"number": m.get("iid"), "title": m.get("title", ""),
                        "head": {"ref": m.get("source_branch", ""), "sha": m.get("sha") or "", "repo": {"full_name": f"project:{m.get('source_project_id')}"}},
                        "base": {"ref": m.get("target_branch", ""), "repo": {"full_name": f"project:{m.get('target_project_id') if not same else m.get('source_project_id')}"}}})
        return out

    def comment(self, owner, repo, number, text):
        st, d, _ = self.request("POST", f"/projects/{self.pid(owner, repo)}/merge_requests/{int(number)}/notes", {"body": text})
        return d.get("id") if st in (200, 201) and isinstance(d, dict) else None

    def edit_comment(self, owner, repo, cid, text, number=None) -> bool:
        if number is None:
            return False
        st, _, _ = self.request("PUT", f"/projects/{self.pid(owner, repo)}/merge_requests/{int(number)}/notes/{int(cid)}", {"body": text})
        return st == 200

    def hooks(self, owner, repo) -> list[dict[str, Any]] | None:
        st, d, _ = self.request("GET", f"/projects/{self.pid(owner, repo)}/hooks")
        if st != 200 or not isinstance(d, list):
            return None
        return [{"active": bool(h.get("push_events") or h.get("merge_requests_events") or h.get("pipeline_events")), "config": {"url": h.get("url", "")}} for h in d]

    # ---- criação de repositório a partir de templates
    def create_project(self, owner, repo, description=""):
        st0, who, _ = self.whoami()
        who = who if st0 == 200 and isinstance(who, dict) else {}
        payload = {"name": repo, "path": repo, "visibility": "private", "description": description[:200], "initialize_with_readme": False}
        if who.get("username", "").lower() != owner.lower():
            st, ns, _ = self.request("GET", f"/namespaces/{urllib.parse.quote(owner, safe='')}")
            if st != 200 or not isinstance(ns, dict) or "id" not in ns:
                return st or 404, {"message": f"grupo/namespace {owner} não encontrado ou sem permissão"}
            payload["namespace_id"] = ns["id"]
        st, d, _ = self.request("POST", "/projects", payload)
        return st, d

    def push_files(self, owner, repo, files, branch="main", message="Opsteira: código inicial") -> tuple[Any, Any, Any]:
        """Um único commit com todos os arquivos (a API de commits do GitLab aceita lote)."""
        actions = [{"action": "create", "file_path": n, "content": t} for n, t in files.items()]
        return self.request("POST", f"/projects/{self.pid(owner, repo)}/repository/commits",
                            {"branch": branch, "commit_message": message, "actions": actions})
