# OpsHub: plataforma de deploy e automação de infraestrutura

[![Plataforma CI](../../actions/workflows/platform-ci.yml/badge.svg)](../../actions/workflows/platform-ci.yml)
[![App CI/CD](../../actions/workflows/app-ci-cd.yml/badge.svg)](../../actions/workflows/app-ci-cd.yml)

**Projeto Integrador DevOps — Grupo 01** (Leonardo, Emerson, Halanna, Emanuella)

O **OpsHub** é uma plataforma de deploy própria (no estilo Render/Vercel/Railway), open source, de baixo custo e portátil. **Tudo fica em um só painel**: deploy automático, rollback, backups, monitoramento, alertas, bancos de dados e configuração das aplicações.

| Área | O que o painel faz |
|---|---|
| **Deploy** | Detecta commits (webhook do GitHub/GitLab ou consulta a cada minuto) → testes → build → segurança (Trivy) → aprovação opcional → backup → release (migrações) → candidato → deploy gradual → smoke test |
| **Rollback** | Automático se algo falhar (volta todas as réplicas) e manual com um clique para qualquer versão anterior, sem rebuild |
| **Backup** | Bancos (Postgres, MySQL, MariaDB, MongoDB, Redis), volumes das aplicações e o próprio painel; agendados, antes de cada deploy, com restauração protegida |
| **Monitoramento** | Servidor, servidores remotos, réplicas, bancos, backups, deploys (DORA) e alertas numa tela só; métricas em `/metrics` para Prometheus + Grafana |
| **Configuração** | Modelos por linguagem, `opshub.toml` no repositório, grupos de variáveis compartilhadas, volumes, comando de release, exportar/importar |
| **Terminal e CLI** | Terminal web por aplicação (admin, 2FA, gravação, desligado por padrão), CLI `tb` e acesso por túnel SSH |
| **Acesso e login** | Captcha (embutido ou Turnstile/hCaptcha/reCAPTCHA, adaptativo ou sempre), **entrar com o Google** (OIDC + PKCE), **esqueci minha senha** por e-mail com 2FA preservado, e-mail verificado e link de senha gerado pelo administrador (cap. 19 do manual) |
| **DevSecOps (shift-left)** | Segredos (inclusive no histórico do Git), SAST e SCA **antes do build**, pré-verificação de imagens/registries, política Básico/Padrão/Estrito, exceções com validade, SBOM + atestado assinado conferido até o deploy, runtime endurecido, postura do host e rotação da chave mestra (cap. 14 do manual) |
| **Armazenamento e catálogo** | Escolha o disco ou a pasta (o painel cria, se não existir) onde bancos e serviços guardam dados e instale aplicativos/bancos de lojas Portainer e CasaOS/ZimaOS com revisão de segurança (cap. 13 do manual) |
| **Kubernetes e AWS** | Cluster Kubernetes como destino de deploy ao lado do Docker; ambiente de migração para a AWS contra emulador (Floci) |
| **Infraestrutura** | OpenTofu/Terraform (VPC, servidores, balanceador) e Ansible (instala o painel, o monitoramento e prepara os servidores) |

Dependências do painel: **somente Python 3.10+, Docker e git** (nenhum pacote extra, nenhuma etapa de build do front-end).

## Começar

```bash
make panel-demo         # conhecer a interface agora, sem Docker (dados de exemplo): http://127.0.0.1:8090
./scripts/install.sh    # instalar no Ubuntu ou no Debian: painel, Prometheus, Alertmanager e Grafana
make test               # testes do painel e da aplicação de exemplo (não precisam de Docker)
```

## Documentação

| Quero… | Abra |
|---|---|
| ver a demonstração e publicar a primeira aplicação | [Guia rápido](docs/GUIA-RAPIDO.md) |
| instalar no computador ou num servidor | [Instalação](docs/INSTALACAO.md) |
| entender, usar ou explicar uma parte | [Manual](docs/MANUAL-DA-PLATAFORMA.md) |
| chamar o OpsHub de outro programa | [API](docs/API.md) |
| saber o que mudou | [CHANGELOG](CHANGELOG.md) |
| trabalhar no projeto | [CONTRIBUTING](CONTRIBUTING.md) |

O que já foi testado com programas de verdade, e o que ainda falta, está no capítulo 16 do manual. Os textos de cada fase do projeto ficaram em [docs/historico](docs/historico/).
