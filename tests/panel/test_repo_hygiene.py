"""O .gitignore precisa barrar estado, variáveis, inventários e chaves; e não pode esconder os exemplos versionados."""
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SECRET = ["infra/tofu/terraform.tfstate", "infra/tofu/terraform.tfstate.backup", "infra/tofu/envs/aws.tfvars", "infra/tofu/envs/prod.auto.tfvars", "infra/tofu/envs/x.tfvars.json",
          "infra/tofu/.terraform/providers/x", "infra/tofu/tfplan", "infra/tofu/outputs.json", "ansible/inventory/hosts.ini", "ansible/inventory/producao.yml", "ansible/vault-password.txt",
          ".env", ".env.prod", "deploy.pem", "chave.key", "id_rsa", "id_ed25519", "kubeconfig", "lab/.ssh/id", "panel/data/master.key", "panel/data/panel.db", "monitoring/panel.token", "dump.sqlite3"]
VERSIONED = [".env.example", "infra/tofu/envs/floci.tfvars", "infra/tofu/envs/aws.tfvars.example", "ansible/inventory/hosts.example.ini", "ansible/inventory/from-tofu.sh", "infra/tofu/.terraform.lock.hcl"]


@pytest.fixture
def gi(tmp_path):
    if not shutil.which("git"):
        pytest.skip("git ausente")
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    shutil.copy(ROOT / ".gitignore", tmp_path / ".gitignore")
    return tmp_path


def ignored(root, path):
    return subprocess.run(["git", "check-ignore", "-q", path], cwd=root).returncode == 0


@pytest.mark.parametrize("path", SECRET)
def test_secrets_are_ignored(gi, path):
    assert ignored(gi, path), path


@pytest.mark.parametrize("path", VERSIONED)
def test_examples_stay_versioned(gi, path):
    assert not ignored(gi, path), path
