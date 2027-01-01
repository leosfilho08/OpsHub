#!/usr/bin/env bash
# Prepara o Ubuntu dentro do WSL2 (Windows 10/11 + Docker Desktop) para o laboratório da Opsteira.
# Rode DENTRO do terminal do Ubuntu (WSL), como usuário normal.
set -euo pipefail
if [ "$(id -u)" -eq 0 ]; then echo "Rode como usuário normal (sem sudo na frente)."; exit 1; fi
say() { printf '\n== %s\n' "$*"; }

case "$(pwd)" in
  /mnt/*) echo "AVISO: o projeto está no disco do Windows ($(pwd)). Mova para o Linux (ex.: ~/opsteira-platform):"
          echo "  cp -r \"$(pwd)\" ~/ && cd ~/opsteira-platform"
          echo "É muito mais rápido, e evita problemas de permissão e de finais de linha."; exit 1;;
esac

say "Pacotes básicos"
. "$(dirname "${BASH_SOURCE[0]}")/apt.sh"; apt_update
sudo apt-get install -y git make curl jq ca-certificates unzip python3 python3-venv python3-pip python3-cryptography

say "Node.js (precisa de 20 ou superior)"
NODE_MAJOR=0; command -v node >/dev/null 2>&1 && NODE_MAJOR="$(node -v | sed 's/v\([0-9]*\).*/\1/')"
if [ "$NODE_MAJOR" -lt 20 ]; then
  curl -fsSL https://deb.nodesource.com/setup_22.x -o /tmp/nodesource_setup.sh
  sudo -E bash /tmp/nodesource_setup.sh
  sudo apt-get install -y nodejs
fi
node -v

say "Docker (vem do Docker Desktop)"
if docker info >/dev/null 2>&1; then
  echo "Docker acessível: $(docker --version)"
else
  echo "O Docker não respondeu aqui dentro do WSL. No Windows, abra o Docker Desktop e ative:"
  echo "  Settings > Resources > WSL Integration > (sua distribuição Ubuntu) > Apply & Restart"
  echo "Depois feche e reabra este terminal e rode o script de novo."
  exit 1
fi

say "OpenTofu"
if ! command -v tofu >/dev/null 2>&1; then
  curl -fsSL https://get.opentofu.org/install-opentofu.sh -o /tmp/install-opentofu.sh
  sudo sh /tmp/install-opentofu.sh --install-method deb
fi

say "Ambiente Python do projeto (.venv com pytest e AWS CLI)"
make -C "$(dirname "$0")/.." setup

say "Pronto. Rode:  make doctor"
