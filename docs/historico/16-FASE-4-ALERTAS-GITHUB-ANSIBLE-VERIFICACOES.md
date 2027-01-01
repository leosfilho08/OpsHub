# Fase 4 — Alertas, GitHub, Ansible e verificações

## Alertmanager (já configurado)
`make up` sobe Prometheus → Alertmanager → painel. Regras em `monitoring/alerts.yml`; o Alertmanager envia para `http://host.docker.internal:9101/alertmanager/webhook` com o token de métricas (`monitoring/panel.token`). O painel abre/fecha o alerta (`prom:<nome>`), notifica por webhook/e-mail e mostra em Monitoramento. Grafana tem o painel "Opsteira: segurança e entregas".

## GitHub (tela **GitHub**)
- Token (Commit statuses + leitura de Actions/PRs/Webhooks) e `public_url`: ficam no painel; o token nunca volta para a tela.
- Cada pipeline publica o status `opsteira/deploy` no commit.
- **Exigir CI** (por app ou `[deploy] require_ci = true` no `opsteira.toml`): estágio `ci` depois de `segurança`. CI falhou → produção não é tocada. Rollback e escala não esperam CI.
- Métricas: taxa de sucesso do CI, PRs abertos, alerta quando o último CI falha. Evento `workflow_run` no webhook atualiza na hora.

## Ansible (tela **Ansible**)
`ansible/callback_plugins/opsteira_report.py` (ativo no `ansible.cfg`) envia o resumo de cada execução ao painel quando `PANEL_URL` e `PANEL_TOKEN` (token de API de um usuário dev) estão no ambiente. Alertas: `ansible.failed`, `ansible.drift` (`make ansible-drift` roda `--check`), `ansible.stale` (sem execução há 14 dias). Servidores cadastrados que nunca apareceram são listados como "sem Ansible".

## Verificações (tela **Verificações**, a cada 5 min)
| Categoria | O que confere |
|---|---|
| Portas | porta da app sem resposta · conflito de porta · app/banco publicado em 0.0.0.0 (banco = crítico) · porta desconhecida ouvindo no servidor (lista de permitidas) |
| Aplicações | Trivy desligado · réplica única com domínio · domínio sem proxy · imagem antiga · deploy bloqueado por CVE/segredo · container root / tag latest · nova varredura de CVE da imagem em produção · webhook não cadastrado |
| Segurança | painel exposto na rede · força bruta (≥10 logins falhos/h) · webhooks rejeitados · variáveis com cara de segredo sem máscara · sem notificação configurada |
Achados críticos/altos viram alerta (`sec:<chave>`) e se resolvem sozinhos.

## Caminho do deploy
A tela do pipeline mostra colunas **Fonte → Qualidade → Build → Segurança → Liberação → Publicação** (como GitHub Actions/GitLab) e, acima, o trilho commit → CI → pipeline → produção.

## Não verificado em ambiente real
Docker de verdade, Alertmanager/Prometheus/Grafana rodando, GitHub API real, collections do Ansible. Tudo isso foi testado com Docker/GitHub simulados (`make test`).

## Containers e bancos (tela **Containers** e **Bancos de dados**)
- **Containers** lista todos os containers do Docker da máquina (do painel, do monitoramento e externos) com estado, portas, CPU e memória. Ações: pausar, retomar, iniciar, parar, reiniciar, logs, limites de memória/CPU e política de reinício (`docker update`, sem recriar). Remover só para administrador e só de containers externos; tudo vai para a auditoria.
- **Bancos**: parar/iniciar/reiniciar (recria o container se ele sumiu, com o mesmo volume e senha), editar limites, ver logs, ver a senha (admin, auditado) e **vincular a uma aplicação**: o painel injeta `DATABASE_URL` (ou `REDIS_URL`) com a URL interna; reinicie a app para valer.

## Configurar a pipeline pela tela (aba **Configurar pipeline** em cada aplicação)
Desenho das etapas que muda ao vivo, e controles para: branch e deploy automático (com URL/segredo do webhook), testes, até 10 etapas personalizadas (nome, imagem, comando, "pode falhar"), Trivy, **exigir CI do GitHub**, aprovação, backup, comando de release, porta/health check/memória/CPU. Botões **Gerar opsteira.toml** (para versionar no Git) e **Gerar workflow do GitHub** (CI que o painel espera). O `opsteira.toml` do repositório, se existir, tem prioridade sobre a tela.
