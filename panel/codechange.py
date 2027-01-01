"""Mudanças de código que o painel propõe: uma branch própria e um pull request (merge request no GitLab), sempre para uma pessoa conferir.

O painel nunca escreve na branch da aplicação e nunca junta o pull request. A branch dele começa com `opsteira/`; se alguém acrescentou um commit
nela, ela passa a ser dessa pessoa e o painel não a refaz. O trabalho roda em segundo plano e fica registrado em `code_changes`."""
import contextlib
import json
import tarfile
import tempfile
import threading
import time
import urllib.parse
from collections.abc import Iterator
from pathlib import Path
from typing import Any

from . import gitops
from .area import Area
from .errors import PanelError

KINDS = {"deps": "dependências", "ai": "correção da IA"}
NO_WRITE = ("o token não pode criar branch e pull request neste repositório. No GitHub, ele precisa de escrita em Contents e em Pull requests; no GitLab, do escopo api. "
            "Troque o token em Integrações, GitHub e GitLab (ou o da aplicação, se ela tiver um próprio)")
STALE = 30 * 60


class ChangeError(Exception):
    """O pull request não saiu; a mensagem já é para a pessoa."""


def _ask(client, method, path, payload=None, ok=(200, 201), missing=False):
    status, data, _ = client.request(method, path, payload)
    if status in ok:
        return data
    if missing and status == 404:
        return None
    if status in (401, 403, 404):
        raise ChangeError(NO_WRITE)
    said = data.get("message") if isinstance(data, dict) else ""
    raise ChangeError(f"o servidor Git respondeu {status or 'sem conexão'}" + (f": {str(said)[:200]}" if said else ""))


# ------------------------------------------------------------------ GitHub e GitLab, com a mesma interface
def _github_tip(c, repo, branch):
    d = _ask(c, "GET", f"/repos/{repo}/git/ref/heads/{urllib.parse.quote(branch)}", missing=True)
    return d["object"]["sha"] if d else ""


def _github_open(c, owner, name, base, branch, files, title, body, modes) -> dict[str, Any]:
    repo = f"{owner}/{name}"
    parent, old = _github_tip(c, repo, base), _github_tip(c, repo, branch)
    if not parent:
        raise ChangeError(f"a branch {base} não existe mais no repositório")
    tree = _ask(c, "GET", f"/repos/{repo}/git/commits/{parent}")["tree"]["sha"]
    entries = [{"path": p, "mode": modes.get(p, "100644"), "type": "blob", "content": text} for p, text in sorted(files.items())]
    tree = _ask(c, "POST", f"/repos/{repo}/git/trees", {"base_tree": tree, "tree": entries})["sha"]
    sha = _ask(c, "POST", f"/repos/{repo}/git/commits", {"message": title, "tree": tree, "parents": [parent]})["sha"]
    if old:
        _ask(c, "PATCH", f"/repos/{repo}/git/refs/heads/{urllib.parse.quote(branch)}", {"sha": sha, "force": True})
    else:
        _ask(c, "POST", f"/repos/{repo}/git/refs", {"ref": f"refs/heads/{branch}", "sha": sha})
    pulls = _ask(c, "GET", f"/repos/{repo}/pulls?state=open&head={urllib.parse.quote(f'{owner}:{branch}')}")
    if pulls:
        pr = _ask(c, "PATCH", f"/repos/{repo}/pulls/{pulls[0]['number']}", {"title": title, "body": body})
    else:
        pr = _ask(c, "POST", f"/repos/{repo}/pulls", {"title": title, "head": branch, "base": base, "body": body})
    return {"sha": sha, "number": pr["number"], "url": pr["html_url"]}


def _gitlab_tip(c, pid, branch):
    d = _ask(c, "GET", f"/projects/{pid}/repository/branches/{urllib.parse.quote(branch, safe='')}", missing=True)
    return d["commit"]["id"] if d else ""


def _gitlab_open(c, owner, name, base, branch, files, title, body, modes, new) -> dict[str, Any]:
    pid = c.pid(owner, name)
    actions = [{"action": "create" if p in new else "update", "file_path": p, "content": text} for p, text in sorted(files.items())]
    sha = _ask(c, "POST", f"/projects/{pid}/repository/commits", {"branch": branch, "start_branch": base, "force": True, "commit_message": title, "actions": actions})["id"]
    found = _ask(c, "GET", f"/projects/{pid}/merge_requests?state=opened&source_branch={urllib.parse.quote(branch, safe='')}")
    if found:
        mr = _ask(c, "PUT", f"/projects/{pid}/merge_requests/{found[0]['iid']}", {"title": title, "description": body})
    else:
        mr = _ask(c, "POST", f"/projects/{pid}/merge_requests", {"source_branch": branch, "target_branch": base, "title": title, "description": body, "remove_source_branch": True})
    return {"sha": sha, "number": mr["iid"], "url": mr["web_url"]}


def branch_tip(client, owner, repo, branch):
    return _github_tip(client, f"{owner}/{repo}", branch) if client.kind == "github" else _gitlab_tip(client, client.pid(owner, repo), branch)


