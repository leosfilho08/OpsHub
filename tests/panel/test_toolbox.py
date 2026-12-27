"""Quando o Git, o Ansible e o OpenTofu vão para um container e com o quê. O container de verdade está em tests/docker/test_toolbox.py."""
import subprocess

import pytest

from panel import gitops
from panel.engine import DockerEngine
from panel.toolbox import GIT_IMAGE, ToolError, Toolbox


@pytest.fixture
def box(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    for k in ("HTTPS_PROXY", "HTTP_PROXY", "https_proxy", "http_proxy"):
        monkeypatch.delenv(k, raising=False)
    b = Toolbox(DockerEngine(), tmp_path / "ferramentas")
    b.ran = []
    monkeypatch.setattr(b, "ready", lambda image: image)
    monkeypatch.setattr("panel.toolbox.subprocess.run", lambda cmd, **k: (b.ran.append((cmd, k.get("env"))), subprocess.CompletedProcess(cmd, 0, "", ""))[1])
    return b


def test_the_image_follows_the_installed_version():
    assert Toolbox.tofu_image("OpenTofu v1.8.0") == "ghcr.io/opentofu/opentofu:1.8.0"
    assert Toolbox.tofu_image("Terraform v1.13.5") == "hashicorp/terraform:1.13.5"
    assert Toolbox.tofu_image("").startswith("ghcr.io/opentofu/opentofu:1.")


def test_git_runs_confined_and_a_login_of_this_machine_keeps_it_here(box, tmp_path):
    assert box.git(["fetch"], {}, tmp_path / "r", 10).returncode == 0
    cmd = box.ran[-1][0]
    assert cmd[:2] == ["docker", "run"] and GIT_IMAGE in cmd and "docker.sock" not in " ".join(cmd) and cmd[cmd.index("--network") + 1] == "bridge"
    assert [c for c in cmd if c.startswith("type=bind") and "readonly" not in c] == [f"type=bind,src={tmp_path / 'r'},dst={tmp_path / 'r'}"]
    (tmp_path / ".git-credentials").write_text("https://a:b@exemplo.com")
    assert box.git(["fetch"], {}, tmp_path / "r", 10) is None
    assert box.git(["fetch"], {"GIT_CONFIG_GLOBAL": "x"}, tmp_path / "r", 10)            # repositório de organização: o login daqui nunca vale


def test_a_proxy_that_only_answers_here_needs_the_network_of_the_machine(box, tmp_path, monkeypatch):
    monkeypatch.setenv("HTTPS_PROXY", "http://ana:senha@127.0.0.1:3128")
    box.git(["fetch"], {}, tmp_path, 10)
    cmd, env = box.ran[-1]
    assert cmd[cmd.index("--network") + 1] == "host" and "senha" not in " ".join(cmd) and "senha" in env["HTTPS_PROXY"]


def test_without_the_image_the_code_still_comes(box, tmp_path, monkeypatch):
    def missing(image):
        raise ToolError("sem internet")
    monkeypatch.setattr(box, "ready", missing)
    assert box.git(["fetch"], {}, tmp_path, 10) is None


def test_local_repositories_and_simulated_docker_stay_out(panel, repo, tmp_path, monkeypatch):
    assert not panel.tools.on and gitops.box is None
    repo.commit("um", **{"a.txt": "a"})

    class Never:
        def git(self, *a):
            raise AssertionError("um repositório local não vai para o container")
    monkeypatch.setattr(gitops, "box", Never())
    assert gitops.sync(str(repo.path), "", "main", tmp_path / "copia")["message"] == "um"
