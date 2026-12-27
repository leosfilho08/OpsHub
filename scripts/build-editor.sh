#!/usr/bin/env bash
# Recompila o editor de código do painel (panel/static/vendor/editor.js) a partir de scripts/editor/. Só é preciso ao mudar o editor
# ou a versão dele: o arquivo pronto fica no repositório, e o painel não usa Node para rodar.
set -euo pipefail
cd "$(dirname "$0")/editor"
npm ci --ignore-scripts --no-audit --no-fund
node node_modules/esbuild/install.js
out=../../panel/static/vendor
npx esbuild editor.js --bundle --minify --format=iife --target=es2022 --legal-comments=none --outfile="$out/editor.js" --log-level=warning \
  --banner:js="/* CodeMirror 6 (MIT, veja LICENSE-codemirror.txt), compilado de scripts/editor/editor.js */"
{ echo "Editor de código do painel. Partes: $(node -p "const p=require('./package.json').dependencies; Object.keys(p).map(k=>k+' '+p[k]).join(', ')")."; echo; cat node_modules/@codemirror/state/LICENSE; } > "$out/LICENSE-codemirror.txt"
echo "✔ $(wc -c < "$out/editor.js") bytes, $(gzip -9 -c "$out/editor.js" | wc -c) comprimido"
