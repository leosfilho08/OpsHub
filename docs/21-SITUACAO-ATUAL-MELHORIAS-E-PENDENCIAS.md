# Terabits Panel — situação atual, melhorias entregues e o que falta

> **Atualização 15/12/2026 (tarde) — Acesso e login:** captcha no login (embutido ou Turnstile/hCaptcha/reCAPTCHA; adaptativo ou sempre), **entrar com o Google** (OIDC + PKCE, vínculo por e-mail confirmado, criação opcional por domínio), **esqueci minha senha** por e-mail (link de uso único de 30 min, preserva o 2FA, encerra sessões), e-mail verificado por usuário, link de senha gerado pelo administrador e `python -m panel reset-password`. Capítulo 19 do manual. Falta validar com Google, provedores de captcha e SMTP reais.

> **Atualização 15/12/2026 — DevSecOps (shift-left):** o pipeline ganhou os estágios **Pré-verificação** e **Análise do código** (segredos no código e no histórico do Git, SAST, SCA via OSV, tags mutáveis/registries), política Básico/Padrão/Estrito (global, por aplicação e `terabits.toml`, que só endurece), **exceções com validade**, registries privados com login isolado, **SBOM CycloneDX + atestado assinado** conferido até o deploy/rollback, runtime endurecido (rootfs somente leitura, seccomp, AppArmor, usuário, rede por app), auditoria de desvios com quarentena opcional, postura do host (CIS-lite) e **rotação da chave mestra**. Capítulo 14 do manual. Limites: SAST por regex; atestado interno (não é Sigstore); nada validado em Docker/OSV/GHCR reais.
>
> **Atualização 13/12/2026 (final da noite):** entregues também o **armazenamento (escolher o disco dos dados)** e o **catálogo de aplicações/bancos** (fontes Portainer e CasaOS/ZimaOS, revisão de segurança, instalação no disco escolhido) — capítulo 13 do manual. Falta: stacks de vários serviços (fase 3) e validação em Docker real.
>
> **Atualização 13/12/2026 (noite):** desde esta versão foram entregues o **terminal web por aplicação**, a **CLI `tb`** com acesso por túnel SSH, o **ambiente de migração para a AWS** (emulador/Floci) e o **Kubernetes como destino de deploy**. Veja `docs/23` e o `docs/MANUAL-DA-PLATAFORMA.md`. As pendências abaixo continuam valendo, com um acréscimo: validar o terminal, o Floci e o kind/cluster **reais** (roteiros nos capítulos 9, 11 e 12 do manual).

Atualizado em 13/12/2026 (fim da Fase 5). Grupo 01 — Projeto Integrador Terabits.
Repositório: https://github.com/leosfilho08/Terabits-software

> **Ressalva principal:** os 341 testes automáticos usam Docker, GitHub, SSH e OpenTofu **simulados**. A lógica, as telas e as regras de segurança estão testadas; a execução contra Docker, Ansible, Caddy/HTTPS, GitHub e OpenTofu **reais ainda não foi validada**. Esse é o item mais importante da lista de pendências.

---

## 1. O que o painel tem hoje

