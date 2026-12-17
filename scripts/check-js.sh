#!/usr/bin/env bash
# Confere a sintaxe de todo o JavaScript do painel (sem build, sem dependências além do Node).
set -euo pipefail
cd "$(dirname "$0")/.."
command -v node >/dev/null || { echo "Node não instalado: pulando a checagem de JS"; exit 0; }
fail=0
for f in panel/static/*.js; do
  node --check "$f" || { echo "✘ $f"; fail=1; }
done
[ "$fail" = 0 ] && echo "✔ JavaScript do painel: $(ls panel/static/*.js | wc -l) arquivos sem erro de sintaxe"
exit $fail
