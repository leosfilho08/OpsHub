#!/usr/bin/env bash
# O projeto mudou de nome e o comando agora é ./scripts/opsteira.sh. Este arquivo fica para quem ainda usa o antigo, e é por ele que
# uma instalação anterior termina a atualização.
exec bash "$(dirname "${BASH_SOURCE[0]}")/opsteira.sh" "$@"