| Área | O que faz | Onde |
|---|---|---|
| Aplicações | Cadastro, repositório Git, variáveis (com segredos mascarados e grupos compartilhados), réplicas, limites de CPU/memória, domínio | Aplicações |
| Tipos de aplicação | Web, worker (sem porta) e cron (agenda, execução manual, histórico) | Aba *Tipo e estratégia* |
| Pipeline | Fonte → testes → etapas personalizadas → build → segurança (Trivy) → CI do GitHub → aprovação → backup → release → candidato → deploy → smoke test, com rollback automático | Pipelines / Configurar pipeline |
| Pipeline como código | `terabits.toml` no repositório **ou** edição pela tela | Configurar pipeline |
| Versões e rollback | Lista de versões com commit, voltar para qualquer uma com validações | Versões e rollback |
| Estratégias de deploy | Rolling, canário (etapas de tráfego, erro e p95 máximos) e blue-green | Tipo e estratégia |
| Containers | Todos os containers da máquina (inclusive de terceiros), ações e logs | Containers |
| Bancos de dados | Criar, ligar à aplicação, backup e restauração | Bancos de dados, Backups |
| Monitoramento | CPU/memória por app, host, métricas DORA, Prometheus, Alertmanager e Grafana pré-configurados | Monitoramento |
| Verificações | Portas, exposição, segredos no código, CVEs, força bruta | Verificações, Segurança |
| GitHub | Webhook assinado, status no commit, CI como portão, PRs | GitHub |
| Ansible | Servidores, execuções, drift | Ansible, Servidores |
| Infraestrutura (IaC) | OpenTofu/Terraform: formulário de variáveis, init/validate/plan/apply/destroy com revisão do plano | Infraestrutura |
| Diagrama | Mapa vivo com painel lateral de detalhes, integrações, configuração e ações | Diagrama |
| Segurança de acesso | Login por token, perfis viewer/dev/admin, auditoria, bloqueio por tentativas | Usuários, Auditoria |
| Interface | Responsiva (celular), tema claro/escuro, estilo vidro | — |

## 2. Melhorias entregues na Fase 5

1. **OpenTofu/Terraform integrado ao painel** (antes só existia a pasta `infra/tofu`).
   - Formulário gerado a partir das variáveis do HCL; segredos só por `TF_VAR_*`.
   - Apply somente de plano revisado (hash, validade de 6 h, sem plano mais novo); destroy exige digitar o nome do workspace.
   - Cadastro dos IPs dos workers como servidores.
2. **Diagrama redesenhado:** clicar no bloco agora abre detalhes, checklist de integrações (✔ / ✘ / ○), configuração rápida e ações. Resolve o problema "clico e nada acontece".
3. **Ambientes de preview por Pull Request** com URL própria, atualização a cada push, remoção ao fechar o PR e comentário no PR.
4. **Templates de um clique:** NestJS, Spring Boot, Next.js + Postgres, worker Node, cron Python, site estático — com Dockerfile e pipeline.
5. **Clientes:** página de status pública por cliente (link rotacionável) e relatório de uso (CPU-h, GB-h, backups) com preços e CSV.
6. **Notificações com botões:** Slack, Teams, WhatsApp e e-mail, com aprovar/rejeitar/rollback via confirmação segura (HMAC, uso único, 24 h, login obrigatório).
7. **Canário e blue-green** com troca gradual de tráfego e métricas de erro/latência.
8. **Workers e cron jobs** como tipos de aplicação.
9. **Assistente de diagnóstico:** causa provável, passos de correção e trechos do log quando o pipeline falha; **IA opcional** (desligada por padrão, com redação de segredos antes do envio).
10. **Correções de usabilidade:** aba Containers reescrita (estava lenta), pipelines no estilo GitLab (estágios encadeados), correção de overflow horizontal, execuções de cron presas e links de status com hífen.

Resultado das lacunas listadas em `docs/18` (seção 5, "diferenciais a entregar"): **os 7 itens foram entregues**, mais a integração com Terraform e o redesenho do diagrama.

## 3. O que ainda falta

### 3.1 Prioridade alta
| # | Pendência | Por quê | Esforço estimado |
|---|---|---|---|
| 1 | **Validação em ambiente real** (Docker, Ansible, Caddy/HTTPS, GitHub, OpenTofu, Alertmanager/Grafana) | Tudo foi provado só com simulação; erros de integração só aparecem no real | Médio — rodar roteiro de testes na máquina Ubuntu e corrigir o que surgir |
| 2 | ~~Segredos criptografados em repouso~~ **Entregue** (AES-256-GCM, ver `docs/22`) | Resta guardar a chave mestra fora da máquina e planejar a rotação da chave | — |
| 3 | **Push para registry (GHCR)** | Hoje as imagens ficam locais; entre servidores usa `docker save | load` | Médio |
| 4 | **Multi-cliente com isolamento** | *Clientes* hoje serve para status público e cobrança; **não** isola permissões por projeto/equipe | Alto |

