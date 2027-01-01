"""Playbooks escritos no próprio painel, e a leitura do código de qualquer playbook.

O que é escrito aqui fica no banco, dentro do backup do painel, em um conjunto que funciona como um repositório sem endereço: aparece na mesma
lista, roda do mesmo jeito e segue as mesmas regras (só administrador escreve; os segredos da Opsteira não são entregues).
"""
import hashlib
import json
import re
import shutil
import time
from typing import Any

from . import gitops, miniyaml
from .area import Area
from .ansiblerepos import LOCAL_RX, SKIP_DIRS, find_playbooks
from .editrev import changed_meanwhile, rev_of

MAX_FILES, MAX_FILE = 200, 200_000
NAME_RX = re.compile(r"(?!.*(?:^|/)\.)[A-Za-z0-9_][\w./ +@-]{0,150}\.(ya?ml|j2|conf|cfg|ini|json|sh|txt|service)")
BARE_JINJA = re.compile(r"^\s*(?:- )?[\w.-]+:\s+\{\{")


def is_playbook(path) -> bool:
    """Arquivo que deve ser um playbook inteiro, e não uma parte de papel, um modelo ou uma lista de variáveis."""
    return path.endswith((".yml", ".yaml")) and not SKIP_DIRS & set(path.split("/")[:-1]) and not path.endswith(("requirements.yml", "requirements.yaml"))


def problems(path, text) -> list[Any]:
    """[{line, text}] do que impede o Ansible de ler o arquivo. É a conferência rápida, da digitação; a completa é o modo Sintaxe, em Executar."""
    if not path.endswith((".yml", ".yaml")) or not text.strip():
        return []
    for n, line in enumerate(text.splitlines(), 1):
        if BARE_JINJA.match(line):
            return [{"line": n, "text": 'um valor que começa com {{ precisa de aspas: "{{ nome }}"'}]
    doc, bad = miniyaml.check(text)
    if bad:
        return [bad]
    if doc is None or not is_playbook(path):
        return []                      # usa algo que o leitor do painel não conhece, como !vault: quem confere é o Ansible
    starts = [n for n, line in enumerate(text.splitlines(), 1) if re.match(r"-( |$)", line)]
    if not isinstance(doc, list):
        return [{"line": 1, "text": "um playbook é uma lista: comece cada parte com um traço, como em “- name: Atualizar servidores”"}]
    out = []
    for n, play in zip(starts, doc):
        if not isinstance(play, dict) or not ("hosts" in play or any(k.split(".")[-1] == "import_playbook" for k in map(str, play))):
            out.append({"line": n, "text": "falta dizer em quais servidores roda, como “hosts: all”"})
    return out


