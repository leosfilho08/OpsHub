#!/usr/bin/env bash
# Instalação em UM comando (Ubuntu 22.04+ / Debian 12+). Pode ser rodado de dois jeitos:
#   a) dentro de um clone já existente:   ./scripts/install.sh
#   b) direto da internet (clona sozinho): curl -fsSL https://raw.githubusercontent.com/leosfilho08/Terabits-software/main/scripts/install.sh | bash
# Variáveis opcionais: TERABITS_REPO (url do git), TERABITS_BRANCH (padrão main), TERABITS_DIR (padrão ~/terabits).
# Rode como usuário comum (não root): o script pede sudo só onde precisa.
set -euo pipefail

REPO="${TERABITS_REPO:-https://github.com/leosfilho08/Terabits-software.git}"
BRANCH="${TERABITS_BRANCH:-main}"
DIR="${TERABITS_DIR:-$HOME/terabits}"
say() { printf '\n\033[1;36m▶ %s\033[0m\n' "$*"; }
die() { printf '\n\033[1;31m✘ %s\033[0m\n' "$*" >&2; exit 1; }

[ "$(id -u)" -ne 0 ] || die "Não rode como root. Entre com seu usuário comum e rode de novo (o script usa sudo quando precisar)."
[ -r /etc/os-release ] && . /etc/os-release || die "Sistema não reconhecido."
case "${ID:-}:${ID_LIKE:-}" in
  ubuntu:*|debian:*|*:*debian*|*:*ubuntu*) ;;
  *) die "Este instalador cobre Ubuntu/Debian. Em outros sistemas veja docs/ (Fedora, WSL) ou rode scripts/terabits.sh à mão." ;;
esac
command -v sudo >/dev/null || die "sudo não encontrado."
command -v curl >/dev/null || sudo apt-get install -y curl >/dev/null

# 1) código: usa o clone atual ou baixa um novo
HERE="$(cd "$(dirname "${BASH_SOURCE[0]:-$0}")" 2>/dev/null && pwd || true)"
if [ -n "$HERE" ] && [ -f "$HERE/terabits.sh" ] && [ -d "$HERE/../panel" ]; then
  ROOT="$(cd "$HERE/.." && pwd)"
else
  command -v git >/dev/null || { say "Instalando o git"; sudo apt-get update -qq && sudo apt-get install -y git >/dev/null; }
  if [ -d "$DIR/.git" ]; then
    say "Usando o clone existente em $DIR"
  else
    say "Baixando o Terabits para $DIR"
    git clone --depth 50 --branch "$BRANCH" "$REPO" "$DIR"
  fi
  ROOT="$DIR"
fi
cd "$ROOT"

# 2) instalação (Docker, serviço do painel, monitoramento) — o mesmo script de sempre
say "Instalando (pode pedir sua senha de sudo)"
./scripts/terabits.sh install

# 3) conferência final: o que ainda falta
say "Conferindo o ambiente"
set -a; . "$HOME/.terabits/panel.env" 2>/dev/null || true; set +a
python3 -m panel doctor || true

cat <<TXT

  Pronto. Abra o painel em http://127.0.0.1:${PANEL_PORT:-8090}
  Senhas: ./scripts/terabits.sh password      Atualizar: pelo painel (Diagnóstico → Atualização) ou ./scripts/terabits.sh update
  Para acessar de fora, use um túnel SSH ou o assistente de domínio/HTTPS do painel (por aplicação).
TXT
