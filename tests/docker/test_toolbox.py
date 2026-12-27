"""Git, Ansible e OpenTofu rodam em containers que não enxergam o painel nem o Docker (panel/toolbox.py)."""
import os
import subprocess
import time

import pytest

from panel import gitops, toolbox

REPO = "https://github.com/octocat/Hello-World.git"


@pytest.fixture
def boxed(panel, monkeypatch):
    """Os comandos que entraram em um container, na ordem."""
    seen, real = [], panel.tools.command
    monkeypatch.setattr(panel.tools, "command", lambda image, argv, *a, **k: (seen.append((image, argv)), real(image, argv, *a, **k))[1])
    assert panel.tools.on
    monkeypatch.setattr(gitops, "box", panel.tools)
    return seen


def test_the_box_sees_only_what_it_was_given(panel, tmp_path):
    mine, other = tmp_path / "minha", tmp_path / "outra"
    for d in (mine, other):
        d.mkdir()
        (d / "f").write_text(d.name)
    secret = "valor-que-ninguem-ve"
    script = f"cat {mine}/f; echo; cat {other}/f {panel.cfg.db_path} && echo VAZOU; ls /var/run/docker.sock && echo VAZOU; touch /novo && echo VAZOU; echo escrito > {mine}/g; echo $SEGREDO; id -u"
    cmd, env, name = panel.tools.command(panel.tools.ready("busybox:1.36"), ["sh", "-c", script], {"SEGREDO": secret}, write=[mine], cwd=mine)
    assert secret not in " ".join(cmd)
    out = subprocess.run(cmd, env=env, capture_output=True, text=True, timeout=60)
    assert out.stdout.split() == ["minha", secret, str(os.getuid())] and "VAZOU" not in out.stdout
    assert (mine / "g").read_text() == "escrito\n" and (mine / "g").stat().st_uid == os.getuid()
    panel.tools.drop(name)


def test_code_comes_and_updates_inside_the_box(panel, boxed, tmp_path):
    dest = tmp_path / "codigo"
    first = gitops.sync(REPO, "", "master", dest)
    assert len(first["sha"]) == 40 and (dest / "README").is_file() and (dest / "README").stat().st_uid == os.getuid()
    assert [next(a for a in argv if a in ("clone", "fetch", "checkout")) for image, argv in boxed] == ["clone", "checkout"]
    assert gitops.sync(REPO, "", "master", dest)["sha"] == first["sha"] and gitops.untouched(dest)
    assert gitops.sync(gitops.Public(REPO), "", "master", tmp_path / "organizacao")["sha"] == first["sha"] or os.environ.get("HTTPS_PROXY")
    with pytest.raises(gitops.GitError):
        gitops.sync("https://github.com/octocat/este-nao-existe-mesmo.git", "errado", "master", tmp_path / "nada")
    assert not (tmp_path / "nada").exists()


PLAY = """- hosts: localhost
  connection: local
  gather_facts: false
  tasks:
    - name: olhar em volta
      ansible.builtin.shell: "ls /var/run/docker.sock {db} 2>/dev/null; . /etc/os-release; echo dentro de $VERSION_ID"
      register: r
    - ansible.builtin.debug:
        msg: "{{{{ r.stdout }}}}"
"""


def test_a_playbook_from_outside_runs_in_the_box(panel, admin, boxed):
    rid = panel.ansible_repo_add(admin, {"name": "meus", "local": True})["id"]
    panel.ansible_file_save(admin, rid, {"path": "olhar.yml", "content": PLAY.format(db=panel.cfg.db_path)})
    jid = panel.ansible_start(admin, {"mode": "apply", "repo": rid, "playbook": "olhar.yml"})["id"]
    end = time.time() + 900
    while (job := panel.ansible_jobs(admin, jid))["status"] == "running" and time.time() < end:
        time.sleep(1)
    assert job["status"] == "success", job["log"][-1500:]
    assert "dentro de 24.04" in job["log"] and "docker.sock\n" not in job["log"].split("olhar em volta")[1] and "panel.db" not in job["log"]
    assert boxed[-1][0] == toolbox.ANSIBLE_IMAGE


def test_tofu_plans_and_applies_in_the_box(panel, admin, boxed):
    d = panel.cfg.data_dir / "infra-workspaces" / "teste"
    d.mkdir(parents=True)
    (d / "main.tf").write_text('variable "nome" {\n  type = string\n}\nresource "terraform_data" "x" {\n  input = var.nome\n}\noutput "nome" {\n  value = terraform_data.x.output\n}\n')
    wid = panel.infra_create(admin, {"name": "teste", "path": str(d)})["id"]
    panel.infra_set_vars(admin, wid, {"values": {"nome": "ola"}})

    def go(action, **k):
        run = panel.infra_run(admin, panel.infra_action(admin, wid, action, {"wait": True, **k})["run_id"])
        assert run["status"] == "success", run["log"]
        return run
    go("init")
    plan = go("plan")
    assert plan["summary"]["add"] == 1
    go("apply", plan_id=plan["id"])
    assert panel.infra_outputs(wid)["outputs"][0]["value"] == "ola" and panel.infra_resources(admin, wid)["resources"] == ["terraform_data.x"]
    assert len(boxed) >= 5
