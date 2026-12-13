#!/usr/bin/env bash
# Teste do container da aplicação de exemplo, sem o painel: constrói a imagem, sobe,
# confere /health e /version e prova que BREAK=true derruba o health check (503).
set -euo pipefail
cd "$(dirname "$0")/.."
IMG=terabits/hello-api:local
OK_PORT=13000; BAD_PORT=13001
cleanup() { docker rm -f tb-hello-ok tb-hello-bad >/dev/null 2>&1 || true; }
trap cleanup EXIT
code() { curl -s -o /dev/null -w '%{http_code}' "http://127.0.0.1:$1$2" || true; }
wait_http() { for _ in $(seq 1 30); do [ "$(code "$1" /health)" != "000" ] && return 0; sleep 1; done; return 1; }
PASS=0; FAIL=0
check() { if [ "$2" = "$3" ]; then echo "  ✔ $1 ($3)"; PASS=$((PASS+1)); else echo "  ✘ $1: esperado $2, obtido $3"; FAIL=$((FAIL+1)); fi; }

echo "== Build da imagem"
docker build -q -t "$IMG" --build-arg APP_VERSION=sha-local apps/hello-api >/dev/null

echo "== Versão saudável"
docker run -d --name tb-hello-ok -p "$OK_PORT:3000" "$IMG" >/dev/null
wait_http "$OK_PORT" || { docker logs tb-hello-ok; exit 1; }
check "/health" 200 "$(code "$OK_PORT" /health)"
check "/version" sha-local "$(curl -s "http://127.0.0.1:$OK_PORT/version" | python3 -c 'import sys,json;print(json.load(sys.stdin)["version"])')"
check "usuário não-root" node "$(docker exec tb-hello-ok whoami)"

echo "== Versão defeituosa (BREAK=true): o health check precisa falhar"
docker run -d --name tb-hello-bad -e BREAK=true -p "$BAD_PORT:3000" "$IMG" >/dev/null
wait_http "$BAD_PORT" || { docker logs tb-hello-bad; exit 1; }
check "/health com BREAK" 503 "$(code "$BAD_PORT" /health)"

echo; echo "Resultado: $PASS OK, $FAIL falhas"
[ "$FAIL" -eq 0 ]
