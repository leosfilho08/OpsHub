#!/usr/bin/env bash
# Opsteira — instala e controla TUDO com um comando (Ubuntu 22.04 / 24.04 / 26.04 LTS).
#   ./scripts/opsteira.sh install   instala Docker/Python/git, cria senhas e sobe painel + Prometheus + Alertmanager + Grafana
#   ./scripts/opsteira.sh up|down|restart|status|logs [serviço]|password|doctor|update|lan on|lan off|uninstall   (lan = abre o painel no IP desta máquina, por HTTPS; update = instala a versão nova e reinicia o painel)
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
STATE="${OPSTEIRA_HOME:-${OPSHUB_HOME:-$HOME/.opsteira}}"
UNIT=opsteira-panel
# Quem instalou quando o projeto tinha outro nome continua com a pasta e o serviço que já tem: nada é movido nem recriado.
OLD="opshub terabits"      # do mais novo para o mais antigo
for n in $OLD; do [ -f "$STATE/panel.env" ] || [ ! -f "$HOME/.$n/panel.env" ] || STATE="$HOME/.$n"; done
for n in $OLD; do [ ! -f "/etc/systemd/system/$n-panel.service" ] || { UNIT="$n-panel"; break; }; done
ENVF="$STATE/panel.env"
PORT="${PANEL_PORT:-8090}"
say() { printf '\033[1;36m▸ %s\033[0m\n' "$*"; }
die() { printf '\033[1;31m✗ %s\033[0m\n' "$*" >&2; exit 1; }
compose() { (cd "$ROOT/monitoring" && GRAFANA_ADMIN_PASSWORD="$(. "$ENVF"; echo "$GRAFANA_ADMIN_PASSWORD")" docker compose "$@"); }
rand() { openssl rand -base64 24 | tr -d '/+=' | cut -c1-20; }

need_user() { [ "$(id -u)" -ne 0 ] || die "Rode como usuário normal (o script usa sudo quando precisa)."; }

install_deps() {
  . /etc/os-release; case " $ID ${ID_LIKE:-} " in *" ubuntu "*|*" debian "*) ;; *) die "Pensado para Ubuntu/Debian." ;; esac   # no Debian, o ID_LIKE não existe
  say "Instalando dependências (git, python3, openssl, curl, make)"
  . "$ROOT/scripts/apt.sh"; apt_update
  sudo apt-get install -y git make curl jq openssl ca-certificates python3 python3-venv python3-cryptography openssh-client \
    || die "o apt não instalou os pacotes acima. Corrija o erro que ele mostrou (sudo apt update ajuda a ver) e rode de novo."
  if ! command -v docker >/dev/null; then
    say "Instalando Docker"
    if ! (curl -fsSL https://get.docker.com | sudo sh); then
      say "O instalador oficial do Docker não terminou (o motivo está acima). Usando os pacotes do Ubuntu"
      sudo apt-get install -y docker.io docker-compose-v2
    fi
  fi
  docker compose version >/dev/null 2>&1 || sudo apt-get install -y docker-compose-v2 || sudo apt-get install -y docker-compose-plugin
  sudo systemctl enable --now docker
  grep -qw docker <<<"$(id -nG "$USER")" || { sudo usermod -aG docker "$USER"; say "Você entrou no grupo docker; usando sudo -g docker neste primeiro run"; NEED_RELOGIN=1; }
}

# O painel não liga sem ela: é o que cifra os segredos guardados
need_crypto() {
  /usr/bin/python3 -c 'from cryptography.hazmat.primitives.ciphers.aead import AESGCM' 2>/dev/null && return 0
  say "Instalando a biblioteca de criptografia do Python (python3-cryptography)"
  if command -v apt-get >/dev/null; then sudo apt-get install -y python3-cryptography; else sudo dnf install -y python3-cryptography; fi \
    || die "não consegui instalar o python3-cryptography; o painel que está no ar não foi alterado."
}

# FastAPI e companhia, na pasta de dados e sem sudo. A partida faria isto sozinha; aqui a pessoa vê o andamento e o erro na hora
need_libs() { (set -a; . "$ENVF"; set +a; cd "$ROOT" && python3 -m panel libs); }

