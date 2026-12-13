# Análise: o que a Terabits pediu × o que o painel entrega

Base: "Contexto do Projeto Integrador — Plataforma de Deploy e Automação de Infraestrutura da Terabits". Situação em 13/12/2026. Importante: **tudo foi testado com Docker, GitHub e SSH simulados (189 testes)**; ainda não foi validado em Docker real, Ansible real, Caddy/HTTPS real nem com GitHub real.

## 1. Funcionalidades obrigatórias (seção 2 do documento)
| Pedido | Situação | Onde |
|---|---|---|
| Cadastro de aplicações | Entregue | Aplicações → Nova |
| Integração com repositórios Git | Entregue (clone, polling 60 s, webhook assinado, token por app, status e CI do GitHub) | Aba Configurar pipeline, GitHub |
| Build automático com Docker | Entregue (precisa de Dockerfile no repositório) | Pipeline |
| Criação e gerenciamento de containers | Entregue, inclusive containers de terceiros da máquina | Containers |
| Deploy automatizado | Entregue (candidato → health check → troca por réplica → smoke test, rollback automático) | Pipeline |
| Controle de versões | Entregue (cada deploy guarda imagem e commit; histórico) | Pipelines |
| Logs | Entregue (apps, bancos, containers) | Logs, Containers |
| Monitoramento de recursos | Entregue (CPU/memória por app, host, Prometheus, Alertmanager, Grafana, dashboards prontos) | Monitoramento |
| Variáveis de ambiente | Entregue (segredos mascarados, grupos compartilhados, por app) | Variáveis |
| Rollback | Entregue (manual para qualquer versão anterior e automático se o smoke test falhar) | Pipelines |

## 2. Respostas do documento (itens relevantes)
| Item | Pedido | Situação |
|---|---|---|
| 1, 22 | Usuários não precisam de SSH na VPS | Entregue: RBAC viewer/dev/admin, auditoria |
| 3, 15 | Fluxo commit → build → testes → imagem → **push para registry** → deploy | **Parcial**: tudo, exceto o push para registry |
| 10 | Vários servidores/nós | Entregue (Docker via SSH, réplicas distribuídas) |
| 12 | Testes no pipeline | Entregue (imagem/comando por app, etapas extras) |
| 16 | Segredos mais robustos (cofre, controle de acesso) | **Parcial**: controle de acesso e máscara sim; **segredos ficam em texto no SQLite** |
| 17 | Deploy em poucos minutos | Entregue (segundos a poucos minutos; métricas DORA mostram o tempo real) |
| 18 | Kubernetes/K3s (estratégico, não obrigatório) | **Não entregue** |
| 19 | Open source, baixo custo | Entregue (Python puro, SQLite, Docker, Caddy, Prometheus, Grafana) |
| 20 | Docker Compose para múltiplos serviços | **Não entregue** (um container por aplicação; bancos à parte) |
| 21 | Registry GHCR | **Não entregue** (imagens locais; entre servidores usa `docker save | load`) |
| 23 | Portabilidade (VPS, AWS, Azure, GCP) | Entregue na prática: só exige Docker + SSH; há OpenTofu/Ansible de exemplo (AWS emulada) |
| Terraform (planejado) | | Existe em `infra/tofu`, **não integrado ao painel** |
| Objetivo final | Padronizar, melhorar segurança, base para clientes | Padronizar e segurança: entregue. **Base para clientes: parcial** (sem isolamento por cliente/projeto) |

## 3. Lacunas, em ordem de prioridade
1. **Registry (GHCR)**: enviar a imagem ao fim do build e implantar a partir dela; permite rollback em qualquer servidor e CI externo.
2. **Segredos criptografados em repouso** (AES-GCM com chave mestra fora do banco) e, depois, cofre externo.
3. **Docker Compose** como tipo de aplicação (vários serviços juntos).
4. **Multi-cliente**: projetos/equipes com permissões isoladas, para hospedar clientes da Terabits.
5. **Detecção automática da stack** (NestJS, Next.js, Spring Boot, Python): gerar o Dockerfile quando o repositório não tiver — é o "a plataforma identifica a aplicação" do item 3.
6. **Validação em ambiente real** (Docker, Caddy/HTTPS, Ansible, Alertmanager) — pendente.
7. K3s/Kubernetes: manter como fase futura; a arquitetura (motor de containers separado do painel) permite um segundo motor.

## 4. Diferenciais que já existem (além do pedido)
- **Pipeline como código e pela tela** (`terabits.toml` ou aba Configurar pipeline), com etapas personalizadas.
- **Portão de CI do GitHub** + status `terabits/deploy` no commit.
- **Aprovação de administrador e backup automático** antes do deploy; rollback automático.
- **Verificações contínuas** (portas, exposição, segredos no código, CVEs, força bruta) com alertas.
- **Monitoramento do Ansible** (execuções, drift) e Alertmanager integrado.
- **Diagrama interativo** (arrastar, ligar app→banco, ações por bloco).
- **Gerenciador de containers** da máquina inteira, **backups** agendados, **métricas DORA**.
- Interface responsiva (celular), tema claro/escuro.

## 5. Diferenciais que podemos entregar a seguir
1. **Ambientes de preview por Pull Request** (URL temporária; some ao fechar o PR).
2. **Templates de um clique** (NestJS, Spring Boot, Next.js + Postgres) com Dockerfile e pipeline prontos.
3. **Página de status pública** por cliente e relatório de uso de recursos (para cobrança).
4. **Notificações** no Slack/Teams/WhatsApp com botão de aprovar/rollback.
5. **Deploy canário/blue-green** com troca gradual de tráfego e métricas de erro.
6. **Cron jobs e workers** como tipos de aplicação.
7. **Assistente de diagnóstico**: ao falhar um pipeline, resumir a causa provável do log e sugerir a correção.