def open_change(client, owner, repo, base, branch, files, title, body, modes=None, new=()) -> dict[str, Any]:
    """Um commit com `files` ({caminho: texto}) sobre a ponta de `base`, na branch dada, e o pull request dela: novo, ou o que já estava aberto."""
    if client.kind == "github":
        return _github_open(client, owner, repo, base, branch, files, title, body, modes or {})
    return _gitlab_open(client, owner, repo, base, branch, files, title, body, modes or {}, set(new))


@contextlib.contextmanager
def tree_of(dest, sha) -> Iterator[Any]:
    """Os arquivos de um commit numa pasta temporária: a da publicação não é tocada."""
    with tempfile.TemporaryDirectory(prefix="tb-mudanca-", ignore_cleanup_errors=True) as tmp, contextlib.closing(gitops.pack(dest, sha, "r")) as tar:
        tar.seek(0)
        with tarfile.open(fileobj=tar) as t:
            t.extractall(tmp, filter="data")
        yield (Path(tmp) / "r").resolve()


class CodeChangeMixin(Area):
    def _change_client(self, a, admin=False) -> tuple[Any, Any, Any]:
        """(cliente, dono, repositório). A conta de Integrações só escreve onde a aplicação já podia usá-la, ou a pedido de um administrador."""
        info = self.git_info(a)
        if not info:
            raise PanelError("pull request só no GitHub ou no GitLab: este repositório está em outro lugar", 409)
        token = self.clone_token(a) or (self.account_token(a["repo_url"]) if admin else "")
        if not token:
            raise PanelError("falta um token com permissão de escrita: cadastre em Integrações, GitHub e GitLab, ou em Configurar, Geral", 409)
        return self.git_client(info, token), info["owner"], info["repo"]

    def changes(self, app_id, limit=10) -> dict[str, Any]:
        """Os pull requests que o painel propôs para esta aplicação, do mais novo para o mais antigo."""
        a = self.p.apps.get_app(app_id)
        rows = self.db.q("SELECT * FROM code_changes WHERE app_id=? ORDER BY id DESC LIMIT ?", (app_id, limit))
        info = self.git_info(a)
        return {"supported": bool(info), "provider": info["kind"] if info else "", "auto": bool(a["deps_auto"]),
                "changes": [{**{k: r[k] for k in ("id", "kind", "deployment_id", "status", "number", "url", "title", "created_by", "created_at", "finished_at")}, "detail": json.loads(r["detail"] or "{}")} for r in rows]}

    def _change_start(self, a, kind, actor_name, work, deployment_id=None) -> int:
        """Registra e roda `work(id)` em segundo plano. Um trabalho do mesmo tipo por aplicação de cada vez."""
        with self.p._mu:
            self.db.x("UPDATE code_changes SET status='failed', finished_at=?, detail=? WHERE status='working' AND created_at<?", (time.time(), json.dumps({"note": "interrompido: o painel reiniciou"}), time.time() - STALE))
            if self.db.one("SELECT 1 FROM code_changes WHERE app_id=? AND kind=? AND status='working'", (a["id"], kind)):
                raise PanelError("este pedido já está em andamento", 409)
            cid = self.db.x("INSERT INTO code_changes(app_id,kind,deployment_id,status,created_by,created_at) VALUES(?,?,?,'working',?,?)", (a["id"], kind, deployment_id, actor_name, time.time()))

        def go() -> None:
            try:
                done = work(cid)
            except (ChangeError, PanelError, gitops.GitError) as e:
                done = {"status": "failed", "detail": {"note": str(e)}}
            except Exception as e:  # noqa: BLE001
                done = {"status": "failed", "detail": {"note": f"erro inesperado: {type(e).__name__}"}}
            self.db.x("UPDATE code_changes SET status=?, branch=?, sha=?, number=?, url=?, title=?, detail=?, finished_at=? WHERE id=?",
                      (done["status"], done.get("branch", ""), done.get("sha", ""), done.get("number"), done.get("url", ""), done.get("title", ""), json.dumps(done.get("detail") or {}, ensure_ascii=False), time.time(), cid))
            if done["status"] == "open":
                self.db.audit(actor_name, "codigo.pull_request", a["name"], f"{KINDS[kind]}: {done['url']}")
        t = threading.Thread(target=go, daemon=True, name=f"mudanca-{cid}")
        t.start()
        self.p.threads.append(t)
        return cid

    def _propose(self, a, client, owner, repo, branch, files, title, body, modes=None, new=()) -> dict[str, Any]:
        """Abre ou refaz o pull request de `branch`. Se a ponta dela não é a que o painel deixou, alguém trabalhou nela: usa outra."""
        tip = branch_tip(client, owner, repo, branch)
        if tip and not self.db.one("SELECT 1 FROM code_changes WHERE app_id=? AND branch=? AND sha=?", (a["id"], branch, tip)):
            branch = f"{branch}-{time.strftime('%Y%m%d-%H%M%S')}"
        return {"status": "open", "branch": branch, "title": title, **open_change(client, owner, repo, a["branch"], branch, files, title, body, modes, new)}
