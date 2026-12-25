# Instalação

O painel precisa de **Python 3.10+, Docker e git**. Nada mais.

## 1. No seu computador (Fedora, Ubuntu, WSL)

| Sistema | Preparar a máquina |
|---|---|
| Fedora (KDE) | `./scripts/fedora-setup.sh` |
| Ubuntu / Debian | `./scripts/ubuntu-setup.sh` |
| Windows | Docker Desktop com WSL2 e, dentro do Ubuntu, `./scripts/wsl-setup.sh` |

Depois, em qualquer um deles:

```bash
make doctor        # confere o ambiente
make panel-demo    # (opcional) conhecer a interface sem Docker
make panel-check   # confere Docker e git
make panel         # sobe o painel em http://127.0.0.1:8090
```

No primeiro uso o painel cria o usuário `admin`. Defina a senha com `PANEL_ADMIN_PASSWORD='...' make panel`. Os dados (SQLite, backups, chave interna) ficam em `panel/data/`.

Variáveis úteis: `PANEL_BIND` (padrão 127.0.0.1), `PANEL_PORT` (8090), `PANEL_DATA`, `PANEL_PORT_BASE` (13100, portas das aplicações), `PANEL_TEMP_PORT_BASE` (23000, portas da versão nova enquanto é testada), `PANEL_SAMPLE_SECONDS` (15), `PANEL_POLL_SECONDS` (60), `PANEL_LOG_MAX` (20m, tamanho de cada um dos 3 arquivos de log por container), `PANEL_METRICS_BIND`/`PANEL_METRICS_PORT` (listener só de métricas).

**Nunca exponha o painel direto na internet.** Para uso fora da sua máquina, ponha-o atrás de um proxy HTTPS (o próprio Caddy do painel serve às aplicações; para o painel use outro Caddy/Nginx) ou acesse por VPN/túnel SSH.

## 2. Monitoramento (Prometheus + Grafana)

```bash
make monitoring-up      # gera monitoring/panel.token, sobe Prometheus, Grafana, cAdvisor e node-exporter
```

O painel precisa estar com o listener de métricas ativo (`make panel` já faz isso na porta 9101). O Grafana abre em http://localhost:3001 com o dashboard **Visão geral da plataforma** e informe a URL em *Configurações* para vê-lo dentro do painel.

## 3. Servidores reais (VPS, EC2 ou VM Ubuntu 24.04)

1. Copie `ansible/inventory/hosts.example.ini` para `hosts.ini` e preencha os IPs (`control` = onde roda o painel, `workers` = servidores extras para as aplicações).
2. Instale o Ansible e rode:

```bash
make ansible-setup
make ansible-check                                  # sintaxe e boas práticas
make configure PANEL_PASSWORD='senha-forte' GRAFANA_PASSWORD='outra-senha'
```

O playbook: endurece SSH/firewall, instala Docker, instala o painel como serviço systemd (usuário sem privilégios no grupo docker), sobe o monitoramento no servidor de controle, prepara os workers (usuário `deploy` que só aceita a chave do painel, portas 13100–14999 liberadas apenas para o controle) e **cadastra os workers no painel automaticamente**.

Para criar os servidores na AWS (ou em outra nuvem compatível) use OpenTofu/Terraform em `infra/tofu` (`tofu init && tofu apply`; `worker_count` define quantos workers).

## 4. Primeiro deploy

1. Entre no painel → **Aplicações → Nova aplicação**, escolha um modelo (Node, Python, Java, Go ou site estático) e informe o repositório.
2. Coloque o `Dockerfile` e o `terabits.toml` sugeridos na raiz do repositório.
3. **Criar e publicar**. A partir daí cada commit na branch é publicado automaticamente.