docker_cmd() { if docker info >/dev/null 2>&1; then "$@"; else sudo "$@"; fi; }   # grupo docker só vale em novas sessões; até lá usa sudo

bridge_ip() {
  local ip; ip="$(sudo docker network inspect bridge -f '{{(index .IPAM.Config 0).Gateway}}' 2>/dev/null | head -n1 | tr -d '[:space:]')"
  [[ "$ip" =~ ^[0-9]+\.[0-9]+\.[0-9]+\.[0-9]+$ ]] && echo "$ip" || echo 172.17.0.1
}

make_env() {
  mkdir -p "$STATE"; chmod 700 "$STATE"
  if [ ! -f "$ENVF" ] && [ -d "$STATE/data" ]; then say "Senhas novas: limpando dados antigos do painel"; rm -rf "$STATE/data"; fi
  if [ -f "$ENVF" ] && (set -a; . "$ENVF") >/dev/null 2>&1; then
    # senhas de uma instalação anterior à rede local: quem instala de novo recebe o IP da máquina. Quem fechou pela tela ou com «lan off» continua fechado
    grep -q '^PANEL_LAN=' "$ENVF" || echo "PANEL_LAN=${PANEL_LAN:-1}" >> "$ENVF"
    return
  fi
  [ -f "$ENVF" ] && say "Arquivo de configuração inválido; recriando"
  say "Gerando senhas em $ENVF (somente você lê)"
  local admin graf bip; bip="$(bridge_ip)"; admin="$(rand)Aa1"; graf="$(rand)"
  umask 077
  cat > "$ENVF" <<ENV
PANEL_DATA=$STATE/data
PANEL_BIND=${PANEL_BIND:-127.0.0.1}
PANEL_LAN=${PANEL_LAN:-1}
PANEL_PORT=$PORT
PANEL_ADMIN_USER=admin
PANEL_ADMIN_PASSWORD=$admin
PANEL_METRICS_BIND=$bip
PANEL_METRICS_PORT=9101
PANEL_GRAFANA_URL=http://127.0.0.1:3001
PANEL_PROMETHEUS_URL=http://127.0.0.1:9090
PANEL_ALERTMANAGER_URL=http://127.0.0.1:9093
PANEL_PUBLIC_URL=${PANEL_PUBLIC_URL:-http://127.0.0.1:$PORT}
GRAFANA_ADMIN_PASSWORD=$graf
ENV
  mkdir -p "$STATE/data"
}

write_unit() {
  say "Registrando o serviço $UNIT (inicia junto com o computador)"
  sudo tee /etc/systemd/system/$UNIT.service >/dev/null <<UNITF
[Unit]
Description=Opsteira
After=network-online.target docker.service
Wants=network-online.target docker.service

[Service]
User=$USER
Group=docker
WorkingDirectory=$ROOT
EnvironmentFile=$ENVF
ExecStart=/usr/bin/python3 -m panel
Restart=on-failure
RestartSec=3
KillSignal=SIGTERM
KillMode=process
TimeoutStopSec=40
NoNewPrivileges=true
PrivateTmp=true

[Install]
WantedBy=multi-user.target
UNITF
  sudo systemctl daemon-reload
  sudo systemctl enable $UNIT >/dev/null
}

wait_http() { for _ in $(seq 1 40); do curl -fsS "$1" >/dev/null 2>&1 && return 0; sleep 1; done; return 1; }

# As ferramentas opcionais (Trivy, Gitleaks, Semgrep, Ansible, OpenTofu…): quem baixa é o painel, depois de abrir, sem segurar a instalação
ask_tools() { [ "${OPSTEIRA_TOOLS:-${OPSHUB_TOOLS:-1}}" = 0 ] || touch "$STATE/data/instalar-ferramentas"; }

up() {
  [ -f "$ENVF" ] || die "Rode primeiro: ./scripts/opsteira.sh install"
  need_crypto
  need_libs || die "o painel que está no ar não foi alterado."
  grep -q '^KillMode=process' /etc/systemd/system/$UNIT.service || write_unit      # serviço registrado por uma versão antiga
  say "Subindo o painel"
  touch "$STATE/data/rotinas-ficam"          # só reinicia: o que está sendo publicado continua (panel/routines.py)
  sudo systemctl restart $UNIT
  wait_http "http://127.0.0.1:$PORT/" || die "Painel não respondeu. Veja: ./scripts/opsteira.sh logs"
  say "Gerando o token de métricas e subindo Prometheus, Alertmanager, Grafana, cAdvisor e node-exporter"
  (set -a; . "$ENVF"; set +a; cd "$ROOT" && python3 -m panel metrics-token monitoring/panel.token >/dev/null)
  docker_cmd bash -c "$(declare -f compose rand); ROOT='$ROOT'; ENVF='$ENVF'; compose up -d && compose restart prometheus alertmanager"   # reiniciar aplica prometheus.yml e alerts.yml novos: o 'up' não percebe mudança dentro deles
  summary
}

panel_cli() { (set -a; . "$ENVF"; set +a; cd "$ROOT" && python3 -m panel "$@"); }

# O painel no IP da máquina, por HTTPS (panel/lan.py). Vazio quando está fechado ou quando o IP é da internet
lan_url() {
  local url; url="$(panel_cli lan url 2>/dev/null | tail -n1)" || true
  [ -n "$url" ] || return 0
  for _ in $(seq 1 20); do curl -fsSk "$url/healthz" >/dev/null 2>&1 && { echo "$url"; return 0; }; sleep 1; done
}

# Por que o painel não está no IP da máquina, em uma frase
lan_closed() {
  local said; said="$(panel_cli lan url 2>&1 | tail -n1)" || true
  case "$said" in
    https://*) echo "O painel devia abrir em $said, mas não respondeu ali. Veja: ./scripts/opsteira.sh logs"; return ;;
    ?*) echo "Não consegui saber o IP da máquina: $said"; return ;;
  esac
  said="$(panel_cli lan 2>/dev/null | grep '^O painel só abre' | tail -n1)" || true
  case "$said" in
    *"nesta máquina: "*) echo "$said" ;;
    *) echo "O painel só abre nesta máquina, porque a rede local está desligada. Para abrir no IP dela, por HTTPS: ./scripts/opsteira.sh lan on" ;;
  esac
}

