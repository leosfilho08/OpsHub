#!/usr/bin/env bash
# Confere as telas (ui/): tipos, formatação e se o que está em panel/static/app é mesmo o resultado do código atual.
set -euo pipefail
cd "$(dirname "$0")/../ui"
command -v npm >/dev/null || { echo "Node não instalado: pulando a checagem das telas"; exit 0; }
[ -d node_modules ] || npm ci --no-audit --no-fund
npm run --silent check
# valores que ainda não dizem o tipo: o número só pode baixar. Escreveu o tipo de alguns? Troque LOOSE pelo número novo
LOOSE=3378
loose=$(npx tsc -p . --noImplicitAny true | grep -c "error TS70" || true)
[ "$loose" -le "$LOOSE" ] || { echo "✘ $loose valores sem tipo nas telas, e o limite é $LOOSE. Escreva o tipo no que você criou (veja ui/src/core/types.ts)"; exit 1; }
[ "$loose" -eq "$LOOSE" ] || echo "  melhorou: agora são $loose valores sem tipo; atualize LOOSE em scripts/check-ui.sh"
npx prettier --check src --log-level warn
before=$(cat ../panel/static/app/*.js | sha256sum)
npm run --silent build >/dev/null 2>&1
[ "$before" = "$(cat ../panel/static/app/*.js | sha256sum)" ] || { echo "✘ panel/static/app estava desatualizado: rode 'make ui' e envie o resultado"; exit 1; }
echo "✔ Telas: tipos certos e compilado em dia"
