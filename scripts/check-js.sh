#!/usr/bin/env bash
# Confere a sintaxe de todo o JavaScript do painel (sem build, sem dependências além do Node).
set -euo pipefail
cd "$(dirname "$0")/.."
command -v node >/dev/null || { echo "Node não instalado: pulando a checagem de JS"; exit 0; }
fail=0; total=0
while IFS= read -r f; do
  total=$((total + 1))
  node --input-type=module --check < "$f" || { echo "✘ $f"; fail=1; }      # módulos ES (import/export)
done < <(find panel/static/js -name '*.js' | sort)
# todo "import ... from './x.js'" precisa apontar para um arquivo que existe
while IFS=: read -r f target; do
  [ -f "$(dirname "$f")/$target" ] || { echo "✘ $f importa $target, que não existe"; fail=1; }
done < <(grep -rnoE "from '\./?[^']+'|from '\.\./[^']+'|^import '[^']+'" panel/static/js | sed -E "s/^([^:]+):[0-9]+:(from|import) '([^']+)'/\1:\3/")
[ "$fail" = 0 ] && echo "✔ JavaScript do painel: $total módulos sem erro de sintaxe"
exit $fail
