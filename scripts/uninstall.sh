#!/usr/bin/env bash
# Desinstala a Opsteira. Rode na pasta do projeto, como o usuário que instalou.
#   ./scripts/opsteira.sh uninstall          tira o painel e o monitoramento; aplicações, bancos e dados do painel ficam
#   ./scripts/opsteira.sh uninstall --tudo   apaga também as aplicações, os bancos, os volumes, os backups locais e os dados do painel
#   ./scripts/opsteira.sh uninstall --ver    só mostra o que cada opção tiraria (com --tudo, a lista completa)
# O Docker, os programas instalados pelo sistema e a pasta do projeto nunca são apagados: no fim aparece como tirar cada um.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
CUSTOM="${OPSTEIRA_HOME:-${OPSHUB_HOME:-}}"; STATE="${CUSTOM:-$HOME/.opsteira}"
OLD="opshub terabits"   # nomes antigos do projeto: quem instalou naquela época ainda tem a pasta, o serviço e a rede com eles
ANY="opsteira|${OLD// /|}"
for n in $OLD; do [ -f "$STATE/panel.env" ] || [ ! -f "$HOME/.$n/panel.env" ] || STATE="$HOME/.$n"; done
case "$STATE" in /|"$HOME"|"$HOME/"|"") printf 'OPSTEIRA_HOME aponta para uma pasta que não é só da Opsteira: %s\n' "$STATE" >&2; exit 1 ;; esac
ALL=0 LOOK=0
for a in "$@"; do case "$a" in --tudo) ALL=1 ;; --ver) LOOK=1 ;; *) sed -n '3,5p' "$0"; exit 1 ;; esac; done

