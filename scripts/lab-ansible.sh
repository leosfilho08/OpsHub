#!/usr/bin/env bash
# Ensaia o playbook Ansible em um "servidor" Ubuntu em container.
#   scripts/lab-ansible.sh            # papéis seguros para container (common)
#   LAB_TAGS=common,docker scripts/lab-ansible.sh
#   scripts/lab-ansible.sh down       # remove o alvo
set -euo pipefail
cd "$(dirname "$0")/.."
COMPOSE="docker compose"; $COMPOSE version >/dev/null 2>&1 || COMPOSE="docker-compose"
CF="$COMPOSE -f lab/ansible-target/docker-compose.yml"
if [ "${1:-}" = "down" ]; then $CF down -v; rm -f ansible/inventory/hosts.ini; exit 0; fi

ANS=.venv-ansible/bin
[ -x "$ANS/ansible-playbook" ] || { echo "Rode antes: make ansible-setup"; exit 1; }
TAGS="${LAB_TAGS:-common}"

mkdir -p lab/.ssh
[ -f lab/.ssh/id_lab ] || ssh-keygen -q -t ed25519 -N "" -f lab/.ssh/id_lab
chmod 600 lab/.ssh/id_lab; chmod 644 lab/.ssh/id_lab.pub

echo "==> Subindo o alvo (Ubuntu 24.04 + systemd + SSH)"
$CF up -d --build
for i in $(seq 1 30); do
  ssh -q -i lab/.ssh/id_lab -p 2222 -o StrictHostKeyChecking=no -o UserKnownHostsFile=/dev/null \
      -o ConnectTimeout=2 ubuntu@127.0.0.1 true 2>/dev/null && break
  sleep 2; [ "$i" = 30 ] && { echo "SSH do alvo não respondeu"; exit 1; }
done

cat > ansible/inventory/hosts.ini <<EOT
[control]
tb-lab ansible_host=127.0.0.1 ansible_port=2222

[workers]

[all:vars]
ansible_user=ubuntu
ansible_ssh_private_key_file=$PWD/lab/.ssh/id_lab
ansible_ssh_common_args='-o StrictHostKeyChecking=no -o UserKnownHostsFile=/dev/null'
admin_cidr=0.0.0.0/0
EOT

export PATH="$PWD/$ANS:$PATH" ANSIBLE_HOST_KEY_CHECKING=False
# group_vars/all do playbook vence as variáveis do inventário; por isso o laboratório passa estes valores com -e.
LAB_VARS=(-e grafana_admin_password=lab-senha-123 -e admin_cidr=0.0.0.0/0 -e allow_open_ssh=true -e common_auditd=false -e common_sysctl_hardening=false)  # auditd e sysctl precisam do kernel, não rodam em container
cd ansible
echo "==> 1/3 Simulação (--check) com tags: $TAGS"
ansible-playbook playbooks/site.yml --tags "$TAGS" --check "${LAB_VARS[@]}" || \
  echo "(--check pode falhar em tarefas que dependem de pacotes ainda não instalados; siga para a execução real)"
echo "==> 2/3 Execução real"
ansible-playbook playbooks/site.yml --tags "$TAGS" "${LAB_VARS[@]}"
echo "==> 3/3 Idempotência (segunda execução deve dar changed=0)"
OUT=$(ansible-playbook playbooks/site.yml --tags "$TAGS" "${LAB_VARS[@]}" | tee /dev/stderr)
echo "$OUT" | grep -E "changed=0 .*failed=0" >/dev/null && echo "✅ idempotente" || echo "⚠️  houve mudanças na 2ª execução (veja acima)"

cd ..
echo "==> Conferindo o resultado dentro do alvo"
S="ssh -i lab/.ssh/id_lab -p 2222 -o StrictHostKeyChecking=no -o UserKnownHostsFile=/dev/null ubuntu@127.0.0.1"
$S "sudo sshd -T | grep -E '^(passwordauthentication|permitrootlogin)'"
$S "systemctl is-active fail2ban" || true
$S "sudo ufw status verbose | head -12" || echo "(UFW não funcionou no container: esperado em alguns kernels; teste em VM)"
echo "Para limpar: scripts/lab-ansible.sh down"
