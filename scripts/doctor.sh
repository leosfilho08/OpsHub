#!/usr/bin/env bash
# Confere se a máquina está pronta para o laboratório. Não altera nada.
cd "$(dirname "$0")/.." || exit 1
export PATH="$PWD/.venv/bin:$PATH"
FAIL=0
ok()   { printf '  \033[32m✔\033[0m %s\n' "$*"; }
warn() { printf '  \033[33m!\033[0m %s\n' "$*"; }
bad()  { printf '  \033[31m✘\033[0m %s\n' "$*"; FAIL=1; }
need() { # comando "dica de instalação"
  if command -v "$1" >/dev/null 2>&1; then ok "$1: $("$1" --version 2>&1 | head -1)"; else bad "$1 não encontrado. $2"; fi
}

echo "Ferramentas"
need git "sudo dnf install git"
need make "sudo dnf install make"
need python3 "sudo dnf install python3"
need node "sudo dnf install nodejs"
need tofu "veja scripts/fedora-setup.sh"
need aws "rode: make setup (instala o AWS CLI dentro do .venv)"
need docker "sudo dnf install moby-engine"
if docker compose version >/dev/null 2>&1; then ok "docker compose: $(docker compose version | head -1)"
elif command -v docker-compose >/dev/null 2>&1; then ok "docker-compose: $(docker-compose version | head -1)"
else bad "docker compose não encontrado. sudo dnf install docker-compose"; fi

echo "Docker em execução"
if docker info >/dev/null 2>&1; then ok "daemon acessível sem sudo"
else
  bad "não consigo falar com o Docker. Verifique: systemctl status docker; e se seu usuário está no grupo docker (faça logout/login)"
fi

echo "Python"
if [ -x .venv/bin/python ] && .venv/bin/python -c "import pytest" 2>/dev/null; then ok ".venv com pytest"; else warn ".venv ausente: rode 'make setup'"; fi

echo "Portas livres (laboratório)"
for p in 4566 3000 3001 9090; do
  if ss -ltn 2>/dev/null | awk '{print $4}' | grep -q ":$p$"; then warn "porta $p já em uso"; else ok "porta $p livre"; fi
done

echo "SELinux"
if command -v getenforce >/dev/null 2>&1; then
  ok "modo: $(getenforce) (os compose do projeto já usam rótulos :z e label=disable onde necessário)"
fi

echo
if [ "$FAIL" -eq 0 ]; then echo "Tudo certo. Sugestão: make test && make app-local && make aws-up && make scale-test"; else echo "Há pendências acima."; fi
exit "$FAIL"
