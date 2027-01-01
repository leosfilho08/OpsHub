"""Repositórios Git com playbooks da própria pessoa: cadastrar, conferir novidades, atualizar e descobrir o que dá para rodar.

Um playbook é código: pode mudar os servidores e também rodar comandos na máquina do painel. Por isso:
- só administrador cadastra e atualiza um repositório;
- o painel roda sempre o commit que o administrador trouxe, nunca o mais novo do Git por conta própria;
- o token fica cifrado no banco e não sobra na cópia local; os segredos da Opsteira nunca são entregues a esses playbooks.
"""
import json
import os
import re
import shutil
import subprocess
import time
from pathlib import Path
from typing import Any

from . import gitops, toolbox
from .area import Area
from .ansiblespec import GROUPS
from .words import count

SKIP_DIRS = {"roles", "tasks", "handlers", "vars", "defaults", "meta", "templates", "files", "group_vars", "host_vars", "molecule", "collections", "inventory", "inventories", "node_modules"}
MAX_PLAYBOOKS, MAX_YAML = 200, 512 * 1024
NOT_GROUPS = {"all", "localhost", "127.0.0.1", "ungrouped"}
GROUP_RX = re.compile(r"^[A-Za-z_][A-Za-z0-9_-]{0,60}$")
LOCAL_RX = re.compile(r"^\s*-?\s*(hosts|delegate_to):\s*['\"]?(localhost|127\.0\.0\.1)\b|^\s*-?\s*(connection:\s*['\"]?local\b|local_action:)|lookup\(\s*['\"]pipe", re.M)
REQUIREMENTS = ("requirements.yml", "requirements.yaml", "collections/requirements.yml", "roles/requirements.yml")


def _hosts_of(text) -> list[Any]:
    """Valores de `hosts:` de cada play. É leitura de texto: o painel não carrega YAML de terceiros nem depende do PyYAML."""
    out, lines = [], text.splitlines()
    for i, line in enumerate(lines):
        m = re.match(r"^(\s*-\s+|\s+)hosts:\s*(.*?)\s*(?:\s#.*)?$", line)
        if not m or len(m.group(1)) > 8:
            continue
        raw = m.group(2)
        if not raw:
            items = []
            for nxt in lines[i + 1:]:
                it = re.match(r"^\s+-\s+([^:]+?)\s*$", nxt)
                if not it:
                    break
                items.append(it.group(1))
            raw = ",".join(items)
        if "{{" in raw:
            continue                     # calculado na hora: só o Ansible sabe
        for part in re.split(r"[,:\s]+", raw.strip("[]")):
            part = part.strip("'\"")
            if part and part[0] not in "!&" and part not in out:
                out.append(part)
    return out


def find_playbooks(root) -> tuple[list[Any], Any]:
    """Arquivos .yml que são playbooks (têm `hosts:` ou importam outro playbook), com os grupos de servidores que pedem."""
    root, found, local = Path(root).resolve(), [], False
    for base, dirs, files in os.walk(root):
        rel = Path(base).relative_to(root)
        dirs[:] = sorted(d for d in dirs if not d.startswith("."))
        for name in sorted(files):
            p = Path(base) / name
            if not name.endswith((".yml", ".yaml")) or name.startswith(".") or p.is_symlink() or p.stat().st_size > MAX_YAML:
                continue
            text = p.read_text(errors="replace")
            local = local or bool(LOCAL_RX.search(text))
            path = (rel / name).as_posix()
            if SKIP_DIRS & set(rel.parts) or not re.fullmatch(r"[\w./ +@-]{1,200}", path) or len(found) >= MAX_PLAYBOOKS:
                continue
            if re.search(r"^(- |\s{0,4})hosts:", text, re.M) or re.search(r"^- (?:\w+\.)*import_playbook:", text, re.M):
                title = re.search(r"^- name:\s*['\"]?(.+?)['\"]?\s*$", text, re.M)
                found.append({"path": path, "title": title.group(1)[:120] if title else "", "hosts": _hosts_of(text)[:20]})
    return sorted(found, key=lambda x: (x["path"].count("/"), x["path"])), local


def groups_needed(playbook) -> list[Any]:
    """Grupos que o playbook pede e que não são os da Opsteira."""
    own = {g for g, _ in GROUPS}
    return [x for x in playbook["hosts"] if x not in NOT_GROUPS and x not in own and GROUP_RX.fullmatch(x)]


