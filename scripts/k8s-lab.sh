#!/usr/bin/env bash
# Laboratório Kubernetes da Opsteira: sobe/desce um cluster kind com Ingress NGINX.
# Pré-requisitos: Docker, kind e kubectl instalados.  Uso: scripts/k8s-lab.sh up|down|status
# Para mexer num cluster criado com outro nome (kind get clusters): K8S_LAB_NAME=<nome> scripts/k8s-lab.sh down
set -euo pipefail
cd "$(dirname "$0")/.."
NAME="${K8S_LAB_NAME:-opsteira}"
need() { command -v "$1" >/dev/null || { echo "✘ falta '$1' — veja o capítulo 12 do manual"; exit 1; }; }
case "${1:-status}" in
  up)
    need docker; need kind; need kubectl
    grep -qx "$NAME" <<<"$(kind get clusters 2>/dev/null)" || kind create cluster --name "$NAME" --config lab/k8s/kind-config.yaml
    # Ingress NGINX no formato recomendado pela documentação do kind (confira a URL na versão que for usar)
    kubectl --context "kind-$NAME" apply -f https://kind.sigs.k8s.io/examples/ingress/deploy-ingress-nginx.yaml
    kubectl --context "kind-$NAME" -n ingress-nginx wait --for=condition=ready pod -l app.kubernetes.io/component=controller --timeout=180s
    cat <<MSG

✔ Cluster pronto. No painel: Servidores → Adicionar cluster Kubernetes
    Nome: k8s-lab   Contexto: kind-$NAME   Namespace: opsteira
    Como enviar a imagem: kind load   Classe do Ingress: nginx
Depois crie uma aplicação escolhendo só "k8s-lab" em Servidores e faça o deploy.
MSG
    ;;
  down) need kind; kind delete cluster --name "$NAME" ;;
  status) need kubectl; kubectl --context "kind-$NAME" get nodes,pods -A 2>&1 | head -30 ;;
  *) echo "uso: $0 up|down|status"; exit 2 ;;
esac
