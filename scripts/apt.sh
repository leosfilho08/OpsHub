# shellcheck shell=bash
# Usado pelos scripts de instalação (source). Quem chama define as cores; aqui só a lista de pacotes.
# Um repositório de outro programa com problema (chave que falta, endereço fora do ar) faz o `apt-get update` falhar,
# mesmo com os outros atualizados. Isso não impede instalar a Opsteira: avisa qual é e segue. Quem para é a instalação, se faltar pacote.
apt_update() {
  local log bad; log="$(mktemp)"
  if sudo apt-get update -y 2>&1 | tee "$log"; then rm -f "$log"; return 0; fi
  bad="$(grep -E '^(E|Err|Erro)[: ]' "$log" | grep -oE "https?://[^ '\"]+" | sort -u || true)"
  rm -f "$log"
  printf '\n\033[1;33m⚠ O apt não conseguiu atualizar tudo. A instalação continua com os outros repositórios.\033[0m\n'
  [ -z "$bad" ] || { echo "  Com problema:"; sed 's/^/    /' <<<"$bad"; }
  printf '  Nenhum repositório foi alterado. O motivo está nas linhas acima; para conferir depois: sudo apt update\n\n'
}