class AnsibleFilesMixin(Area):
    def _ans_local(self, rid):
        r = self._ans_repo(rid)
        if r["url"]:
            raise self.Error("este código vem do Git: mude lá e traga as novidades", 409)
        return r

    def _ans_files(self, rid) -> list[Any]:
        return self.db.q("SELECT path,content,updated_by,updated_at FROM ansible_files WHERE repo_id=? ORDER BY path", (rid,))

    def ansible_local_add(self, actor, name) -> dict[str, Any]:
        """Conjunto vazio de playbooks escritos no painel."""
        rid = self.db.x("INSERT INTO ansible_repos(name,url,branch,created_by,created_at,synced_at) VALUES(?,'','',?,?,?)", (name, actor["username"], time.time(), time.time()))
        self.db.audit(actor["username"], "ansible.playbooks.criado", name)
        return {"id": rid}

    def _ans_local_tree(self, rid):
        """Escreve na pasta de trabalho exatamente o que está no banco."""
        src = self._ans_repo_dir(rid) / "src"
        shutil.rmtree(src, ignore_errors=True)
        src.mkdir(parents=True)
        for f in self._ans_files(rid):
            p = src / f["path"]
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(f["content"])
        return src

    def _ans_local_refresh(self, rid, actor, what) -> None:
        """Depois de salvar ou remover: refaz a lista de playbooks e a versão, que é a impressão digital do conteúdo."""
        playbooks, local = find_playbooks(self._ans_local_tree(rid))
        files = self._ans_files(rid)
        sha = hashlib.sha1(json.dumps([(f["path"], f["content"]) for f in files]).encode(), usedforsecurity=False).hexdigest()
        self.db.x("UPDATE ansible_repos SET sha=?,commit_msg=?,commit_author=?,playbooks=?,runs_local=?,deps_error=?,synced_at=? WHERE id=?",
                  (sha, what, actor["username"], json.dumps(playbooks), int(local), self._ans_repo_deps(rid), time.time(), rid))

    def ansible_file(self, actor, rid, path="") -> dict[str, Any]:
        """O código de um playbook, do jeito que vai rodar. Sem caminho, a lista de arquivos (só do que foi escrito no painel)."""
        self.require(actor, "dev")
        r = self._ans_repo(rid)
        if not r["url"]:
            files = self._ans_files(rid)
            if not path:
                return {"files": [{k: f[k] for k in ("path", "updated_by", "updated_at")} for f in files]}
            text = next((f["content"] for f in files if f["path"] == path), None)
        else:
            if not any(p["path"] == path for p in r["playbooks"]):
                raise self.Error("playbook não encontrado neste repositório", 404)
            try:
                text = gitops._run(["show", f"{r['sha']}:{path}"], cwd=self._ans_repo_dir(rid) / "src")
            except (gitops.GitError, OSError):
                text = None
        if text is None:
            raise self.Error("arquivo não encontrado. Se o painel foi restaurado de um backup, atualize o repositório", 404)
        return {"path": path, "rev": rev_of(text), "content": text[:MAX_FILE], "cut": len(text) > MAX_FILE, "editable": not r["url"], "runs_local": bool(LOCAL_RX.search(text))}

    def ansible_file_check(self, actor, d) -> dict[str, Any]:
        self.require(actor, "dev")
        found = problems(str(d.get("path") or "playbook.yml"), str(d.get("code") or "")[:MAX_FILE])
        return {"ok": not found, "problems": found, "runs_local": bool(LOCAL_RX.search(str(d.get("code") or "")))}

    def ansible_file_save(self, actor, rid, d) -> dict[str, Any]:
        """Cria, muda ou renomeia (`was`) um arquivo. Arquivo com erro de escrita não é salvo."""
        self.require(actor, "admin")
        r = self._ans_local(rid)
        path, was, text = str(d.get("path") or "").strip(), str(d.get("was") or ""), str(d.get("content") or "").replace("\r\n", "\n")
        if not NAME_RX.fullmatch(path) or "//" in path:
            raise self.Error("nome de arquivo inválido: use letras, números, traço e barra, terminando em .yml (ou .j2, .conf, .sh, .json, .txt para o que o playbook usa)")
        if not text.strip():
            raise self.Error("o arquivo está vazio")
        if len(text.encode()) > MAX_FILE:
            raise self.Error("arquivo grande demais (máximo 200 KB)")
        bad = problems(path, text)
        if bad:
            raise self.Error(f"linha {bad[0]['line']}: {bad[0]['text']}")
        have = {f["path"] for f in self._ans_files(rid)}
        if path != was and path in have:
            raise self.Error(f"já existe um arquivo {path}", 409)
        clash = next((x for x in have - {was} if x.startswith(path + "/") or path.startswith(x + "/")), None)
        if clash:
            raise self.Error(f"{path} não pode ser pasta e arquivo ao mesmo tempo (já existe {clash})", 409)
        if path not in have and was not in have and len(have) >= MAX_FILES:
            raise self.Error(f"limite de {MAX_FILES} arquivos", 409)
        if was and was != path:
            self._ans_in_use(rid, was, "renomear")
        with self._ans_busy():
            self._ans_file_unchanged(rid, was, d.get("seen"))
            if was and was != path:
                self.db.x("DELETE FROM ansible_files WHERE repo_id=? AND path=?", (rid, was))
            self.db.x("INSERT INTO ansible_files(repo_id,path,content,updated_by,updated_at) VALUES(?,?,?,?,?) ON CONFLICT(repo_id,path) DO UPDATE SET content=excluded.content,updated_by=excluded.updated_by,updated_at=excluded.updated_at",
                      (rid, path, text, actor["username"], time.time()))
            self._ans_local_refresh(rid, actor, f"{path} salvo")
        self.db.audit(actor["username"], "ansible.playbooks.salvo", r["name"], path if was in ("", path) else f"{was} para {path}")
        return {"path": path, "sha": self._ans_repo(rid)["sha"]}

    def _ans_file_unchanged(self, rid, path, seen) -> None:
        """`seen`: o `rev` do arquivo que a tela abriu. Apagado ou salvo por outra pessoa desde então, não grava por cima."""
        if not seen or not path:
            return
        text = next((f["content"] for f in self._ans_files(rid) if f["path"] == path), None)
        if text is None:
            raise changed_meanwhile(f"{path} foi removido ou renomeado")
        if rev_of(text) != seen:
            raise changed_meanwhile(f"{path} mudou")

    def ansible_file_delete(self, actor, rid, path, seen="") -> dict[str, Any]:
        self.require(actor, "admin")
        r = self._ans_local(rid)
        if not any(f["path"] == path for f in self._ans_files(rid)):
            raise self.Error("arquivo não encontrado", 404)
        self._ans_in_use(rid, path, "remover")
        with self._ans_busy():
            self._ans_file_unchanged(rid, path, seen)
            self.db.x("DELETE FROM ansible_files WHERE repo_id=? AND path=?", (rid, path))
            self._ans_local_refresh(rid, actor, f"{path} removido")
        self.db.audit(actor["username"], "ansible.playbooks.removido", r["name"], path)
        return {"ok": True}

    def _ans_in_use(self, rid, path, verb) -> None:
        used = [t["name"] for t in self.db.q("SELECT name FROM ansible_tasks WHERE repo_id=? AND playbook=? ORDER BY name", (rid, path))]
        if used:
            raise self.Error(f"não dá para {verb}: {path} é usado por {', '.join(used[:5])} em Modelos. Troque o playbook deles antes.", 409)
