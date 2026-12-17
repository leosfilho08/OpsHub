# Fase 5 — Infraestrutura (OpenTofu), diagrama novo, previews, canário, clientes e IA

Tudo abaixo está dentro do painel (menus **Infraestrutura**, **Clientes**, **Diagrama**, e as abas da aplicação).
**Aviso honesto:** os testes automáticos usam Docker, GitHub, SSH e OpenTofu *simulados*. A lógica, as telas e a segurança foram testadas; a execução contra Docker/GitHub/Caddy/OpenTofu reais ainda precisa ser validada na sua máquina (veja "Limitações").

## 1. Infraestrutura com OpenTofu/Terraform (menu *Infraestrutura*)
- Um **workspace** aponta para uma pasta com `.tf` (por padrão `infra/tofu`). Pastas permitidas: `infra/` do projeto, `data/infra-workspaces` e a variável `PANEL_INFRA_DIR`.
- O painel lê `variable`/`output`/`resource` do HCL e **gera o formulário** (texto, número, booleano, lista/mapa em JSON, campos secretos mascarados). Também aceita um arquivo `.tfvars` extra.
- Fluxo: **init → validate → plan → (revisão) → apply**. O plano é mostrado como tabela (criar/alterar/destruir) e gravado com hash.
- Regras de segurança do apply: só admin; só de um plano revisado; hash do plano e das entradas conferidos; plano com menos de 6 h; sem plano mais novo; não reaplicar. **Destroy** exige digitar o nome do workspace.
- Variáveis secretas vão apenas por `TF_VAR_*` no ambiente — nunca em arquivo, log ou linha de comando. Estado em `data/infra/<id>/`.
- Depois do apply: aba de saídas e botão **Cadastrar workers como servidores** (usa `worker_public_ips` e leva ao menu Servidores/Ansible).
- Usa o binário `tofu` ou, se não existir, `terraform`. Notificações: `infra.apply`, `infra.failed`.

## 2. Diagrama novo
- Faixa de **integrações** (Docker, GitHub, Proxy, Monitoramento, Notificações, Ansible, OpenTofu) com estado real.
- **Clicar em um bloco abre o painel lateral**: detalhes, checklist de integrações (✔ / ✘ / ○ com o que fazer), configuração rápida, ações (deploy, logs, rollback…) e "ligado a". O restante do grafo fica esmaecido.
- Barra com zoom, ajustar à tela, reorganizar, busca e filtros (previews, infra, bancos…). Arestas têm legenda e dica.

## 3. Ambientes de preview por Pull Request
Aba **Previews de PR** da aplicação. Cada PR aberto ganha `{app}-pr{N}` com porta/URL própria, atualizado a cada push e removido ao fechar/mesclar (webhook `pull_request` ou varredura a cada 120 s). Comenta a URL no PR.
Segurança: PRs de fork são ignorados; URLs de banco do ambiente de produção **não** são copiadas; opção de banco próprio por preview (apagado junto); sem `release_command`; limite de previews simultâneos e de memória/CPU.

## 4. Templates de um clique (Nova aplicação)
NestJS, Spring Boot, Next.js + Postgres (cria e liga o banco), worker Node, cron Python, site estático (nginx). Cada um traz Dockerfile, pipeline, teste e `.dockerignore`. Cria o repositório (pasta gerenciada ou push no GitHub) ou baixa um ZIP.

## 5. Clientes: página de status pública e relatório de uso
Menu **Clientes**. Cada cliente tem um link público `/status/<cliente>-<token>` (somente leitura, sem dados internos: estado, disponibilidade 30 dias, incidentes), com **rotação do link**. O **relatório de uso** soma CPU-hora, GB-hora de memória e GB de backups por cliente/período, com preços configuráveis e **CSV** (protegido contra injeção de fórmulas). Cron jobs que falharam aparecem como "degradado" na página; nunca executados não contam.

## 6. Notificações com botões
Vários webhooks (Slack, Teams, genérico) + WhatsApp (API oficial da Meta) + e-mail. Mensagens têm links **Aprovar / Rejeitar / Rollback**. O link **não executa ao abrir**: leva a uma tela de confirmação dentro do painel (login e permissão exigidos), assinado por HMAC, uso único, validade de 24 h. Configure a *URL pública do painel* em Configurações.

## 7. Canário e blue-green
Aba **Tipo e estratégia**. Canário: etapas de tráfego (ex.: 10,50), tempo por etapa, requisições de teste, erro máximo e p95 máximo; ultrapassou, o deploy é cancelado e a versão antiga continua. Blue-green: sobe a nova versão ao lado, valida e troca. A divisão de tráfego real usa Caddy (`weighted_round_robin`) **somente com domínio + proxy**; sem isso o painel valida por sondas diretas nos containers. Tabela de etapas e métricas na tela do pipeline.

## 8. Workers e cron jobs
Tipos de aplicação: **web**, **worker** (sem porta; saúde = container rodando) e **cron** (agenda de 5 campos com prévia das próximas execuções, comando, botão *Executar agora*, histórico/log, sem sobreposição, alerta `job.failed`).

## 9. Assistente de diagnóstico e IA
Quando um pipeline falha, o painel mostra **causa provável**, confiança, passos de correção e trechos do log (regras para: health check, build, testes, migração, segurança, porta ocupada, memória, credenciais etc.). IA é **opcional e desligada por padrão** (Configurações → IA): provedor compatível com OpenAI/Anthropic/local; segredos e tokens são **redigidos do log antes do envio**. Botão "Pedir ajuda da IA" no diagnóstico. O ponto de extensão `/api/ai` permite, no futuro, resumo de PR, revisão de Dockerfile e sugestão de limites.

## Limitações conhecidas
- Nada foi validado com Docker, GitHub, Caddy e OpenTofu reais (testes simulados); a demo usa um OpenTofu simulado.
- Segredos (variáveis de ambiente, chave de IA, variáveis secretas de infra) ficam em texto no SQLite — criptografia em repouso pendente. Proteja `data/` (0600) e o backup.
- Blue-green dobra os recursos durante o deploy. Previews ignoram forks.
- O link da página de status é um segredo por URL (rotacionável), não autenticação.
- WhatsApp exige conta/token da Meta Cloud API.
