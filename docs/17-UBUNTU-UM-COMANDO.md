# Ubuntu 22.04 / 24.04 / 26.04 LTS — tudo com um comando

```bash
git clone https://github.com/leosfilho08/Terabits-software && cd Terabits-software
make install        # = ./scripts/terabits.sh install
```
O script: instala git/python/Docker (usa o pacote do Ubuntu se o `get.docker.com` ainda não suportar a versão), gera as senhas em `~/.terabits/panel.env` (somente você lê), registra o painel como serviço `terabits-panel` (sobe com o computador) e sobe Prometheus, Alertmanager, Grafana, cAdvisor e node-exporter.

| Comando | Faz |
|---|---|
| `make up` / `make down` | liga / desliga tudo |
| `make status` | o que está rodando |
| `make logs` (`S=grafana`) | logs do painel (ou de outro serviço) |
| `./scripts/terabits.sh password` | mostra as senhas |
| `./scripts/terabits.sh update` | `git pull` e reinicia |

Endereços: painel `:8090`, Grafana `:3001`, Prometheus `:9090`, Alertmanager `:9093` (todos em 127.0.0.1). Para abrir do celular: `PANEL_BIND=0.0.0.0 make install` só numa rede confiável, ou use túnel SSH/Caddy com HTTPS.
Primeira vez com Docker: feche e reabra a sessão para o grupo `docker` valer.
Para testar sem Docker: `make panel-demo`.
