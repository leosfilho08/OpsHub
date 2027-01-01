# Instalação

O painel precisa de **Python 3.10 ou mais novo, Docker e git**. Para só conhecer as telas, sem Docker, veja a demonstração no [guia rápido](GUIA-RAPIDO.md).

## 1. Ubuntu ou Debian, com um comando

Vale para Ubuntu 22.04 ou mais novo e Debian 12 ou mais novo, com um usuário comum (não o root).

```bash
git clone -b develop <endereço do repositório> opsteira && cd opsteira      # o botão Code do GitHub copia o endereço
./scripts/install.sh
```

Não precisa de conta no GitHub. Se usar uma cópia privada, rode antes `gh auth login` (pacote `gh`) com uma conta que tenha acesso. O passo a passo com imagens, inclusive para Windows, está no [README](../README.md#instalar-na-sua-máquina).

O script instala o que faltar, gera as senhas em `~/.opsteira/panel.env` (só você lê), registra o serviço `opsteira-panel`, que liga com o computador, e sobe Prometheus, Alertmanager, Grafana, cAdvisor e Node exporter. No fim, mostra o diagnóstico e o endereço.

| Comando | O que faz |
|---|---|
| `make up` e `make down` | liga e desliga tudo |
| `make status` | mostra o que está rodando |
| `make logs` ou `make logs S=grafana` | logs do painel ou de outro serviço |
| `./scripts/opsteira.sh password` | mostra as senhas |
| `./scripts/opsteira.sh update` | instala a próxima versão numerada e reinicia |

O painel abre em `https://IP-da-máquina:8090` e o Grafana em `https://IP-da-máquina:3001`, para qualquer aparelho da mesma rede. O navegador avisa sobre o certificado na primeira vez, porque ele é criado aqui (capítulo 56 do [manual](MANUAL-DA-PLATAFORMA.md)). Prometheus (`:9090`) e Alertmanager (`:9093`) não têm senha e só abrem na própria máquina.

Para deixar tudo só neste computador: `./scripts/opsteira.sh lan off`.

Na primeira vez com Docker, feche a sessão do Linux e entre de novo, para o grupo `docker` valer.

## 2. Fedora, Windows ou sem instalar como serviço

| Sistema | Preparar a máquina |
|---|---|
| Fedora | `./scripts/fedora-setup.sh` |
| Ubuntu ou Debian | `./scripts/ubuntu-setup.sh` |
| Windows | Docker Desktop com WSL2 e, dentro do Ubuntu, `./scripts/wsl-setup.sh` |

```bash
make doctor           # confere o computador
make panel            # sobe o painel em http://127.0.0.1:8090
make monitoring-up    # se quiser, sobe também Prometheus e Grafana (ou use o botão Ligar em Monitoramento)
```

No primeiro uso, o painel cria o usuário `admin` e mostra a senha no terminal. Para escolher a senha: `PANEL_ADMIN_PASSWORD='...' make panel`. Os dados ficam em `panel/data/`.

## 3. Acesso de outro aparelho

**Nunca deixe a porta do painel aberta na internet.** Há três caminhos seguros.

**Na mesma rede,** pelo IP da máquina, com HTTPS: já vem ligado na instalação do Ubuntu e do Debian. Em um painel instalado antes da 3.2.0, ligue em *Rede, Domínios*, com `./scripts/opsteira.sh lan on` ou rodando `./scripts/install.sh` de novo.

**Túnel SSH,** sem abrir nada: no seu computador, rode `ssh -N -L 8090:127.0.0.1:8090 usuario@servidor` e abra `http://127.0.0.1:8090`. Variações no capítulo 10 do [manual](MANUAL-DA-PLATAFORMA.md).

**Domínio com HTTPS,** com um Caddy na frente do painel:

```
painel.empresa.com.br {
    reverse_proxy 127.0.0.1:8090
}
```

Use junto `PANEL_BIND=127.0.0.1`, `PANEL_TRUSTED_PROXIES=127.0.0.1` e `PANEL_PUBLIC_URL=https://painel.empresa.com.br`. Sem Caddy, o próprio painel atende por HTTPS com `PANEL_TLS_CERT` e `PANEL_TLS_KEY`.

## 4. Servidores reais com Ansible

1. Copie `ansible/inventory/hosts.example.ini` para `ansible/inventory/hosts.ini` e preencha os endereços: `control` é onde o painel roda e `workers` são os servidores extras.
2. Rode:

```bash
make ansible-setup
make ansible-check
make configure PANEL_PASSWORD='senha-forte' GRAFANA_PASSWORD='outra-senha'
```

O playbook protege o SSH e o firewall, instala o Docker, registra o painel como serviço, sobe o monitoramento e cadastra os servidores extras no painel. As portas 13100 a 14999 deles só aceitam o servidor do painel. Dentro do painel, a tela *Ansible* faz o mesmo por formulários (capítulo 22 do manual).

Para criar os servidores numa nuvem, use OpenTofu em `infra/tofu` (`tofu init && tofu apply`) ou a tela *Infraestrutura*.

## 5. Variáveis de ambiente

O painel instalado lê `~/.opsteira/panel.env`. Depois de mudar, reinicie com `./scripts/opsteira.sh restart`.

| Variável | Para que serve | Padrão |
|---|---|---|
| `PANEL_BIND` e `PANEL_PORT` | endereço e porta do painel | `127.0.0.1` e `8090` |
| `PANEL_LAN` | com `1`, abre o painel, o Grafana e as aplicações no IP da máquina, por HTTPS. A escolha feita na tela vale mais | `0`, e `1` em instalação nova |
| `PANEL_LAN_IP` | fixa o IP usado, quando a máquina tem mais de um | automático |
| `PANEL_PUBLIC_URL` | endereço que as pessoas usam, para links e webhooks | vazio |
| `PANEL_DATA` | pasta dos dados | `panel/data` |
| `PANEL_LOG_DIR` | pasta dos logs do painel | `logs`, dentro dos dados |
| `PANEL_ADMIN_USER` e `PANEL_ADMIN_PASSWORD` | primeira conta, só no primeiro uso | `admin` e senha sorteada |
| `PANEL_MASTER_KEY` | chave que cifra os segredos. **Guarde uma cópia fora do servidor** | `master.key`, dentro dos dados |
| `PANEL_TRUSTED_PROXIES` | proxies em que o painel confia para saber o endereço de quem acessa | vazio |
| `PANEL_TLS_CERT` e `PANEL_TLS_KEY` | certificado, para o painel atender por HTTPS | vazio |
| `PANEL_SESSION_HOURS` e `PANEL_SESSION_IDLE_MINUTES` | duração da sessão e tempo parado | `12` e `240` |
| `PANEL_RATE_PUBLIC` e `PANEL_RATE_AUTH` | pedidos por minuto, sem e com login | `120` e `1500` |
| `PANEL_PORT_BASE` e `PANEL_TEMP_PORT_BASE` | primeira porta das aplicações e das versões em teste | `13100` e `23000` |
| `PANEL_POLL_SECONDS` | de quanto em quanto tempo procura commits novos | `60` |
| `PANEL_ALLOW_LOCAL_REPOS` | com `1`, aceita como repositório uma pasta do próprio servidor. Só para teste: quem cadastra aplicações passa a ler pastas do servidor | `0` |
| `PANEL_SAMPLE_SECONDS` | de quanto em quanto tempo mede as aplicações | `15` |
| `PANEL_BUILD_MEMORY_MB` | memória livre, em MB, que cada publicação precisa encontrar para testar e construir junto com outras; sem ela, espera na fila. `0` desliga a fila | `1024` |
| `PANEL_RELEASE_MEMORY` | limite de memória do comando de release e das tarefas agendadas. Vale a memória da aplicação, se for maior | `2g` |
| `PANEL_TOOLS_ISOLATED` | com `1`, o Git, os playbooks de fora e o OpenTofu rodam em containers próprios (MANUAL, capítulo 51); com `0`, direto na máquina | `1` |
| `PANEL_REDIS_URL` e `PANEL_QUEUE_KEY` | ligam a fila distribuída, para outras máquinas construírem (MANUAL, capítulo 50): o endereço do Redis e a chave feita com `python3 -m panel builder --key` | desligada |
| `PANEL_BUILDER_NAME` | na máquina de build, o nome que aparece no painel | nome da máquina |
| `PANEL_ROUTINES_PROCESS` | com `1`, publicações e rotinas de fundo rodam em um processo separado das telas (MANUAL, capítulo 50); com `0`, um processo só, com cerca de 50 MB a menos | `1` |
| `PANEL_ECO_IDLE_FACTOR` | quantas vezes mais devagar o painel trabalha sem ninguém usando; `1` desliga | `3` |
| `PANEL_LOG_MAX` | tamanho de cada um dos 3 arquivos de log de um container | `20m` |
| `PANEL_NETWORK` | nome da rede do Docker | `opsteira` |
| `PANEL_METRICS_BIND` e `PANEL_METRICS_PORT` | porta só de métricas, para o Prometheus | desligada |
| `PANEL_GRAFANA_URL`, `PANEL_PROMETHEUS_URL` e `PANEL_ALERTMANAGER_URL` | endereços do monitoramento | os do instalador |
| `PANEL_INFRA_DIR` | outra pasta com arquivos do OpenTofu | vazio |

## 6. Depois de instalar

1. Entre como `admin` e siga o guia que abre sozinho, da escolha do projeto até a aplicação no ar.
2. Ative a verificação em duas etapas em *Configurações, Minha conta*.
3. Guarde a chave mestra fora do servidor (`python -m panel master-key` mostra qual é).
4. Em *Backups*, ligue a cópia para fora do servidor.
5. Em *Segurança, Prontidão para produção*, veja o que ainda falta.

Para levar tudo para outra máquina, veja o capítulo 30 do manual.

## 7. Desinstalar

| | `./scripts/opsteira.sh uninstall` | `./scripts/opsteira.sh uninstall --tudo` |
|---|---|---|
| Serviço do painel | sai | sai |
| Prometheus, Grafana, Alertmanager, cAdvisor e Node exporter | saem; o histórico deles fica nos volumes | saem, com o histórico |
| Aplicações, bancos e serviços do catálogo | **continuam no ar** | são apagados, com os volumes |
| Contas, senhas, histórico e backups locais (`~/.opsteira`) | ficam | são apagados |
| Dados em outro disco (*Armazenamento*) e volumes trazidos de fora | ficam | ficam; o script mostra onde estão |
| Servidores ligados ao painel, Kubernetes e nuvem | não são tocados | não são tocados |
| Docker, pasta do projeto e programas do sistema | ficam | ficam; o script mostra os comandos |

- `--ver` só mostra a lista. `make uninstall` é o mesmo que o primeiro comando.
- O script só reconhece como da Opsteira o que está na rede dela, tem o rótulo dela ou foi criado pelo Compose dela. Containers de outros projetos ficam.
- Antes do `--tudo`, guarde o que importa: baixe os backups em *Backups* ou copie `~/.opsteira`. Sem a chave que está ali, os segredos guardados não abrem mais.
- Quem instalou o certificado do painel no celular ou no computador (capítulo 56 do manual) pode removê-lo nas configurações do aparelho. Se abriu portas no firewall, feche com `sudo ufw status numbered` e `sudo ufw delete`.
- Em cada servidor ligado ao painel, as aplicações são containers com nome `tb-…`: `docker ps --filter name=tb-` mostra quais.
