# 11. Terabits Panel (versão 1)

Painel web próprio que centraliza o que o cliente pediu: **deploy automático desde o commit, pipeline visual como o GitLab,
validações de segurança e acesso, monitoramento (Grafana embutido), bancos de dados vinculáveis e rollback em um clique**.
Escrito só com a biblioteca padrão do Python (sem instalar nada) e uma página web sem etapa de build.

## Como rodar
```bash
make panel-demo     # conhecer a interface, sem Docker: dados de exemplo e containers simulados
make panel-check    # confere Docker e git
make panel          # painel de verdade (usa o Docker da máquina)  →  http://127.0.0.1:8090
make test-panel     # 22 testes automatizados
```
No primeiro `make panel` o terminal mostra o usuário `admin` e uma senha gerada. Troque-a em Configurações.
Para subir também o Grafana/Prometheus que o painel exibe: `make monitoring-up`.

## O que ele faz
| Necessidade do cliente | Como o painel atende |
|---|---|
| Deploy automático desde o commit | A cada 60 s consulta o repositório (`git ls-remote`) e publica commits novos; opcionalmente recebe o **webhook do GitHub** (assinatura HMAC) |
| Pipeline mostrado como no GitLab | 7 estágios com status, tempo e log de cada um: Código → Testes → Build → Segurança → Candidato → Deploy → Smoke |
| Validações da pipeline | Testes na imagem escolhida; Dockerfile (não-root, HEALTHCHECK, versão da base); **varredura de segredos no código (bloqueia)**; Trivy opcional (bloqueia CRITICAL) |
| Rollback rápido e sem problemas | Botão "Voltar para esta versão" reaproveita a imagem antiga (sem rebuild). Se o candidato não ficar saudável, a produção nem é tocada; se o smoke test falhar, volta sozinho |
| Facilidade para integrar novas aplicações | Formulário "Nova aplicação" (repositório, pasta, porta, health check); porta e webhook gerados |
| Vincular banco de dados | Cria PostgreSQL, MySQL ou Redis em container com volume e senha gerada; ao vincular, injeta `DATABASE_URL`/`REDIS_URL`; backup de Postgres/MySQL |
| Monitoramento centralizado | Aba com o Grafana embutido + CPU, memória, latência e disponibilidade coletadas pelo próprio painel; `/metrics` para o Prometheus |
| Métricas de commits | Commits por dia, autores e a ligação commit → pipeline, lidos do próprio repositório (não precisa de API do GitHub) |
| Segurança e acesso | Perfis `viewer`/`dev`/`admin`, senha forte, bloqueio após 5 falhas, sessões com validade, tokens de API, variáveis secretas mascaradas, **auditoria de tudo** |

## Fluxo do deploy (por que é seguro)
```mermaid
flowchart LR
  C[Commit] --> S[Código] --> T[Testes] --> B[Build] --> X[Segurança] --> K{Candidato saudável?}
  K -- não --> F[Falha: produção intacta]
  K -- sim --> D[Deploy] --> M{Smoke test e /version ok?}
  M -- sim --> OK[Nova versão no ar]
  M -- não --> R[Rollback automático para a versão anterior]
```

## Arquitetura
Um processo Python (`panel/`) com: SQLite (estado e auditoria), módulo `engine` (fala com o Docker pela CLI), `gitops` (git),
`pipeline` (estágios), `service` (regras e perfis), `api` (HTTP + arquivos estáticos) e rotinas em segundo plano (coleta de métricas e
verificação de commits). As variáveis chegam ao Docker por arquivo temporário (0600), nunca pela linha de comando. Os containers das aplicações rodam na rede Docker `terabits`, publicados em `127.0.0.1:131xx`, com
`no-new-privileges`, capacidades mínimas e limites de CPU/memória.

## Verificado e não verificado
| Item | Situação |
|---|---|
| Pipeline, rollback manual e automático, perfis, webhook, polling, bancos, variáveis, métricas | ✅ 22 testes com **Docker simulado** (servidores HTTP reais fazendo o papel dos containers) e repositório git real |
| Interface | ✅ aberta em navegador de verdade (Chromium), 16 telas sem erro de console |
| **Comandos reais do Docker** (`build`, `run`, `rm`, `stats`, `exec`) | ⚠️ **não executados**: o ambiente onde foi escrito não tem Docker. Primeiro teste real é com `make panel` |
| Trivy, backup de banco, instalação do Docker em Fedora/WSL | ⚠️ não executados |

Se algo falhar no primeiro uso real, a causa mais provável está em `panel/engine.py` (único arquivo que fala com o Docker).

## Limites conhecidos da versão 1
- Uma máquina só (um Docker). Vários servidores/workers ficam para a versão 2.
- Sem domínio nem HTTPS automático: as apps abrem em `127.0.0.1:131xx`. Para produção, colocar um proxy (Caddy/Traefik/Nginx) na frente.
- O painel precisa acessar o Docker da máquina, o que equivale a poder administrá-la: rode-o em um servidor dedicado e publique-o apenas com HTTPS.
- Segredos ficam no SQLite sem criptografia (arquivo com permissão restrita). Criptografia em repouso é da versão 2.
- Rollback não desfaz mudanças de banco de dados (migrações).
- Tokens de API valem 90 dias e dão o mesmo acesso do usuário que os criou; ainda não há tokens com escopo restrito.
- Pipelines são mostrados como lista de estágios; não há ainda estágios em paralelo nem editor de pipeline.

## Roadmap (versão 2)
1. Vários servidores (workers) e escala de réplicas. 2. Domínios e HTTPS automáticos via proxy gerenciado. 3. Notificações (Slack/e-mail) e alertas.
4. Estágios de pipeline configuráveis em arquivo no repositório. 5. Criptografia de segredos e autenticação em dois fatores.
6. Registry próprio e ambientes (staging/produção).


---
**Atualização:** a fase 2 (pipeline como código, aprovação, notificações, vários servidores/réplicas, domínios e HTTPS) está descrita em [12-PAINEL-FASE-2.md](12-PAINEL-FASE-2.md).