# O firewall do Ubuntu, quando ligado, barra os outros aparelhos: quem abre a porta é a pessoa
firewall_hint() {
  grep -q '^Status: active' <<<"$(sudo ufw status 2>/dev/null)" || return 0
  local net; net="$(ip -o -4 route show scope link 2>/dev/null | awk -v ip="$1" '$0 ~ "src " ip "( |$)" {print $1; exit}')"
  echo "  O firewall está ligado. Para os outros aparelhos entrarem: sudo ufw allow from ${net:-192.168.0.0/16} to any port $PORT,3001 proto tcp"
}

summary() {
  . "$ENVF"
  local lan base graf; lan="$(lan_url)"; base="${lan:-http://127.0.0.1:$PORT}"; graf="http://127.0.0.1:3001"
  [ -z "$lan" ] || graf="${lan%:*}:3001"
  cat <<TXT

  ✔ Tudo no ar
    Painel ........ $base     usuário: admin   senha: $PANEL_ADMIN_PASSWORD
    Grafana ....... $graf     usuário: admin   senha: $GRAFANA_ADMIN_PASSWORD
    Prometheus e Alertmanager não têm senha: só abrem nesta máquina, em http://127.0.0.1:9090 e http://127.0.0.1:9093
  O painel está baixando, em segundo plano, o que a primeira publicação usa e as ferramentas opcionais. O andamento aparece em Diagnóstico.
  Senhas ficam em $ENVF (./scripts/opsteira.sh password mostra de novo).
TXT
  if [ -n "$lan" ]; then
    lan="${lan#https://}"
    echo "  Esses endereços abrem em qualquer aparelho da sua rede. Nesta máquina também serve http://127.0.0.1:$PORT."
    echo "  Na primeira vez o navegador avisa que não conhece o certificado: ele é criado aqui. Para tirar o aviso, veja Rede, Domínios, no painel."
    firewall_hint "${lan%:*}"
  else
    echo "  $(lan_closed)"
  fi
}

