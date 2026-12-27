#!/usr/bin/env bash
# Roda os workflows do GitHub Actions no seu computador com "act".
#   scripts/pipeline-local.sh list
#   scripts/pipeline-local.sh platform panel     # workflow platform-ci, job panel
#   scripts/pipeline-local.sh app test           # app-ci-cd, job test (build/deploy não rodam local)
set -euo pipefail
cd "$(dirname "$0")/.."
command -v act >/dev/null || { echo "Instale o act: https://nektosact.com (Fedora: 'sudo dnf install act-cli' ou binário do GitHub; WSL: curl -s https://raw.githubusercontent.com/nektos/act/master/install.sh | sudo bash)"; exit 1; }
case "${1:-list}" in
  list) act -l ;;
  platform) act -W .github/workflows/platform-ci.yml -j "${2:?informe o job: panel|iac|monitoring|shell|ansible}" -P ubuntu-latest=catthehacker/ubuntu:act-latest ;;
  app) act -W .github/workflows/app-ci-cd.yml -j "${2:-test}" -P ubuntu-latest=catthehacker/ubuntu:act-latest ;;
  *) echo "uso: $0 list | platform <job> | app <job>"; exit 2 ;;
esac
