"""Playbooks escritos no painel: conferência com a linha do erro, arquivos, execução e leitura do que veio do Git."""
import shutil
import sqlite3
from pathlib import Path

import pytest

from panel import ansiblejobs
from panel.ansiblefiles import problems
from panel.errors import PanelError

from test_ansiblecfg import FakeRun, dev, ready, viewer, wait_job  # noqa: F401

PLAY = "- name: Preparar\n  hosts: all\n  become: true\n  tasks:\n    - name: Instalar\n      ansible.builtin.package:\n        name: curl\n        state: present\n"


@pytest.fixture
def mine(panel, admin):
    rid = panel.ansible_repo_add(admin, {"name": "Escritos aqui", "local": True})["id"]
    panel.ansible_file_save(admin, rid, {"path": "preparar.yml", "content": PLAY})
    return rid


@pytest.mark.parametrize("text, line, words", [
    ("- hosts: all\n\ttasks: []\n", 2, "tabulação"),
    ("- hosts: all\n  tasks:\n    - name: a\n       debug:\n", 4, "indentação"),
    ("- hosts: all\n  vars:\n    pasta: {{ base }}/x\n", 3, "aspas"),
    ("- hosts: all\n  hosts: web\n", 2, "repetida"),
    ("- hosts: all\n  tasks\n", 2, "chave: valor"),
    ("- hosts: all\n- name: sem servidor\n  tasks: []\n", 2, "em quais servidores"),
    ("nome: x\n", 1, "lista"),
    ("- hosts: all\n  name: \"aberta\n", 2, "aspas"),
])
def test_each_problem_has_its_line(text, line, words):
    found = problems("a.yml", text)
    assert [p["line"] for p in found] == [line] and words in found[0]["text"], found


def test_what_the_reader_does_not_know_is_left_to_ansible():
    assert problems("a.yml", PLAY) == [] and problems("a.yml", "- ansible.builtin.import_playbook: b.yml\n") == []
    assert problems("a.yml", "- hosts: all\n  vars:\n    senha: !vault |\n      $ANSIBLE_VAULT;1.1;AES256\n      6162\n") == []
    assert problems("roles/web/tasks/main.yml", "- name: só tarefas\n  ansible.builtin.ping:\n") == [] and problems("x.j2", "{{ a }}") == []
    root = Path(__file__).resolve().parents[2] / "ansible"
    wrong = {f.relative_to(root).as_posix(): p for f in root.rglob("*.yml") if (p := problems(f.relative_to(root).as_posix().replace("playbooks/", ""), f.read_text()))}
    assert not {k: v for k, v in wrong.items() if not k.startswith(("requirements", "inventor"))}, wrong


def test_write_rename_and_delete(panel, admin, mine):
    repo = panel.ansible_repos(admin)[0]
    assert repo["local"] and repo["url"] == "" and [p["path"] for p in repo["playbooks"]] == ["preparar.yml"] and repo["commit_msg"] == "preparar.yml salvo"
    first = panel._ans_repo(mine)["sha"]
    panel.ansible_file_save(admin, mine, {"path": "web/site.yml", "was": "preparar.yml", "content": PLAY.replace("curl", "nginx")})
    assert [f["path"] for f in panel.ansible_file(admin, mine)["files"]] == ["web/site.yml"] and panel._ans_repo(mine)["sha"] != first
    got = panel.ansible_file(admin, mine, "web/site.yml")
    assert got["editable"] and "nginx" in got["content"]
    panel.ansible_file_delete(admin, mine, "web/site.yml")
    assert panel.ansible_repos(admin)[0]["playbooks"] == []
    panel.ansible_repo_delete(admin, mine)
    assert panel.db.q("SELECT * FROM ansible_files") == [] and not panel._ans_repo_dir(mine).exists()


@pytest.mark.parametrize("path", ["../fora.yml", "/etc/x.yml", "a/../../x.yml", ".git/config.yml", "a//b.yml", "sem-extensao", "x.py", "", "a\nb.yml"])
def test_bad_names_are_refused(panel, admin, mine, path):
    with pytest.raises(PanelError, match="nome de arquivo inválido"):
        panel.ansible_file_save(admin, mine, {"path": path, "content": PLAY})


