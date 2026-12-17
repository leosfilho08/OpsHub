#!/usr/bin/env bash
# Gera o inventário do Ansible a partir das saídas do OpenTofu (infra/tofu).
# Uso: ./inventory/from-tofu.sh [chave_ssh] > inventory/hosts.ini
set -euo pipefail
cd "$(dirname "$0")/../../infra/tofu"
TOFU="${TOFU:-tofu}"
KEY="${1:-~/.ssh/id_ed25519}"
CTRL="$("$TOFU" output -raw control_public_ip)"
echo "[control]"; echo "painel ansible_host=$CTRL"
echo; echo "[workers]"
i=1; for ip in $("$TOFU" output -json worker_public_ips | python3 -c 'import sys,json;print(" ".join(json.load(sys.stdin)))'); do
  echo "worker$i ansible_host=$ip"; i=$((i+1)); done
echo; echo "[all:vars]"; echo "ansible_user=ubuntu"; echo "ansible_ssh_private_key_file=$KEY"; echo "admin_cidr=0.0.0.0/0"
