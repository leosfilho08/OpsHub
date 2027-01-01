#!/usr/bin/env bash
# Instalação em UM comando (Ubuntu 22.04+ / Debian 12+). Pode ser rodado de dois jeitos:
#   a) dentro de um clone já existente:   ./scripts/install.sh
#   b) só com este arquivo, e ele baixa o resto:   OPSTEIRA_REPO=<endereço do repositório> bash install.sh
# Variáveis opcionais: OPSTEIRA_REPO (url do git), OPSTEIRA_BRANCH (padrão develop), OPSTEIRA_DIR (padrão ~/opsteira), OPSTEIRA_TOOLS=0 (não baixa as ferramentas opcionais).
# Rode como usuário comum (não root): o script pede sudo só onde precisa.
set -euo pipefail

REPO="${OPSTEIRA_REPO:-${OPSHUB_REPO:-}}"
BRANCH="${OPSTEIRA_BRANCH:-${OPSHUB_BRANCH:-develop}}"
DIR="${OPSTEIRA_DIR:-${OPSHUB_DIR:-$HOME/opsteira}}"
[ -d "$DIR/.git" ] || [ ! -f "$HOME/opshub/scripts/opshub.sh" ] || DIR="$HOME/opshub"      # instalado quando o projeto tinha outro nome: continua na mesma pasta
say() { printf '\n\033[1;36m▶ %s\033[0m\n' "$*"; }
die() { printf '\n\033[1;31m✘ %s\033[0m\n' "$*" >&2; exit 1; }

[ "$(id -u)" -ne 0 ] || die "Não rode como root. Entre com seu usuário comum e rode de novo (o script usa sudo quando precisar)."
[ -r /etc/os-release ] && . /etc/os-release || die "Sistema não reconhecido."
case "${ID:-}:${ID_LIKE:-}" in
  ubuntu:*|debian:*|*:*debian*|*:*ubuntu*) ;;
  *) die "Este instalador cobre Ubuntu/Debian. Em outros sistemas veja docs/ (Fedora, WSL) ou rode scripts/opsteira.sh à mão." ;;
esac
command -v sudo >/dev/null || die "sudo não encontrado."
command -v curl >/dev/null || sudo apt-get install -y curl >/dev/null

# 1) código: usa o clone atual ou baixa um novo
HERE="$(cd "$(dirname "${BASH_SOURCE[0]:-$0}")" 2>/dev/null && pwd || true)"
if [ -n "$HERE" ] && [ -f "$HERE/opsteira.sh" ] && [ -d "$HERE/../panel" ]; then
  ROOT="$(cd "$HERE/.." && pwd)"
else
  command -v git >/dev/null || { say "Instalando o git"; sudo apt-get update -qq || say "Um repositório do apt falhou (acima); seguindo com os outros"; sudo apt-get install -y git >/dev/null; }
  if [ -d "$DIR/.git" ]; then
    say "Usando o clone existente em $DIR"
  else
    [ -n "$REPO" ] || die "Diga de onde baixar: OPSTEIRA_REPO=<endereço do repositório> (no GitHub, o botão Code copia o endereço)."
    say "Baixando a Opsteira para $DIR"
    git clone --depth 50 --branch "$BRANCH" "$REPO" "$DIR"
  fi
  ROOT="$DIR"
fi
cd "$ROOT"

# 2) instalação (Docker, serviço do painel, monitoramento) — o mesmo script de sempre
say "Instalando (pode pedir sua senha de sudo)"
./scripts/opsteira.sh install

# 3) conferência final: o que ainda falta
say "Conferindo o ambiente"
./scripts/opsteira.sh doctor || true

cat <<TXT

  Pronto. O endereço do painel e as senhas estão logo acima.
  Senhas: ./scripts/opsteira.sh password      Atualizar: pelo painel (Diagnóstico → Atualização) ou ./scripts/opsteira.sh update
  Para acessar de fora, use um túnel SSH ou o assistente de domínio/HTTPS do painel (por aplicação).
TXT
