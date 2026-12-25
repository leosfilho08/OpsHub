# Plataforma de Deploy e Automação de Infraestrutura — Terabits

[![Plataforma CI](https://github.com/leosfilho08/Terabits-software/actions/workflows/platform-ci.yml/badge.svg)](https://github.com/leosfilho08/Terabits-software/actions/workflows/platform-ci.yml)
[![App CI/CD](https://github.com/leosfilho08/Terabits-software/actions/workflows/app-ci-cd.yml/badge.svg)](https://github.com/leosfilho08/Terabits-software/actions/workflows/app-ci-cd.yml)

**Projeto Integrador DevOps — Grupo 01** (Leonardo, Emerson, Halanna, Emanuella)

O **OpsHub** (antigo Terabits Panel) é uma plataforma de deploy própria (no estilo Render/Vercel/Railway), open source, de baixo custo e portátil. **Tudo fica em um só painel**: deploy automático, rollback, backups, monitoramento, alertas, bancos de dados e configuração das aplicações.

| Área | O que o painel faz |
|---|---|
| **Deploy** | Detecta commits (webhook do GitHub/GitLab ou consulta a cada minuto) → testes → build → segurança (Trivy) → aprovação opcional → backup → release (migrações) → candidato → deploy gradual → smoke test |
| **Rollback** | Automático se algo falhar (volta todas as réplicas) e manual com um clique para qualquer versão anterior, sem rebuild |
| **Backup** | Bancos (Postgres, MySQL, MariaDB, MongoDB, Redis), volumes das aplicações e o próprio painel; agendados, antes de cada deploy, com restauração protegida |
| **Monitoramento** | Servidor, servidores remotos, réplicas, bancos, backups, deploys (DORA) e alertas numa tela só; métricas em `/metrics` para Prometheus + Grafana |
| **Configuração** | Modelos por linguagem, `terabits.toml` no repositório, grupos de variáveis compartilhadas, volumes, comando de release, exportar/importar |
| **Terminal e CLI** | Terminal web por aplicação (admin, 2FA, gravação, desligado por padrão), CLI `tb` e acesso por túnel SSH |
| **Acesso e login** | Captcha (embutido ou Turnstile/hCaptcha/reCAPTCHA, adaptativo ou sempre), **entrar com o Google** (OIDC + PKCE), **esqueci minha senha** por e-mail com 2FA preservado, e-mail verificado e link de senha gerado pelo administrador (cap. 19 do manual) |
| **DevSecOps (shift-left)** | Segredos (inclusive no histórico do Git), SAST e SCA **antes do build**, pré-verificação de imagens/registries, política Básico/Padrão/Estrito, exceções com validade, SBOM + atestado assinado conferido até o deploy, runtime endurecido, postura do host e rotação da chave mestra (cap. 14 do manual) |
| **Armazenamento e catálogo** | Escolha o disco ou a pasta (o painel cria, se não existir) onde bancos e serviços guardam dados e instale aplicativos/bancos de lojas Portainer e CasaOS/ZimaOS com revisão de segurança (cap. 13 do manual) |
| **Kubernetes e AWS** | Cluster Kubernetes como destino de deploy ao lado do Docker; ambiente de migração para a AWS contra emulador (Floci) |
| **Infraestrutura** | OpenTofu/Terraform (VPC, servidores, balanceador) e Ansible (instala o painel, o monitoramento e prepara os servidores) |

Dependências do painel: **somente Python 3.10+, Docker e git** (nenhum pacote extra, nenhuma etapa de build do front-end).

## Começar

```bash
make panel-demo   # conhecer a interface agora, sem Docker (dados de exemplo): http://127.0.0.1:8090
make panel-check  # confere Docker e git
make panel        # painel de verdade (peça a senha do admin ao subir)
make test         # 341 testes do painel + testes da aplicação de exemplo (não precisam de Docker)
```

Monitoramento completo: `make monitoring-up` (Prometheus + Grafana + cAdvisor, já ligados ao painel).
Servidores reais: `make ansible-setup && make configure PANEL_PASSWORD=... GRAFANA_PASSWORD=...`.

## Documentação

1. [Instalação (Linux, Fedora, WSL, servidor, Ansible, OpenTofu)](docs/01-INSTALACAO.md)
2. [Painel — visão geral e arquitetura](docs/11-PAINEL.md)
3. [Fase 2 — pipeline como código, aprovação, réplicas, domínios e HTTPS](docs/12-PAINEL-FASE-2.md)
4. [Fase 3 — backups, monitoramento central e configuração profissional](docs/13-BACKUPS-MONITORAMENTO-CONFIG.md)
5. [GitHub e CI/CD](docs/14-GITHUB-E-CI.md)
6. [O que foi verificado e o que ainda precisa ser testado](docs/15-VERIFICACAO-E-LIMITES.md)

> Antes de apresentar, leia o [documento 15](docs/15-VERIFICACAO-E-LIMITES.md): ele diz com honestidade o que foi testado (simulação) e o que precisa ser rodado em Docker de verdade.


## Começar no Ubuntu (um comando)

`make install` instala tudo e sobe painel + Prometheus + Alertmanager + Grafana. Veja `docs/17-UBUNTU-UM-COMANDO.md` e `docs/16-FASE-4-ALERTAS-GITHUB-ANSIBLE-VERIFICACOES.md`.

**Ansible gráfico e notificações:** configure servidores, segurança, Docker, backup e HTTPS por formulários na página *Ansible*, e acompanhe pipelines que passaram/falharam/precisam de atenção na aba *Notificações* (manual, caps. 22 e 23).

**Fase 5** (OpenTofu no painel, diagrama novo, previews de PR, templates, clientes/status/uso, notificações com botões, canário/blue-green, cron/workers, diagnóstico e IA): veja `docs/20-FASE-5-INFRA-PREVIEWS-CANARIO-CLIENTES.md`. Situação atual e pendências: `docs/21-SITUACAO-ATUAL-MELHORIAS-E-PENDENCIAS.md`.

**Manual completo para a equipe** (como cada parte foi construída, como usar e como explicar): [`docs/MANUAL-DA-PLATAFORMA.md`](docs/MANUAL-DA-PLATAFORMA.md). Terminal web por aplicação, túnel SSH e a CLI `tb`: `docs/23-ACESSO-REMOTO-TERMINAL-E-CLI.md`. Migração simulada para a AWS (Floci) e **Kubernetes como destino de deploy** (laboratório com `make k8s-lab-up`): capítulos 11 e 12 do manual. **Discos e catálogo de aplicações**: capítulo 13. **DevSecOps e segurança antes do build**: capítulo 14. **Captcha, login com Google e recuperação de senha**: capítulo 19.

**Visual editorial, diagnóstico do ambiente (`python -m panel doctor`) e primeiros passos**: cap. 25 do manual, com a lista do que ainda falta para produção.

**Rumo à produção** (cap. 26 do manual): instalação em um comando (`scripts/install.sh`), atualização do painel pela interface, webhook e domínio/HTTPS guiados, registry próprio e cache de build, consumo × limites, cookie de sessão HttpOnly com CSRF, política de senhas, CI do projeto e testes de interface. Para começar: [`docs/GUIA-RAPIDO.md`](docs/GUIA-RAPIDO.md).

**Marca, visual e prontidão para produção** (logo/nome/cor personalizáveis, segredos cifrados, 2FA, sessões, HTTPS/proxy, logs, backup externo): veja `docs/22-MARCA-VISUAL-E-PRONTIDAO-PARA-PRODUCAO.md`.
