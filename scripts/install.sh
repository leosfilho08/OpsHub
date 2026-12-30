#!/usr/bin/env bash
# Instalação em UM comando (Ubuntu 22.04+ / Debian 12+). Pode ser rodado de dois jeitos:
#   a) dentro de um clone já existente:   ./scripts/install.sh
#   b) só com este arquivo, e ele baixa o resto:   OPSHUB_REPO=<endereço do repositório> bash install.sh
# Variáveis opcionais: OPSHUB_REPO (url do git), OPSHUB_BRANCH (padrão develop), OPSHUB_DIR (padrão ~/opshub), OPSHUB_TOOLS=0 (não baixa as ferramentas opcionais).
# Rode como usuário comum (não root): o script pede sudo só onde precisa.
set -euo pipefail

REPO="${OPSHUB_REPO:-}"
BRANCH="${OPSHUB_BRANCH:-develop}"
DIR="${OPSHUB_DIR:-$HOME/opshub}"
say() { printf '\n\033[1;36m▶ %s\033[0m\n' "$*"; }
die() { printf '\n\033[1;31m✘ %s\033[0m\n' "$*" >&2; exit 1; }

[ "$(id -u)" -ne 0 ] || die "Não rode como root. Entre com seu usuário comum e rode de novo (o script usa sudo quando precisar)."
[ -r /etc/os-release ] && . /etc/os-release || die "Sistema não reconhecido."
case "${ID:-}:${ID_LIKE:-}" in
  ubuntu:*|debian:*|*:*debian*|*:*ubuntu*) ;;
  *) die "Este instalador cobre Ubuntu/Debian. Em outros sistemas veja docs/ (Fedora, WSL) ou rode scripts/opshub.sh à mão." ;;
esac
command -v sudo >/dev/null || die "sudo não encontrado."
command -v curl >/dev/null || sudo apt-get install -y curl >/dev/null

# 1) código: usa o clone atual ou baixa um novo
HERE="$(cd "$(dirname "${BASH_SOURCE[0]:-$0}")" 2>/dev/null && pwd || true)"
if [ -n "$HERE" ] && [ -f "$HERE/opshub.sh" ] && [ -d "$HERE/../panel" ]; then
  ROOT="$(cd "$HERE/.." && pwd)"
else
  command -v git >/dev/null || { say "Instalando o git"; sudo apt-get update -qq || say "Um repositório do apt falhou (acima); seguindo com os outros"; sudo apt-get install -y git >/dev/null; }
  if [ -d "$DIR/.git" ]; then
    say "Usando o clone existente em $DIR"
  else
    [ -n "$REPO" ] || die "Diga de onde baixar: OPSHUB_REPO=<endereço do repositório> (no GitHub, o botão Code copia o endereço)."
    say "Baixando o OpsHub para $DIR"
    git clone --depth 50 --branch "$BRANCH" "$REPO" "$DIR"
  fi
  ROOT="$DIR"
fi
cd "$ROOT"

# 2) instalação (Docker, serviço do painel, monitoramento) — o mesmo script de sempre
say "Instalando (pode pedir sua senha de sudo)"
./scripts/opshub.sh install

# 3) conferência final: o que ainda falta
say "Conferindo o ambiente"
./scripts/opshub.sh doctor || true

cat <<TXT

  Pronto. O endereço do painel e as senhas estão logo acima.
  Senhas: ./scripts/opshub.sh password      Atualizar: pelo painel (Diagnóstico → Atualização) ou ./scripts/opshub.sh update
  Para acessar de fora, use um túnel SSH ou o assistente de domínio/HTTPS do painel (por aplicação).
TXT