say() { printf '\033[1;36m▸ %s\033[0m\n' "$*"; }
die() { printf '\033[1;31m✗ %s\033[0m\n' "$*" >&2; exit 1; }
show() { local title="$1"; shift; [ $# -eq 0 ] || { echo "  $title ($#):"; printf '    %s\n' "$@"; }; }
[ "$(id -u)" -ne 0 ] || [ -n "$CUSTOM" ] || die "Rode com o usuário que instalou, sem sudo na frente. O script pede a senha só onde precisa."

DOCKER=(docker)
if ! docker info >/dev/null 2>&1; then
  command -v docker >/dev/null || die "O Docker não está instalado; sem ele não dá para ver o que a Opsteira criou."
  sudo docker info >/dev/null 2>&1 || die "O Docker não está respondendo. Ligue-o (sudo systemctl start docker) e rode de novo."
  DOCKER=(sudo docker)
fi
d() { "${DOCKER[@]}" "$@"; }

# ── o que é da Opsteira ─────────────────────────────────────────────────────────────────────────────
# Só o nome não basta: outro programa pode ter um container «tb-…». Vale a rede do painel, o rótulo ou o Compose que ele criou.
mapfile -t MON < <(d ps -aq --filter "label=com.docker.compose.project.working_dir=$ROOT/monitoring" | xargs -r "${DOCKER[@]}" inspect -f '{{slice .Name 1}}')
mapfile -t OURS < <(d ps -aq | xargs -r "${DOCKER[@]}" inspect -f '{{slice .Name 1}} {{range $k, $v := .NetworkSettings.Networks}}rede:{{$k}} {{end}}{{range $k, $v := .Config.Labels}}{{if eq $k "com.docker.compose.project"}}projeto:{{$v}} {{else}}{{$k}} {{end}}{{end}}' \
  | grep -E "^tb-" | grep -E " (rede:($ANY|tb-org-|tb-app-|tb-testes)|projeto:tb-|($ANY)\.)" | cut -d' ' -f1)
volumes_of() { [ $# -eq 0 ] || d inspect -f '{{range .Mounts}}{{if eq .Type "volume"}}{{.Name}}{{"\n"}}{{end}}{{end}}' "$@" | grep . || true; }
folders_of() { [ $# -eq 0 ] || d inspect -f '{{range .Mounts}}{{if eq .Type "bind"}}{{.Source}}{{"\n"}}{{end}}{{end}}' "$@" | grep -E "/($ANY)/" | grep -v "^$STATE/" | sort -u || true; }
mapfile -t MONVOL < <(volumes_of "${MON[@]}" | sort -u)
mapfile -t VOL < <({ volumes_of "${OURS[@]}" | grep '^tb-' || true; d volume ls -q | grep -E '^tb-(vol-|db-|svc-|caddy-(data|config)$|trivy-cache$|pacotes-)' || true; } | sort -u)
mapfile -t NET < <({ d network ls --format '{{.Name}}' | grep -E "^($ANY|tb-(org|app)-.+|tb-testes)$" || true; for n in opsteira $OLD; do d network ls --filter "label=$n.custom=1" --format '{{.Name}}'; done; } | sort -u)
mapfile -t IMG < <(d image ls --format '{{.Repository}}:{{.Tag}}' | grep -E '^tb(-maquina|/[^:]+):' | grep -v ':<none>$' || true)
mapfile -t OUTSIDE < <(folders_of "${OURS[@]}"; volumes_of "${OURS[@]}" | grep -v '^tb-' | sort -u | sed 's/^/volume /' || true)         # um banco trazido de fora continua no volume que já tinha
mapfile -t UNITS < <(for n in opsteira $OLD; do [ ! -f "/etc/systemd/system/$n-panel.service" ] || echo "$n-panel"; done)
DATA=(); for x in "$STATE" "$ROOT/panel/data" "$HOME/.config/opsteira" "$HOME/.config/opshub"; do [ ! -e "$x" ] || DATA+=("$x"); done

echo
echo "Sai agora:"
show "Serviço do painel" "${UNITS[@]}"
show "Monitoramento" "${MON[@]}"
[ "$ALL" = 1 ] || [ $((${#UNITS[@]} + ${#MON[@]})) -gt 0 ] || echo "  nada: o painel e o monitoramento já não estão instalados"
if [ "$ALL" = 1 ]; then
  show "Aplicações, bancos e serviços" "${OURS[@]}"
  show "Volumes, com os dados deles" "${VOL[@]}" "${MONVOL[@]}"
  show "Imagens das aplicações" "${IMG[@]}"
  show "Redes" "${NET[@]}"
  show "Dados do painel: contas, histórico, senhas e backups locais" "${DATA[@]}"
else
  echo
  echo "Fica como está, e volta a aparecer no painel se você instalar de novo:"
  show "Aplicações, bancos e serviços, que continuam no ar" "${OURS[@]}"
  show "Dados do painel" "${DATA[@]}"
  echo "  Para apagar também isto: ./scripts/opsteira.sh uninstall --tudo"
fi
[ ${#OUTSIDE[@]} -eq 0 ] || { echo; show "Dados em outro lugar, que este script não apaga" "${OUTSIDE[@]}"; }
echo
[ "$LOOK" = 0 ] || exit 0

for p in $(pgrep -f 'python[0-9.]* -m panel' || true); do
  [ "$(readlink "/proc/$p/cwd" 2>/dev/null)" != "$ROOT" ] || [ ${#UNITS[@]} -gt 0 ] || die "O painel está aberto em um terminal (make panel). Feche com Ctrl+C e rode de novo."
done

if [ "$ALL" = 1 ]; then
  echo "Isto não tem volta. Se quiser guardar algo, responda não e copie antes, por exemplo: cp -r $STATE ~/copia-opsteira"
  read -r -p "Para apagar tudo, escreva APAGAR TUDO: " said || said=""
  [ "$said" = "APAGAR TUDO" ] || die "Nada foi alterado."
else
  read -r -p "Desinstalar o painel e o monitoramento? [s/N] " said || said=""
  case "$said" in s|S|sim|Sim|SIM) ;; *) die "Nada foi alterado." ;; esac
fi

# ── daqui para baixo, apaga ───────────────────────────────────────────────────────────────────────
for u in "${UNITS[@]}"; do
  say "Tirando o serviço $u"
  sudo systemctl disable --now "$u" >/dev/null 2>&1 || true
  sudo rm -f "/etc/systemd/system/$u.service"
done
[ ${#UNITS[@]} -eq 0 ] || sudo systemctl daemon-reload
left=0
gone() { "$@" >/dev/null 2>&1 || { left=1; echo "  não saiu: ${*: -1}"; }; }
if [ ${#MON[@]} -gt 0 ]; then
  say "Tirando o monitoramento"
  mapfile -t MONNET < <(d inspect -f '{{range $k, $v := .NetworkSettings.Networks}}{{$k}}{{"\n"}}{{end}}' "${MON[@]}" | grep -E '_default$' | sort -u || true)
  for c in "${MON[@]}"; do gone d rm -f "$c"; done
  for n in "${MONNET[@]}"; do gone d network rm "$n"; done
fi
if [ "$ALL" = 1 ]; then
  say "Apagando aplicações, bancos e volumes"
  for c in "${OURS[@]}"; do gone d rm -f "$c"; done
  for v in "${VOL[@]}" "${MONVOL[@]}"; do gone d volume rm "$v"; done
  for n in "${NET[@]}"; do gone d network rm "$n"; done
  for i in "${IMG[@]}"; do gone d image rm -f "$i"; done
  say "Apagando os dados do painel"
  for x in "${DATA[@]}"; do
    case "$x" in "$STATE"|"$ROOT/panel/data"|"$HOME/.config/opsteira"|"$HOME/.config/opshub") ;; *) continue ;; esac
    # há arquivos de containers, que pertencem ao root
    rm -rf -- "$x" 2>/dev/null || sudo rm -rf -- "$x"
  done
  rm -f "$ROOT/monitoring/panel.token"
fi

echo
if [ "$left" = 1 ]; then echo "  ⚠ Quase tudo saiu. O que está marcado acima ainda está em uso; rode de novo depois de fechar quem usa."; else echo "  ✔ Opsteira desinstalada."; fi
echo "  Para tirar o que sobrou, se você não usa em outra coisa:"
if [ "$ALL" = 1 ] || [ ! -e "$ROOT/panel/data" ]; then echo "    pasta do projeto ... rm -rf $ROOT"; fi
echo "    imagens baixadas ... docker image prune -a      (apaga toda imagem sem uso, também as de outros projetos)"
echo "    Docker ............. o guia do sistema: https://docs.docker.com/engine/install/ubuntu/#uninstall-docker-engine"
[ "$ALL" = 1 ] || echo "  Para voltar atrás: ./scripts/opsteira.sh install"
[ "$left" = 0 ]
