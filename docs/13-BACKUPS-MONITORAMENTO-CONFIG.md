# Fase 3 — Backups, monitoramento central e configuração profissional

## Backups (menu **Backups**)

| O quê | Como | Quando |
|---|---|---|
| Bancos Postgres e MySQL | dump comprimido (`pg_dump` / `mysqldump`) feito dentro do container; a senha nunca vai na linha de comando | agenda por banco (padrão a cada 24 h, mantém 7), manual, antes de deploy, antes de restaurar |
| Redis | persistência RDB (`SAVE` + cópia do arquivo) | igual |
| Volumes das aplicações | `tar` em container temporário `alpine`, com os containers do volume parados por instantes | agenda (24 h, guarda 3), manual e antes de deploy |
| Banco do próprio painel | cópia consistente pela API de backup do SQLite | agenda (24 h) e manual |

Regras de segurança: arquivos com permissão `0600`; checksum SHA-256 conferido antes de qualquer restauração; **restaurar exige perfil admin, digitar o nome do alvo e cria antes um backup de segurança** (`pre-restore`); a retenção só apaga backups manuais e agendados (nunca os de deploy/restauração); falha no backup pré-deploy **bloqueia o deploy**.

**Backup antes do deploy**: ative em *Aplicação → Configuração* ("Backup dos bancos e volumes antes de cada deploy") ou `[deploy] backup = true` no `terabits.toml`. O estágio aparece no pipeline logo antes do deploy.

**Rollback e dados**: o rollback troca a imagem, não os dados. Se uma migração de banco foi aplicada, o rollback de código pode exigir restaurar o backup `pre-deploy` correspondente — por isso o pipeline o gera.

**Restaurar o painel** (não é feito pela interface, de propósito): pare o painel, substitua `panel/data/panel.db` pelo arquivo `.db` do backup (baixe em *Backups → Baixar*) e suba de novo.

**Guarde cópias fora do servidor** (o disco que falha leva os backups junto): baixe pela interface ou copie `panel/data/backups/` com `rsync` para outro lugar.

## Monitoramento central (menu **Monitoramento**)

Uma tela com: alertas ativos; CPU, memória, disco e carga do servidor do painel; estado dos servidores; réplicas, CPU, memória, latência e disponibilidade de cada aplicação; bancos e último backup; deploys por dia, taxa de falha, tempo de pipeline e tempo de recuperação (métricas DORA). A aba **Grafana** incorpora os dashboards e a aba **Prometheus** explica o que está sendo lido e o que falhou.

**Alertas** (aviso na tela e nas notificações por webhook/e-mail): CPU/memória/disco acima do limite por 3 coletas seguidas (limites em *Configurações*), aplicação fora do ar ou degradada, banco parado, servidor offline, proxy parado, backup atrasado ou com falha. Cada alerta tem disparo e resolução, sem repetição.

**Prometheus**: o painel expõe `/metrics` (formato Prometheus) **protegido por token**. `make metrics-token` cria `monitoring/panel.token` e o `prometheus.yml` já o usa; o listener separado (`PANEL_METRICS_PORT`) serve **somente** as métricas do painel e das aplicações (`/metrics`, `/sd/apps`, `/app-metrics/…`), o aviso do Alertmanager e `/healthz`, para não expor a API. O dashboard `terabits-panel.json` e as regras `alerts.yml` (grupo `terabits-panel`) acompanham o projeto.

## Configurar aplicações de forma profissional

1. **Modelos**: Node, Python, Java, Go e estático trazem `Dockerfile` (imagem com versão fixa, usuário não-root, `HEALTHCHECK`) e `terabits.toml` prontos.
2. **Configuração versionada**: o `terabits.toml` na raiz do repositório sobrescreve a tela a cada deploy — o que está no Git é a verdade.
3. **Variáveis em camadas** (prioridade crescente): grupos compartilhados → `[env]` do `terabits.toml` → variáveis da aplicação → URLs de bancos vinculados. Segredos ficam mascarados, revelar exige admin e fica na auditoria. *Aplicação → Variáveis* e a aba **Configuração** mostram a origem.
4. **Comando de release** (`[release] command`): roda antes de publicar numa cópia da imagem nova (ex.: migração). Falhou → nada é publicado.
5. **Volumes persistentes** (até 5 por aplicação) para uploads e arquivos; entram nos backups.
6. **Aprovação manual** para produção (`[deploy] approval = true`).
7. **Exportar/importar**: JSON sem segredos, para clonar o ambiente em outro painel ou guardar no Git.
8. **Limites de recursos** (memória/CPU), **health check** obrigatório no deploy e **réplicas** com atualização gradual.
