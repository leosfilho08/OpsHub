#!/usr/bin/env bash
# Prepara uma Ubuntu 22.04/24.04 "limpa" (VM ou segunda distro do WSL) com Docker NATIVO,
# Python, Node 22, OpenTofu e ferramentas. Use quando o Docker Desktop atrapalhar.
set -euo pipefail
[ "$(id -u)" -eq 0 ] && { echo "Rode como usuário normal (ele usa sudo quando precisa)."; exit 1; }
. /etc/os-release; [ "$ID" = ubuntu ] || { echo "Este script é para Ubuntu."; exit 1; }
[ "$(ps -p 1 -o comm=)" = systemd ] || { echo "systemd inativo. No WSL: sudo sh -c 'printf \"[boot]\nsystemd=true\n\" > /etc/wsl.conf' e depois 'wsl --shutdown' no PowerShell."; exit 1; }

. "$(dirname "${BASH_SOURCE[0]}")/apt.sh"; apt_update
sudo apt-get install -y git make curl unzip jq openssl ca-certificates python3 python3-venv python3-pip python3-cryptography openssh-server

if ! command -v docker >/dev/null; then
  curl -fsSL https://get.docker.com | sudo sh
fi
sudo systemctl enable --now docker ssh
sudo usermod -aG docker "$USER"

if ! command -v node >/dev/null || [ "$(node -p 'process.versions.node.split(".")[0]')" -lt 22 ]; then
  curl -fsSL https://deb.nodesource.com/setup_22.x | sudo -E bash -
  sudo apt-get install -y nodejs
fi
if ! command -v tofu >/dev/null; then
  curl -fsSL https://get.opentofu.org/install-opentofu.sh -o /tmp/install-tofu.sh
  sh /tmp/install-tofu.sh --install-method deb || echo "OpenTofu não instalou; só o scale-test depende dele."
fi
echo
echo "Pronto. Feche e reabra o terminal (para o grupo docker valer) e rode:"
echo "  cd ~/opsteira-platform && make setup && make doctor && make panel"