### 3.2 Prioridade média
| # | Pendência | Observação |
|---|---|---|
| 5 | **Docker Compose** como tipo de aplicação (vários serviços juntos) | Hoje: um container por aplicação; bancos são recursos à parte |
| 6 | **Detecção automática da stack** e geração de Dockerfile | Existem templates, mas o painel não analisa um repositório qualquer |
| 7 | **HTTPS e domínio para o próprio painel** | Documentar/automatizar o acesso seguro ao painel (hoje por porta) |
| 8 | **SSO (OIDC)** no login | 2FA por aplicativo autenticador **já existe** (`docs/22`); falta SSO |
| 9 | **Estado remoto e bloqueio do OpenTofu** (S3/backend) | Hoje o estado fica em `data/infra/`; vários operadores precisam de backend compartilhado |
| 10 | **Backups externos** em nuvem (S3) e teste de restauração automático | Cópia para pasta externa/rede montada **já existe** (`docs/22`); falta S3 e teste automático |
| 11 | **Alta disponibilidade do painel** | Um único processo/SQLite: se a máquina cair, o painel cai (os apps continuam rodando) |

### 3.3 Prioridade baixa / futuro
| # | Pendência |
|---|---|
| 12 | **K3s/Kubernetes** como segundo motor (a arquitetura separa painel e motor de containers) |
| 13 | **IA além do diagnóstico:** resumo de PR, revisão de Dockerfile, sugestão de limites de recursos — o ponto de extensão `/api/ai` já existe |
| 14 | Templates adicionais (Django, Laravel, Go, Rails) e templates próprios da empresa |
| 15 | Relatório de uso com faturamento (PDF, fechamento mensal, envio por e-mail) |
| 16 | Aplicativo/PWA com push para aprovações no celular |

## 4. Limitações conhecidas (não são bugs, são decisões atuais)
- Previews ignoram PRs de forks (segurança); para ficar instantâneo, o webhook precisa do evento "Pull requests", senão a verificação é a cada 120 s.
- Blue-green dobra os recursos durante o deploy.
- A divisão de tráfego real do canário usa Caddy (`weighted_round_robin`) e só funciona com domínio + proxy; sem isso, o painel valida por sondas diretas.
- A página de status pública é protegida só pelo segredo na URL (pode ser rotacionado).
- O WhatsApp usa a API oficial da Meta (precisa de conta e token).
- Na demo, o OpenTofu é simulado.

## 5. Roteiro sugerido para os próximos passos
1. **Semana 1 — validar no real:** instalar na Ubuntu 26.04, criar uma app de verdade, fazer deploy, rollback, backup/restauração, webhook do GitHub, `tofu plan`. Anotar o que falhar e corrigir.
2. **Semana 2 — segurança:** criptografar segredos em repouso; HTTPS no painel.
3. **Semana 3 — entrega ao cliente:** registry GHCR; isolamento por cliente/projeto.
4. **Depois:** Compose, detecção de stack, 2FA/SSO, K3s.

## 6. Roteiro de validação real (checklist)
- [ ] `make` / instalador sobe o painel e abre o login
- [ ] Criar app a partir de um template e fazer o 1º deploy
- [ ] Commit no GitHub dispara o pipeline (webhook ou polling)
- [ ] Smoke test falha de propósito → rollback automático
- [ ] Rollback manual para uma versão anterior
- [ ] Backup e restauração de um banco Postgres
- [ ] Canário com domínio + Caddy (conferir a divisão de tráfego)
- [ ] Abrir um PR e ver o preview; fechar e ver sumir
- [ ] Notificação no Slack/Teams com botão de aprovar
- [ ] `tofu init/plan/apply` em um workspace de teste (em conta/ambiente descartável)
- [ ] Página de status pública abre sem login e sem dados internos
