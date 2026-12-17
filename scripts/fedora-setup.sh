#!/usr/bin/env bash
# Prepara um Fedora (KDE ou outro) para rodar o laboratório da plataforma Terabits.
# Rode como usuário normal; o script pede sudo quando precisa. Pode ser executado várias vezes.
set -euo pipefail

if [ "$(id -u)" -eq 0 ]; then echo "Rode como usuário normal (sem sudo na frente)."; exit 1; fi
. /etc/os-release
[ "${ID:-}" = "fedora" ] || echo "AVISO: este script foi escrito para Fedora (detectado: ${ID:-desconhecido})."
say() { printf '\n== %s\n' "$*"; }

say "Pacotes básicos (git, make, python, node)"
sudo dnf install -y git make curl jq python3 python3-pip python3-cryptography nodejs npm

say "Docker"
if command -v docker >/dev/null 2>&1; then
  echo "docker já instalado: $(docker --version)"
else
  if rpm -q podman-docker >/dev/null 2>&1; then
    echo "O pacote podman-docker conflita com o Docker. Se quiser Docker de verdade, rode:"
    echo "  sudo dnf remove podman-docker   e execute este script de novo."
    exit 1
  fi
  sudo dnf install -y moby-engine docker-compose
fi
sudo systemctl enable --now docker
if ! id -nG "$USER" | grep -qw docker; then
  sudo usermod -aG docker "$USER"
  echo "IMPORTANTE: você entrou no grupo 'docker'. Faça logout/login (ou reinicie) antes de continuar."
fi

say "OpenTofu"
if ! command -v tofu >/dev/null 2>&1; then
  sudo dnf install -y opentofu || {
    echo "Não achei 'opentofu' no dnf; usando o instalador oficial (baixa e executa como root; confira antes se quiser)."
    curl -fsSL https://get.opentofu.org/install-opentofu.sh -o /tmp/install-opentofu.sh
    sudo sh /tmp/install-opentofu.sh --install-method rpm
  }
fi

say "Ambiente Python do projeto (.venv com pytest e AWS CLI)"
make -C "$(dirname "$0")/.." setup

say "Pronto. Próximo passo (depois de logout/login, se o grupo docker foi adicionado):  make doctor"
