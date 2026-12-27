#!/usr/bin/env bash
# Confere as telas (ui/): tipos, formatação e se o que está em panel/static/app é mesmo o resultado do código atual.
set -euo pipefail
cd "$(dirname "$0")/../ui"
command -v npm >/dev/null || { echo "Node não instalado: pulando a checagem das telas"; exit 0; }
[ -d node_modules ] || npm ci --no-audit --no-fund
npm run --silent check
npx prettier --check src --log-level warn
before=$(cat ../panel/static/app/*.js | sha256sum)
npm run --silent build >/dev/null 2>&1
[ "$before" = "$(cat ../panel/static/app/*.js | sha256sum)" ] || { echo "✘ panel/static/app estava desatualizado: rode 'make ui' e envie o resultado"; exit 1; }
echo "✔ Telas: tipos certos e compilado em dia"