def test_broken_or_conflicting_files_are_not_saved(panel, admin, mine):
    for d, words in (({"path": "b.yml", "content": "- hosts: all\n\ttasks: []\n"}, "linha 2"), ({"path": "b.yml", "content": " \n"}, "vazio"), ({"path": "preparar.yml", "content": PLAY}, "já existe"),
                     ({"path": "preparar.yml/x.yml", "content": PLAY}, "pasta e arquivo"), ({"path": "b.yml", "content": "#" * 200_001}, "200 KB")):
        with pytest.raises(PanelError, match=words):
            panel.ansible_file_save(admin, mine, d)
    assert [f["path"] for f in panel.ansible_file(admin, mine)["files"]] == ["preparar.yml"]


def test_only_admin_writes_and_viewer_does_not_read_code(panel, admin, dev, viewer, mine):  # noqa: F811
    assert "hosts: all" in panel.ansible_file(dev, mine, "preparar.yml")["content"] and panel.ansible_file_check(dev, {"path": "a.yml", "code": PLAY})["ok"]
    for call in (lambda: panel.ansible_file_save(dev, mine, {"path": "b.yml", "content": PLAY}), lambda: panel.ansible_file_delete(dev, mine, "preparar.yml"), lambda: panel.ansible_file(viewer, mine, "preparar.yml")):
        with pytest.raises(PanelError):
            call()


def test_runs_like_a_repository_and_survives_a_lost_copy(panel, admin, mine):
    ready(panel, admin)
    panel.ansible_runner = FakeRun()
    shutil.rmtree(panel._ans_repo_dir(mine))                        # como depois de restaurar um backup
    job = wait_job(panel, admin, panel.ansible_start(admin, {"mode": "check", "repo": mine, "playbook": "preparar.yml"})["id"])
    call = panel.ansible_runner.calls[-1]
    assert job["status"] == "success" and "Código: Escritos aqui, versão" in job["log"]
    assert Path(call["argv"][1]).read_text() == PLAY and "Painel-Forte-123" not in call["secret_text"]
    for call in (lambda: panel.ansible_repo_news(admin, mine), lambda: panel.ansible_repo_sync(admin, mine, {})):
        with pytest.raises(PanelError, match="escritos no painel"):
            call()


def test_playbook_in_a_model_is_not_renamed_or_deleted(panel, admin, mine):
    ready(panel, admin)
    panel.ansible_task_save(admin, None, {"name": "Diário", "repo": mine, "playbook": "preparar.yml", "mode": "check"})
    with pytest.raises(PanelError, match="usado por Diário"):
        panel.ansible_file_delete(admin, mine, "preparar.yml")
    with pytest.raises(PanelError, match="usado por Diário"):
        panel.ansible_file_save(admin, mine, {"path": "outro.yml", "was": "preparar.yml", "content": PLAY})
    panel.ansible_file_save(admin, mine, {"path": "preparar.yml", "was": "preparar.yml", "content": PLAY + "\n"})


def test_code_from_git_is_read_at_the_commit_in_use(panel, admin, repo):
    repo.commit("playbooks", **{"site.yml": PLAY, "segredo.txt": "x"})
    rid = panel.ansible_repo_add(admin, {"name": "do git", "url": str(repo.path)})["id"]
    repo.commit("mudou", **{"site.yml": PLAY.replace("curl", "wget")})
    got = panel.ansible_file(admin, rid, "site.yml")
    assert "curl" in got["content"] and not got["editable"]
    with pytest.raises(PanelError, match="não encontrado"):
        panel.ansible_file(admin, rid, "segredo.txt")
    with pytest.raises(PanelError, match="vem do Git"):
        panel.ansible_file_save(admin, rid, {"path": "site.yml", "content": PLAY})


def test_playbook_goes_in_the_panel_backup(panel, mine):
    assert sqlite3.connect(panel.cfg.data_dir / "panel.db").execute("SELECT content FROM ansible_files").fetchone()[0] == PLAY


def test_real_ansible_accepts_the_example(panel, admin, mine, monkeypatch):
    monkeypatch.undo()
    if not shutil.which("ansible-playbook"):
        pytest.skip("Ansible não instalado")
    ready(panel, admin)
    panel.ansible_runner = ansiblejobs.default_runner
    job = wait_job(panel, admin, panel.ansible_start(admin, {"mode": "syntax", "repo": mine, "playbook": "preparar.yml"})["id"], 60)
    assert job["status"] == "success", job["log"][-800:]
