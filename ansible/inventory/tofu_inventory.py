#!/usr/bin/env python3
"""Inventário dinâmico do Ansible a partir das saídas do OpenTofu (infra/tofu): sem arquivo com IPs.
Uso:  ansible-playbook -i inventory/tofu_inventory.py playbooks/site.yml
Variáveis opcionais: TOFU (binário), ANSIBLE_SSH_USER (padrão ubuntu), ANSIBLE_SSH_KEY.
Só lê `tofu output`; nunca escreve nem imprime segredos."""
import json
import os
import subprocess
import sys
from pathlib import Path

TF_DIR = Path(__file__).resolve().parents[2] / "infra" / "tofu"


def out(name, raw=False):
    cmd = [os.environ.get("TOFU", "tofu"), "output", "-raw" if raw else "-json", name]
    r = subprocess.run(cmd, cwd=TF_DIR, capture_output=True, text=True, timeout=60)
    if r.returncode != 0:
        sys.exit(f"tofu output {name} falhou: {r.stderr.strip()[:200]}")
    return r.stdout.strip() if raw else json.loads(r.stdout)


def inventory():
    control = out("control_public_ip", raw=True)
    workers = out("worker_public_ips")
    inv = {"control": {"hosts": ["painel"]}, "workers": {"hosts": [f"worker{i}" for i in range(1, len(workers) + 1)]}, "_meta": {"hostvars": {"painel": {"ansible_host": control}}}}
    for i, ip in enumerate(workers, 1):
        inv["_meta"]["hostvars"][f"worker{i}"] = {"ansible_host": ip}
    inv["all"] = {"vars": {"ansible_user": os.environ.get("ANSIBLE_SSH_USER", "ubuntu"), "ansible_ssh_private_key_file": os.environ.get("ANSIBLE_SSH_KEY", "~/.ssh/id_ed25519")}}
    return inv


if __name__ == "__main__":
    if "--host" in sys.argv:
        print("{}")
    else:
        print(json.dumps(inventory()))