case "${1:-help}" in
  install)
    need_user; NEED_RELOGIN=0
    install_deps; make_env; write_unit; ask_tools; up
    [ "$NEED_RELOGIN" = 1 ] && say "Feche e reabra a sessão uma vez para o grupo docker valer em novos terminais." || true ;;
  up) need_user; up ;;
  down) need_user; sudo systemctl stop $UNIT || true; docker_cmd bash -c "$(declare -f compose); ROOT='$ROOT'; ENVF='$ENVF'; compose down" ;;
  restart) "$0" down; "$0" up ;;
  status)
    systemctl is-active $UNIT | sed 's/^/painel: /'; docker_cmd docker ps --format 'table {{.Names}}\t{{.Status}}\t{{.Ports}}' | grep -E 'NAMES|monitoring|tb-' || true ;;
  logs) if [ -n "${2:-}" ]; then docker_cmd docker logs -f --tail 100 "$(docker_cmd docker ps --format '{{.Names}}' | grep "$2" | head -1)"; else journalctl -u $UNIT -f -n 100; fi ;;
  reset) need_user; say "Apagando os dados do painel (usuários, apps, histórico) e recriando"; sudo systemctl stop $UNIT || true; rm -rf "$STATE/data"; mkdir -p "$STATE/data"; up ;;
  doctor) [ -f "$ENVF" ] || die "Rode primeiro: ./scripts/opsteira.sh install"; set -a; . "$ENVF"; set +a; cd "$ROOT"
    # logo depois de instalar, a sessão aberta ainda não vale o grupo docker (o painel, que é um serviço, já vale): confere com ele
    if ! docker info >/dev/null 2>&1 && id -nG "$USER" | grep -qw docker && command -v sg >/dev/null; then sg docker -c "python3 -m panel doctor"; else python3 -m panel doctor; fi ;;
  lan)
    need_user; [ -f "$ENVF" ] || die "Rode primeiro: ./scripts/opsteira.sh install"
    panel_cli lan "${2:-}" || exit 1
    lan="$(lan_url)"; [ -z "$lan" ] || { lan="${lan#https://}"; firewall_hint "${lan%:*}"; } ;;
  uninstall) shift; exec bash "$ROOT/scripts/uninstall.sh" "$@" ;;
  password) . "$ENVF"; echo "painel  admin / $PANEL_ADMIN_PASSWORD"; echo "grafana admin / $GRAFANA_ADMIN_PASSWORD" ;;
  update)
    need_user; need_crypto; cd "$ROOT"
    b="$(git rev-parse --abbrev-ref HEAD)"
    [ "$b" != "HEAD" ] || die "esta pasta está em 'HEAD solto' (sem branch); rode: git checkout develop"
    say "Procurando versão nova em origin/$b"
    git fetch --quiet --force --tags origin "$b" || die "não consegui consultar o repositório de origem (sem internet ou sem acesso?)"
    [ -z "$(git status --porcelain)" ] || die "há alterações locais nesta pasta; guarde-as (git stash) e rode de novo. O painel roda direto desta pasta."
    plan="$(set -a; . "$ENVF"; set +a; python3 -m panel next-version)" || die "não consegui ler as versões deste repositório"
    ref="$(head -n 1 <<<"$plan")"
    if [ -z "$ref" ]; then say "$(tail -n +2 <<<"$plan"). Reiniciando o painel para garantir que roda o que está no disco."
    else
      say "O que muda:"; tail -n +2 <<<"$plan"
      old="$(git rev-parse HEAD)"
      git merge --ff-only "$ref" || die "não é um avanço simples (há commits locais ou o histórico mudou); nada foi alterado."
      say "Ensaiando a versão nova com uma cópia do banco (o painel continua no ar)"
      (set -a; . "$ENVF"; set +a; python3 -m panel trial "$old") || { git reset --quiet --hard "$old"; die "a versão nova não abriu; a de antes continua no ar, sem mudança."; }
    fi
    "$0" up ;;
  *) sed -n '2,4p' "$0" ;;
esac
