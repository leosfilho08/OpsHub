#!/usr/bin/env bash
# Teste de escalabilidade: sobe a plataforma no emulador AWS com 1 worker, escala para 3,
# volta para 1 e confirma, a cada passo, que a "AWS" tem o que o OpenTofu declarou.
#
# Pré-requisitos: emulador rodando em :4566 (docker compose -f infra/floci/docker-compose.yml up -d),
# OpenTofu (ou Terraform) e AWS CLI instalados.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
if [ -d "$ROOT/.venv/bin" ]; then PATH="$ROOT/.venv/bin:$PATH"; export PATH; fi
TF_DIR="$ROOT/infra/tofu"
TOFU="${TOFU:-tofu}"
ENDPOINT="${EMULATOR_ENDPOINT:-http://localhost:4566}"
export AWS_ACCESS_KEY_ID=test AWS_SECRET_ACCESS_KEY=test AWS_DEFAULT_REGION=us-east-1 AWS_PAGER=""
aws_() { aws --endpoint-url "$ENDPOINT" "$@"; }

TMP="$(mktemp -d)"; trap 'rm -rf "$TMP"' EXIT
ssh-keygen -q -t ed25519 -N '' -f "$TMP/key" >/dev/null
TF_VAR_ssh_public_key="$(cat "$TMP/key.pub")"; export TF_VAR_ssh_public_key

PASS=0; FAIL=0
check() { # descrição esperado obtido
  if [ "$2" = "$3" ]; then echo "  ✔ $1 ($3)"; PASS=$((PASS+1)); else echo "  ✘ $1: esperado $2, obtido $3"; FAIL=$((FAIL+1)); fi
}
apply() { # worker_count
  local t0=$SECONDS
  "$TOFU" -chdir="$TF_DIR" apply -auto-approve -input=false -var-file=envs/floci.tfvars -var "emulator_endpoint=$ENDPOINT" -var "worker_count=$1" >"$TMP/apply.log" 2>&1 \
    || { cat "$TMP/apply.log"; echo "apply falhou"; exit 1; }
  echo "  apply com worker_count=$1 em $((SECONDS-t0))s"
}
workers() { aws_ ec2 describe-instances --filters Name=tag:Role,Values=worker Name=instance-state-name,Values=pending,running --query 'length(Reservations[].Instances[])' --output text; }
targets() { aws_ elbv2 describe-target-health --target-group-arn "$("$TOFU" -chdir="$TF_DIR" output -raw target_group_arn)" --query 'length(TargetHealthDescriptions)' --output text; }

echo "== Verificando emulador em $ENDPOINT"
aws_ s3 ls >/dev/null || { echo "Emulador indisponível. Suba com: make aws-up"; exit 2; }

echo "== Inicializando OpenTofu"
"$TOFU" -chdir="$TF_DIR" init -input=false >/dev/null

echo "== Passo 1: plataforma com 1 worker"
apply 1
check "workers em execução" 1 "$(workers)"
check "alvos no balanceador" 1 "$(targets)"
check "servidor de controle (painel)" 1 "$(aws_ ec2 describe-instances --filters Name=tag:Role,Values=control Name=instance-state-name,Values=pending,running --query 'length(Reservations[].Instances[])' --output text)"
check "bucket de backups" "$("$TOFU" -chdir="$TF_DIR" output -raw backup_bucket)" "$(aws_ s3api list-buckets --query "Buckets[?Name=='$("$TOFU" -chdir="$TF_DIR" output -raw backup_bucket)'].Name | [0]" --output text)"
# shellcheck disable=SC2016  # as crases são literal do JMESPath, não do shell
check "repositório ECR" "opsteira/apps" "$(aws_ ecr describe-repositories --query 'repositories[?repositoryName==`opsteira/apps`].repositoryName | [0]' --output text)"

echo "== Passo 2: escala horizontal para 3 workers"
apply 3
check "workers em execução" 3 "$(workers)"
check "alvos no balanceador" 3 "$(targets)"

echo "== Passo 3: reduz para 1 worker"
apply 1
check "workers em execução" 1 "$(workers)"
check "alvos no balanceador" 1 "$(targets)"

echo "== Passo 4: idempotência (aplicar de novo não deve mudar nada)"
"$TOFU" -chdir="$TF_DIR" plan -detailed-exitcode -input=false -var-file=envs/floci.tfvars -var "emulator_endpoint=$ENDPOINT" -var "worker_count=1" >/dev/null && RC=0 || RC=$?
check "plano sem diferenças (exit 0)" 0 "$RC"

echo "== Limpeza"
"$TOFU" -chdir="$TF_DIR" destroy -auto-approve -input=false -var-file=envs/floci.tfvars -var "emulator_endpoint=$ENDPOINT" >/dev/null 2>&1
check "instâncias restantes após destroy" 0 "$(aws_ ec2 describe-instances --filters Name=instance-state-name,Values=pending,running --query 'length(Reservations[].Instances[])' --output text)"

echo; echo "Resultado: $PASS verificações OK, $FAIL falhas"
[ "$FAIL" -eq 0 ]