def galaxy_runner(argv, env, cwd) -> tuple[Any, Any]:
    p = subprocess.run(argv, cwd=cwd, env=env, capture_output=True, text=True, errors="replace", timeout=300, stdin=subprocess.DEVNULL)
    return p.returncode, (p.stdout + p.stderr).strip()


class AnsibleReposMixin(Area):
    ansible_galaxy = staticmethod(galaxy_runner)

    def _ans_repo_dir(self, rid):
        return Path(self.cfg.data_dir).resolve() / "ansible" / "repos" / str(int(rid))

    def _ans_repo(self, rid):
        r = self.db.one("SELECT * FROM ansible_repos WHERE id=?", (rid,))
        if not r:
            raise self.Error("repositório de playbooks não encontrado", 404)
        r["playbooks"] = json.loads(r["playbooks"] or "[]")
        return r

    def ansible_repos(self, actor) -> list[Any]:
        self.require(actor, "viewer")
        out = []
        for row in self.db.q("SELECT id FROM ansible_repos ORDER BY name"):
            r = self._ans_repo(row["id"])
            out.append({k: r[k] for k in ("id", "name", "branch", "sha", "commit_msg", "commit_author", "deps_error", "synced_at", "created_by")} | {
                "url": gitops.redact_url(r["url"]), "token_set": bool(r["token"]), "vault_set": bool(r["vault_password"]), "runs_local": bool(r["runs_local"]), "local": not r["url"],
                "playbooks": [{**p, "needs": groups_needed(p)} for p in r["playbooks"]],
                "tasks": self.db.one("SELECT COUNT(*) n FROM ansible_tasks WHERE repo_id=?", (r["id"],))["n"]})
        return out

    # ------------------------------------------------------------------ cadastro
    def _ans_repo_clean(self, d, old=None) -> dict[str, Any]:
        old = old or {}
        name = str(d.get("name", old.get("name", ""))).strip()
        url = str(d.get("url", old.get("url", ""))).strip()
        branch = str(d.get("branch", old.get("branch", "")) or "main").strip()
        if not 2 <= len(name) <= 60 or re.search(r"[\x00-\x1f]", name):
            raise self.Error("dê um nome de 2 a 60 caracteres ao repositório")
        if self.db.one("SELECT 1 FROM ansible_repos WHERE name=? AND id<>?", (name, old.get("id", 0))):
            raise self.Error("já existe um conjunto de playbooks com esse nome", 409)
        if d.get("local") is True if not old else not old["url"]:
            return {"name": name, "url": "", "branch": "", "token": "", "vault_password": ""}       # escrito no painel: não tem endereço
        err = gitops.validate_repo_url(url, self.cfg.allow_local_repos)
        if err:
            raise self.Error(err)
        if re.match(r"^https?://[^/]*@", url):
            raise self.Error("não coloque senha no endereço; use o campo Token de acesso")
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._/-]{0,99}", branch) or ".." in branch:
            raise self.Error("branch inválida")
        same_place = url == old.get("url")       # token de um endereço nunca vai para outro
        creds = {}
        for k in ("token", "vault_password"):
            v = str(d.get(k) or "").strip()
            if len(v) > 500 or re.search(r"[\x00-\x20]", v):
                raise self.Error("token ou senha com espaço ou quebra de linha")
            creds[k] = v or ("" if d.get(f"clear_{k}") or (k == "token" and not same_place) else old.get(k, ""))
        return {"name": name, "url": url, "branch": branch, **creds}

    def ansible_repo_add(self, actor, d) -> dict[str, Any]:
        self.require(actor, "admin")
        c = self._ans_repo_clean(d)
        if not c["url"]:
            return self.ansible_local_add(actor, c["name"])
        rid = self.db.x("INSERT INTO ansible_repos(name,url,branch,token,vault_password,created_by,created_at) VALUES(?,?,?,?,?,?,?)",
                        (c["name"], c["url"], c["branch"], self.db.seal(c["token"]), self.db.seal(c["vault_password"]), actor["username"], time.time()))
        try:
            self._ans_repo_fetch(rid)
        except Exception:
            self.db.x("DELETE FROM ansible_repos WHERE id=?", (rid,))
            shutil.rmtree(self._ans_repo_dir(rid), ignore_errors=True)
            raise
        self.db.audit(actor["username"], "ansible.repositorio.adicionado", c["name"], gitops.redact_url(c["url"]))
        return {"id": rid}

    def ansible_repo_update(self, actor, rid, d) -> dict[str, Any]:
        self.require(actor, "admin")
        old = self._ans_repo(rid)
        c = self._ans_repo_clean(d, old)
        moved = (c["url"], c["branch"]) != (old["url"], old["branch"])

        def save(v) -> None:
            self.db.x("UPDATE ansible_repos SET name=?,url=?,branch=?,token=?,vault_password=? WHERE id=?", (v["name"], v["url"], v["branch"], self.db.seal(v["token"]), self.db.seal(v["vault_password"]), rid))
        save(c)
        if moved:
            try:
                self._ans_repo_fetch(rid)
            except Exception:
                save(old)                # o endereço novo não funcionou: continua valendo o que já rodava
                raise
        self.db.audit(actor["username"], "ansible.repositorio.alterado", c["name"], "novo endereço ou branch" if moved else "")
        return {"ok": True}

    def ansible_repo_delete(self, actor, rid) -> dict[str, Any]:
        self.require(actor, "admin")
        r = self._ans_repo(rid)
        used = [t["name"] for t in self.db.q("SELECT name FROM ansible_tasks WHERE repo_id=? ORDER BY name", (rid,))]
        if used:
            raise self.Error(f"em uso por {count(len(used), 'modelo', 'modelos')}: {', '.join(used[:5])}. Remova ou troque o playbook deles antes.", 409)
        with self._ans_busy():
            self.db.x("DELETE FROM ansible_repos WHERE id=?", (rid,))
            self.db.x("DELETE FROM ansible_files WHERE repo_id=?", (rid,))
            shutil.rmtree(self._ans_repo_dir(rid), ignore_errors=True)
        self.db.audit(actor["username"], "ansible.repositorio.removido", r["name"])
        return {"ok": True}

    # ------------------------------------------------------------------ novidades e atualização
    def _ans_git(self, rid):
        r = self._ans_repo(rid)
        if not r["url"]:
            raise self.Error("estes playbooks são escritos no painel: já estão sempre na última versão", 409)
        return r

    def ansible_repo_news(self, actor, rid) -> dict[str, Any]:
        """O que mudou no Git desde o commit em uso. Só mostra: nada passa a valer sem a atualização."""
        self.require(actor, "admin")
        r = self._ans_git(rid)
        try:
            head = gitops.remote_head(r["url"], r["token"], r["branch"])
        except gitops.GitError as e:
            raise self.Error(f"não consegui falar com o repositório: {e}", 502) from None
        if not head:
            raise self.Error(f"a branch {r['branch']} não existe mais no repositório", 404)
        commits = []
        if head != r["sha"]:
            src = self._ans_repo_dir(rid) / "src"
            try:
                with self._ans_busy():
                    if gitops.refresh(r["url"], r["token"], src):
                        self._ans_forget_token(src, r["url"])
                        linear = gitops.is_ancestor(src, r["sha"], head)
                        commits = [{"sha": c["sha"], "subject": c["subject"], "author": c["author_name"], "at": c["committed_at"], "files": [f["path"] for f in c["files"][:20]]}
                                   for c in gitops.history(src, head, since=r["sha"] if linear else None, limit=30)]
            except gitops.GitError:
                commits = []             # sem a lista de mudanças ainda dá para atualizar
        return {"sha": r["sha"], "head": head, "commits": commits}

    def ansible_repo_sync(self, actor, rid, d) -> dict[str, Any]:
        self.require(actor, "admin")
        r = self._ans_git(rid)
        sha = str(d.get("sha") or "")
        if sha and not re.fullmatch(r"[0-9a-f]{40}", sha):
            raise self.Error("commit inválido")
        info = self._ans_repo_fetch(rid, sha or None)
        self.db.audit(actor["username"], "ansible.repositorio.atualizado", r["name"], f"{r['sha'][:7]} para {info['sha'][:7]}")
        return info

    @staticmethod
    def _ans_forget_token(src, url) -> None:
        gitops._run(["remote", "set-url", "origin", url], cwd=src)      # um playbook que rode aqui não encontra o token no .git/config

    def _ans_repo_fetch(self, rid, sha=None) -> dict[str, Any]:
        r = self._ans_repo(rid)
        src = self._ans_repo_dir(rid) / "src"
        with self._ans_busy():
            if (src / ".git").exists() and gitops._run(["config", "--get", "remote.origin.url"], cwd=src).strip() != r["url"]:
                shutil.rmtree(src)
            try:
                info = gitops.sync(r["url"], r["token"], r["branch"], src, ref=sha)
            except gitops.GitError as e:
                raise self.Error(f"não consegui baixar o repositório: {e}", 502) from None
            finally:
                if (src / ".git").exists():
                    self._ans_forget_token(src, r["url"])
            playbooks, local = find_playbooks(src)
            deps = self._ans_repo_deps(rid)
            self.db.x("UPDATE ansible_repos SET sha=?,commit_msg=?,commit_author=?,playbooks=?,runs_local=?,deps_error=?,synced_at=? WHERE id=?",
                      (info["sha"], info["message"][:200], info["author"][:100], json.dumps(playbooks), 1 if local else 0, deps, time.time(), rid))
        return {"sha": info["sha"], "playbooks": len(playbooks), "deps_error": deps}

    def _ans_repo_env(self, rid) -> dict[str, Any]:
        """Onde o Ansible procura papéis e coleções deste repositório."""
        base = self._ans_repo_dir(rid)
        home = os.environ.get("HOME", str(base))
        return {"ANSIBLE_ROLES_PATH": f"{base}/src/roles:{base}/galaxy/roles", "ANSIBLE_COLLECTIONS_PATH": f"{base}/src/collections:{base}/galaxy/collections:{home}/.ansible/collections:/usr/share/ansible/collections"}

    def _ans_repo_deps(self, rid):
        """Instala os papéis e coleções do requirements.yml numa pasta só deste repositório. Devolve o erro, se houver."""
        base = self._ans_repo_dir(rid)
        shutil.rmtree(base / "galaxy", ignore_errors=True)
        files = [f for f in (base / "src" / x for x in REQUIREMENTS) if f.is_file() and not f.is_symlink()]
        if not files:
            return ""
        if not shutil.which("ansible-galaxy") and not self.p.tools.on:
            return "o repositório pede papéis ou coleções, mas o ansible-galaxy não está instalado na máquina do painel"
        env = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "HOME": os.environ.get("HOME", str(base)), "LANG": "C.UTF-8", "ANSIBLE_NOCOLOR": "1", "ANSIBLE_HOME": str(base / "galaxy" / "home"),
               **{k: os.environ[k] for k in ("HTTPS_PROXY", "HTTP_PROXY", "NO_PROXY", "https_proxy", "http_proxy", "no_proxy", "SSL_CERT_FILE") if os.environ.get(k)}}
        for f in files:
            text = f.read_text(errors="replace")
            cols, roles = bool(re.search(r"^collections:", text, re.M)), bool(re.search(r"^roles:", text, re.M) or re.search(r"^- ", text, re.M) and not re.search(r"^collections:", text, re.M))
            for want, kind in ((cols, "collection"), (roles, "role")):
                if not want:
                    continue
                dest = base / "galaxy" / f"{kind}s"
                dest.mkdir(parents=True, exist_ok=True)
                argv, box, name = ["ansible-galaxy", kind, "install", "-r", str(f), "-p", str(dest)], env, ""
                try:
                    if self.p.tools.on:
                        argv, box, name = self.p.tools.command(self.p.tools.ready(toolbox.ANSIBLE_IMAGE), argv, env, write=[base], cwd=f.parent, network="host")
                    rc, out = self.ansible_galaxy(argv, box, str(f.parent))
                except (OSError, subprocess.TimeoutExpired, toolbox.ToolError) as e:
                    rc, out = 1, "demorou demais" if isinstance(e, subprocess.TimeoutExpired) else str(e)
                finally:
                    if name:
                        self.p.tools.drop(name)
                if rc:
                    return gitops.redact_url(f"não consegui instalar as dependências de {f.name}: {out[-400:]}")
        shutil.rmtree(base / "galaxy" / "home", ignore_errors=True)
        return ""

    def _ans_repo_tree(self, repo):
        """Garante que a pasta tem exatamente o commit aprovado (depois de restaurar um backup a cópia nem existe)."""
        if not repo["url"]:
            return self._ans_local_tree(repo["id"])
        src = self._ans_repo_dir(repo["id"]) / "src"
        if not (src / ".git").exists():
            gitops.sync(repo["url"], repo["token"], repo["branch"], src, ref=repo["sha"])
            self._ans_forget_token(src, repo["url"])
            self._ans_repo_deps(repo["id"])
        else:
            gitops._run(["checkout", "--quiet", "--force", "--detach", repo["sha"]], cwd=src)
            gitops._run(["clean", "-ffdxq"], cwd=src)
        return src
