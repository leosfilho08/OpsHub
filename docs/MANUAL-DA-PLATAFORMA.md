# Manual da Plataforma Terabits

**Para quem é:** todo o grupo (Leonardo, Emerson, Halanna, Emanuella) e qualquer pessoa que precise entender, usar ou apresentar a plataforma.
**Como ler:** os capítulos 1 a 3 bastam para explicar o projeto em 10 minutos. Os capítulos 4 a 12 explicam cada parte: o que ela é, **por que existe**, **como foi construída** e **como se usa**. O capítulo 13 é o roteiro de apresentação. O capítulo 14 diz com honestidade o que **não** foi validado.

> **Aviso importante, vale para o manual inteiro.** Os testes automáticos (**341 testes**) usam Docker, GitHub, SSH, OpenTofu, kubectl e AWS **simulados**. Eles provam que a lógica está certa, mas **nada foi executado ainda contra um Docker, um cluster Kubernetes, um Floci ou uma conta AWS de verdade**. Cada capítulo traz o roteiro para validar de verdade.

---

## Sumário
1. O que é a plataforma (em linguagem simples)
2. Visão geral e arquitetura
3. Mapa do código: o que cada arquivo faz
4. O caminho de um deploy, passo a passo
5. Rollback, versões e estratégias de publicação
6. Dados: bancos, backups e variáveis
7. Segurança (cofre, 2FA, sessões, endurecimento)
8. Monitoramento, alertas e verificações
9. Terminal web por aplicação
10. Acesso remoto (túnel SSH) e a CLI `tb`
11. Migração para a AWS (ambiente de simulação com Floci)
12. Kubernetes como destino de deploy
13. Armazenamento e catálogo de aplicações
14. Como explicar para outras pessoas
15. Limites, riscos e o que falta
16. Glossário e perguntas frequentes
17. Comandos de bolso

---

## 1. O que é a plataforma (em linguagem simples)

O cliente (Terabits) pediu uma **plataforma de deploy**: uma ferramenta onde você aponta um repositório do GitHub e ela **publica a aplicação sozinha** a cada alteração, no estilo Render, Vercel ou Railway, mas **open source, barata e portátil** (roda num servidor comum, sem depender de um provedor).

Analogia: pense em um **restaurante**. O código é a receita; o servidor é a cozinha. A plataforma é o **gerente de cozinha**: quando chega uma receita nova, ele (1) confere se a receita está completa, (2) prepara um prato de teste, (3) prova, (4) só então serve aos clientes e (5) se algo der errado, **volta para o prato anterior sem ninguém perceber**.

O que o gerente faz em termos técnicos:
- **Detecta** um commit novo (consulta o repositório a cada minuto ou recebe um aviso do GitHub);
- **Testa, constrói e verifica** a segurança;
- **Sobe** a nova versão ao lado da antiga, confere se está saudável e só então troca;
- **Volta atrás** sozinho se falhar e com **um clique** quando alguém pedir;
- **Guarda** bancos de dados, backups, variáveis secretas e tudo que a aplicação precisa;
- **Vigia**: CPU, memória, disponibilidade, alertas.

Decisão importante do grupo: **construímos nosso próprio painel** (o *Terabits Panel*) em vez de adotar o Coolify. Motivos: aprender e demonstrar a engenharia por trás, controlar cada decisão de segurança e não depender de software de terceiros para o núcleo do produto.

---

## 2. Visão geral e arquitetura

```
 Pessoa ──navegador──▶ ┌──────────────────────── Terabits Panel (1 processo Python) ───────────────────────┐
 Pessoa ──CLI tb─────▶ │  API HTTP (JSON, token Bearer)      Página web (HTML+JS puro, sem build)          │
 GitHub ──webhook────▶ │  ┌────────────┐ ┌─────────────┐ ┌─────────────┐ ┌──────────┐ ┌────────────────┐   │
                       │  │ Pipeline   │ │ Segurança   │ │ Monitor /   │ │ Backups  │ │ Terminal web   │   │
                       │  │ (estágios) │ │ cofre,2FA   │ │ alertas     │ │          │ │ (WebSocket)    │   │
                       │  └─────┬──────┘ └─────────────┘ └─────────────┘ └──────────┘ └────────────────┘   │
                       │        │ "motor" (mesma interface, 3 implementações)                                │
                       │  ┌─────▼──────────┬──────────────────┬───────────────────────┐   SQLite (1 arquivo)│
                       │  │ DockerEngine   │ KubeEngine       │ Motor SIMULADO        │                     │
                       │  │ (docker CLI,   │ (kubectl)        │ (testes e demo)       │                     │
                       │  │  local ou SSH) │                  │                       │                     │
                       └──┴───────┬────────┴────────┬─────────┴───────────────────────┴─────────────────────┘
                                  ▼                 ▼
                         Docker deste computador   Cluster Kubernetes (kind, k3s, EKS, ...)
                         ou de outros servidores   ← o painel usa o kubectl da própria máquina
                         (via SSH)
                         Caddy (HTTPS e domínios) · Prometheus/Grafana (opcionais) · Ansible/OpenTofu (infraestrutura)
```

### Escolhas de engenharia (e por quê)
| Escolha | Por quê |
|---|---|
| **Só biblioteca padrão do Python** (`http.server`, `sqlite3`, `subprocess`) | Instalar o painel é copiar uma pasta. Menos dependências = menos superfície de ataque e nada para "quebrar numa atualização". Exceção: `python3-cryptography` para o cofre. |
| **SQLite** (um arquivo) | Backup é copiar o arquivo; ideal para uma equipe pequena. Limite conhecido: sem alta disponibilidade (cap. 15). |
| **Página web sem build** (`app.js`, `app2.js`, `app3.js`) | Sem Node, sem bundler. Abre qualquer arquivo e entende. |
| **O painel chama o `docker`/`kubectl` instalados** | Reaproveita ferramentas maduras em vez de reimplementar o protocolo do Docker. |
| **Interface "Motor" com 3 implementações** | A mesma lógica de pipeline roda com Docker real, com Kubernetes ou com um **motor simulado**. É o que torna possível testar tudo sem Docker (e é também a nossa maior limitação: o real não foi exercitado). |
| **Token Bearer, sem cookies** | Sem cookies não existe ataque CSRF. |

---

## 3. Mapa do código: o que cada arquivo faz

Tudo fica em `panel/` (cerca de 11 mil linhas). Leia nesta ordem para entender o sistema.

| Arquivo | Responsabilidade |
|---|---|
| `__main__.py`, `config.py` | Ponto de entrada (`python -m panel`), variáveis de ambiente (`PANEL_*`), encerramento limpo ao receber SIGTERM. |
| `db.py` | Esquema do SQLite e **migrações** (comandos `ALTER TABLE` aplicados automaticamente a bancos antigos). |
| `security.py` | Hash de senha, tokens, perfis (`viewer` < `dev` < `admin`), TOTP, varredura de segredos no código. |
| `vault.py` | **Cofre**: cifra com AES-256-GCM tudo que é segredo antes de gravar no SQLite. |
| `accounts.py` | 2FA por aplicativo autenticador, sessões e o **checklist de prontidão para produção**. |
| `api.py` | Servidor HTTP: roteia `/api/...`, aplica perfis, limita requisições, serve a página e o WebSocket do terminal. |
| `service.py` | **O cérebro**: regras de negócio (aplicações, variáveis, deploys, rollback, bancos, escalas, clusters). Une os módulos abaixo como "mixins". |
| `pipeline.py` | O deploy em **estágios** (cap. 4). |
| `engine.py` | `DockerEngine`: roda `docker` local ou por SSH. Define a interface que os outros motores imitam. |
| `simulated.py` | **Motor simulado**: cada "container" é um servidor HTTP de verdade numa porta, então os health checks são reais; mais o `FakeKubectl`. Usado nos testes e no `make panel-demo`. |
| `kube.py` | `KubeEngine`: gera os manifestos Kubernetes e fala com o cluster pelo `kubectl` (cap. 12). |
| `gitops.py`, `repoconfig.py` | Clonar/atualizar repositórios; ler o `terabits.toml` (pipeline como código). |
| `appconfig.py`, `templates.py` | Modelos por linguagem, grupos de variáveis, volumes, exportar/importar; templates de um clique. |
| `versions.py`, `rollout.py` | Central de versões/rollback; canário e blue-green. |
| `jobs.py`, `previews.py` | Workers e cron jobs; ambientes de **preview por Pull Request**. |
| `backups.py` | Backups de bancos, volumes e do próprio painel. |
| `monitor.py`, `checks.py`, `notify.py`, `actions.py` | Métricas, alertas, verificações contínuas, notificações (webhook/e-mail) e links de ação seguros. |
| `github.py`, `ansible.py`, `infra.py` | GitHub (status no commit, CI como porta de qualidade), monitoramento do Ansible, OpenTofu/Terraform. |
| `proxy.py` | Gera o Caddyfile: domínio por aplicação, HTTPS automático, balanceamento. |
| `clients.py`, `brand.py`, `diagram.py`, `diagnose.py`, `dockerhost.py` | Clientes e página de status pública; marca (white label); diagrama; diagnóstico de falhas; gerenciador dos containers Docker da máquina. |
| `websocket.py`, `terminal.py` | WebSocket (RFC 6455) escrito à mão e o terminal web (cap. 9). |
| `aws.py`, `simulated_aws.py`, `migration.py` | Cliente AWS mínimo com assinatura SigV4, emulador AWS em memória e o ambiente de migração (cap. 11). |
| `demo.py` | Dados de exemplo para conhecer a interface sem Docker. |

Fora de `panel/`: `scripts/tb` (CLI), `ansible/` (instala o painel e o monitoramento em servidores), `infra/tofu/` (OpenTofu), `infra/floci/` (emulador AWS), `lab/` (laboratórios), `monitoring/` (Prometheus, Grafana, Alertmanager), `apps/hello-api` (aplicação de exemplo), `tests/panel/` (testes).

### Como os testes funcionam (importante para explicar a confiabilidade)
- `pytest tests` roda sem Docker: o painel é instanciado com o **motor simulado** e um repositório git temporário.
- Cada capítulo abaixo diz quais testes cobrem aquela parte. Para ver tudo: `make test-panel`.
- Um teste "passa" quando o *comportamento descrito* acontece no simulador. Isso **não** prova que o Docker real se comporta igual; por isso existe o roteiro de validação real (cap. 15).

---

## 4. O caminho de um deploy, passo a passo

Arquivo: `pipeline.py`. A tela mostra os estágios como no GitLab, cada um com status, tempo e log.

```
Código → Testes → [seus estágios] → Build → Segurança → [CI] → [Aprovação] → [Backup] → [Release] → Candidato → [Canário/Blue-green] → Deploy → Smoke
```
(colchetes = só aparecem se configurados)

| Estágio | O que faz | Por que existe |
|---|---|---|
| **Código** | Clona/atualiza o repositório no branch escolhido e anota o commit. | Reprodutibilidade: cada deploy sabe exatamente qual commit publicou. |
| **Testes** | Roda o comando de teste dentro de uma imagem escolhida. | Não publicar o que não passa nos testes. |
| **Build** | `docker build` e etiqueta a imagem com `<número>-<commit>`. | A imagem fica guardada: é ela que permite o rollback sem reconstruir. |
| **Segurança** | Confere o Dockerfile (usuário não-root, HEALTHCHECK, versão da base), **procura segredos no código (bloqueia)** e roda o Trivy se ligado (bloqueia vulnerabilidade CRITICAL). | Impedir que um token vazado ou uma imagem vulnerável vá para produção. |
| **CI** | Espera o resultado do GitHub Actions no commit. | Usar o CI existente como porta de qualidade. |
| **Aprovação** | Pausa até um administrador aprovar (o link da notificação só **abre uma tela de confirmação**, nunca executa sozinho). | Controle humano em aplicações críticas. |
| **Backup / Release** | Faz backup dos bancos vinculados; roda o comando de *release* (ex.: migrações). | Mudança de banco com rede de segurança. |
| **Candidato** | Sobe a nova versão **numa porta à parte, sem tirar a antiga do ar**, e espera o health check. Se falhar: **a produção nem foi tocada**. | O ponto-chave de segurança do deploy. |
| **Deploy** | Troca as réplicas uma a uma (ou canário/blue-green). | Zero ou mínimo de indisponibilidade. |
| **Smoke** | Confere `/health` e `/version` (que deve devolver o commit publicado) em cada réplica. Se falhar: **rollback automático**. | Garantir que a versão no ar é a que pensamos. |

**Gatilhos:** commit novo detectado (a cada 60 s por `git ls-remote`, ou webhook do GitHub com assinatura HMAC), botão "Fazer deploy", `tb deploy`, rollback e escala.

**Pipeline como código:** o arquivo `terabits.toml` na raiz do repositório define porta, health check, estratégia, comando de release etc. Também dá para editar tudo pela tela (aba *Configurar pipeline*).

**Testes que cobrem:** `test_panel.py`, `test_phase2.py` a `test_phase6.py` (fluxo completo, falhas, aprovação, CI, canário, previews, workers).

---

## 5. Rollback, versões e estratégias de publicação

- **Rollback automático:** se o candidato não ficar saudável a produção não é tocada; se o smoke test falhar depois da troca, todas as réplicas voltam.
- **Rollback manual:** aba *Versões e rollback* → "Voltar para esta versão". **Reaproveita a imagem antiga** (sem rebuild, em segundos). Antes de voltar, o painel confere: a imagem ainda existe? as migrações de banco são compatíveis? (`versions.py`). Opção de fazer backup antes.
- **Estratégias:** `rolling` (padrão), `canary` (a versão nova recebe uma fração do tráfego e sobe por etapas) e `bluegreen` (a nova sobe inteira e o tráfego troca de uma vez, com a antiga de reserva). Código em `rollout.py`.
- **Previews por Pull Request:** cada PR aberto ganha uma cópia temporária com URL própria. Por segurança, PRs vindos de *fork* são ignorados, a cópia não recebe a URL do banco de produção e não roda comando de release.
- **Workers e cron:** processos contínuos sem porta e comandos agendados (`jobs.py`).

---

## 6. Dados: bancos, backups e variáveis

- **Bancos:** PostgreSQL, MySQL ou Redis em container com volume e senha gerada. Ao vincular, o painel injeta `DATABASE_URL`/`REDIS_URL`. A senha **nunca** vai na linha de comando (usa variável de ambiente do processo), e revelar a senha exige administrador e fica na auditoria.
- **Variáveis:** por aplicação e em **grupos compartilhados**; as marcadas como *secretas* aparecem mascaradas (`••••`) e são cifradas no cofre. O endpoint de exportação **não** inclui segredos.
- **Backups:** bancos (agendados, com retenção, restauração protegida), volumes das aplicações e o próprio painel (com cópia externa e conferência de hash). Arquivos de backup ficam com permissão 0600. Restaurar o painel: `python -m panel restore-panel arquivo.sqlite.gz`.
- **Volumes:** persistem dados entre versões. No Kubernetes viram `PersistentVolumeClaim` (cap. 12).

---

## 7. Segurança

| Camada | Como funciona | Arquivo |
|---|---|---|
| **Cofre** | AES-256-GCM para variáveis secretas, senhas de bancos, tokens (Git/GitHub), chaves de IA, SMTP, webhooks e variáveis de infraestrutura. Chave mestra em `PANEL_MASTER_KEY` ou `data/master.key` (0600). **Banco cifrado sem a chave não sobe** (não cria outra em silêncio). **Guarde uma cópia da chave fora do servidor.** | `vault.py` |
| **Perfis** | `viewer` (só vê), `dev` (opera), `admin` (tudo). Ações perigosas (remover, revelar senha, terminal, migração) são só do admin. | `security.py` |
| **Login** | Senha forte, bloqueio após falhas (por usuário + IP), erro genérico. | `service.py` |
| **2FA (TOTP)** | Aplicativo autenticador, 10 códigos de recuperação, bloqueio de reuso do mesmo código. Política "exigir 2FA dos administradores". | `accounts.py` |
| **Sessões** | Lista com dispositivo/IP, encerrar uma ou todas; expiram por inatividade e por tempo total; trocar a senha encerra as outras. | `accounts.py` |
| **Tokens de API** | Longos, 90 dias, aparecem na lista de sessões e podem ser revogados (usados pela CLI). | `service.py` |
| **Endurecimento** | Limite de requisições (429), cabeçalhos de segurança, HSTS com HTTPS, logs sem query string, arquivos 0600, `/healthz` e `/readyz`, painel em `127.0.0.1` por padrão. | `api.py`, `logs.py` |
| **Aplicações** | Containers com limite de memória/CPU, sem privilégios extras; segredos nunca em linha de comando nem em arquivo. | `engine.py` |
| **Auditoria** | Quem fez o quê, quando e de onde, inclusive abrir terminal e revelar senha. | `db.py` |
| **Prontidão** | Segurança → *Prontidão para produção*: 17 verificações com nota. | `accounts.py` |

**Marca (white label):** nome, cor, logo e textos configuráveis (logo SVG validado: sem scripts, servido com `sandbox`). **Detalhes:** `docs/22`.

---

## 8. Monitoramento, alertas e verificações

- **Dentro do painel:** CPU, memória, latência e disponibilidade por aplicação e por servidor, coletados a cada intervalo (`monitor.py`); métricas DORA; diagrama da plataforma.
- **Prometheus + Grafana** (opcional, `make monitoring-up`): o painel expõe `/metrics` **protegido por token** (`make metrics-token`).
- **Alertas:** regras em `monitoring/alerts.yml` e Alertmanager; notificações do painel por webhook (Slack/Teams/Discord) e e-mail.
- **Verificações contínuas** (`checks.py`, a cada 5 min): portas, aplicações e postura de segurança, gerando "achados" com severidade e recomendação.
- **Em cluster:** a saúde é medida pelo **proxy do API server** do Kubernetes (`kubectl get --raw /api/v1/namespaces/<ns>/services/<nome>:<porta>/proxy/<caminho>`), sem precisar abrir NodePort.

---

## 9. Terminal web por aplicação

**O que é:** um terminal dentro do navegador, ligado ao container da aplicação (como `docker exec -it`).
**Por que é delicado:** é a funcionalidade mais perigosa de qualquer painel, porque é execução de comandos. Por isso foi desenhada com **várias travas**.

**Como foi construído (passo a passo):**
1. **WebSocket sem biblioteca** (`websocket.py`): handshake (`Sec-WebSocket-Accept` = SHA-1 da chave + GUID fixo, em base64), quadros mascarados do cliente, ping/pong, limite de 256 KB, fragmentos. Testado com um cliente de teste que monta os quadros à mão.
2. **Política em dois níveis** (`terminal.py`): desligado por padrão no painel *e* em cada aplicação.
3. **Reautenticação:** só administrador, com senha (e código 2FA) a cada abertura; 5 falhas em 10 minutos bloqueiam.
4. **Ticket de uso único:** a confirmação devolve um ticket de 30 s preso ao IP; o WebSocket consome o ticket. Assim a URL do WebSocket nunca carrega a sessão.
5. **Verificação de `Origin`:** o navegador só conecta se a origem for o próprio painel (bloqueia páginas de terceiros).
6. **Ponte pty ↔ WebSocket:** o painel cria um pseudo-terminal e executa `docker exec -it` (ou `kubectl exec -it`). Mensagem binária = teclas; mensagem de texto JSON = redimensionar.
7. **Limites:** ociosidade (15 min), duração (60 min), sessões simultâneas (4), encerramento forçado pelo admin.
8. **Gravação:** só a **saída**, em asciicast v2, arquivo 0600; **a entrada não é gravada**.
9. **Interface:** xterm.js 6.0.0 + addon-fit (arquivos incluídos em `panel/static/vendor/`, com licença), carregados só quando a aba é aberta.

**Testes:** `tests/panel/test_terminal.py` (11): política, 2FA, ticket de uso único e IP, `Origin`, limites, fluxo completo com shell simulado, gravação, auditoria e encerramento. O shell dos testes é **de mentira** (nunca executa o que é digitado).

**Uso e checklist de validação real:** `docs/23`.

---

## 10. Acesso remoto (túnel SSH) e a CLI `tb`

- **SSH:** o painel fica em `127.0.0.1`; a pessoa abre `ssh -N -L 8090:127.0.0.1:8090 usuario@servidor` e usa `http://127.0.0.1:8090`. Decisão: **não** criamos um servidor SSH no painel (seria código de segurança novo e sem revisão); usamos o SSH que já existe, e o painel não guarda chave nenhuma.
- **CLI `tb`** (`scripts/tb`, só Python padrão): `login`, `apps`, `status`, `deploy` (acompanha os estágios, código de saída 0/1), `rollback`, `scale`, `restart`, `logs`, `env`, `shell`. O `login` troca a senha por um **token de API de 90 dias** e encerra a sessão usada para entrar; o token fica em `~/.config/terabits/config.json` (0600). O `shell` fala o mesmo protocolo WebSocket do navegador (cliente mínimo escrito à mão, modo raw do terminal, redimensionamento por `SIGWINCH`).
- **Testes:** `tests/panel/test_cli.py` (9) sobem o servidor HTTP real do painel com motor simulado e executam o `tb` como processo: login, token 0600, comandos, deploy acompanhado, deploy que falha, escala, rollback e shell.
- Passo a passo de uso: `docs/23`.

---

## 11. Migração para a AWS (ambiente de simulação com Floci)

**Pedido do grupo:** "ter pelo menos uma simulação com aquela API gratuita (Floci), vista **dentro da plataforma**, com testes passando", simulando **todos os serviços da plataforma** migrando para a AWS.

**Onde:** menu **Migração AWS** (só administrador) — é um ambiente separado dentro do painel (`migration.py`).

### 11.1 O mapeamento (o que vira o quê)
| Na plataforma | Na AWS | Como é migrado |
|---|---|---|
| Logs das aplicações | **CloudWatch Logs** | cria grupo/stream e envia as linhas |
| Backups (bancos, volumes, painel) | **S3** | cria o bucket e envia cada arquivo; confere SHA-256 |
| Variáveis secretas e senhas | **Secrets Manager** | um segredo por valor |
| Variáveis comuns (não secretas) | **SSM Parameter Store** | parâmetros em `/<prefixo>/...` |
| Imagens das aplicações | **ECR** | repositório por aplicação |
| Bancos de dados | **RDS** | instância cifrada; a senha mestra é aleatória e guardada no Secrets Manager |
| Aplicações (containers) | **ECS Fargate** | cluster, definição de tarefa e serviço com o número de réplicas |
| Domínios | **Route 53** | zona e registros |
| Redis, cron jobs, rede/HTTPS, alarmes, CI/CD, restauração dos dumps e a virada (*cutover*) | ElastiCache, EventBridge Scheduler, VPC/ALB/ACM, CloudWatch Alarms etc. | **passos manuais** descritos no plano (o emulador não cobre; ficam marcados `manual`) |

### 11.2 Como o ambiente funciona
1. **Configurar** (`migration_endpoint`, região `sa-east-1`, prefixo `terabits`). Por padrão o endereço é `http://localhost:4566`, a porta do **Floci** (`make aws-up` sobe `infra/floci/docker-compose.yml`, a mesma porta do LocalStack).
2. **Sondar** (*probe*): testa cada um dos 8 serviços e marca `ok`, `nao_suportado` ou `erro`. Se o emulador não implementa um serviço, isso aparece na tela — **não falha em silêncio**.
3. **Inventariar e planejar:** o painel lê o que existe na plataforma e monta um plano por área (logs, backups, segredos, config, imagens, bancos, computação, DNS) + passos manuais que não dá para automatizar.
4. **Ensaio** (*dry-run*): mostra o que seria feito, sem chamar a AWS.
5. **Executar:** roda em segundo plano, uma execução por vez. Cada passo termina em `ok`, `erro`, `nao_suportado`, `pulado` (ex.: backup grande demais), `manual` ou `pendente`. É **idempotente**: repetir depois de um erro refaz só o que falta, e uma segunda migração **adota** o que já existe (ex.: uma instância RDS) sem trocar a senha mestra nem incluí-la no rollback.
6. **Verificar:** confere de verdade o resultado (SHA-256 dos backups no S3, valores de segredos e parâmetros, ECR existe, RDS disponível e cifrado, ECS com as réplicas, registros do Route 53). Adulterar um objeto no emulador faz a verificação **falhar** (há teste para isso).
7. **Relatório** em Markdown e **Reverter** (*rollback*): desfaz na ordem inversa usando o "como desfazer" guardado em cada passo.

### 11.3 Travas de segurança
- **Nunca fala com a AWS de verdade:** `check_endpoint` recusa `*.amazonaws.com` e qualquer host público; só aceita loopback e redes privadas. É uma simulação, e isso é imposto no código.
- Segredos **nunca** vão para o plano, o log nem o relatório (são lidos na hora e enviados só ao emulador).
- Credenciais do emulador são fictícias (`test`/`test`).

### 11.4 Como foi construído (para explicar)
- `aws.py`: **assinatura SigV4** escrita à mão (verificada contra o vetor de teste publicado na documentação da AWS) e chamadas JSON/Query/REST/XML para os 8 serviços.
- `simulated_aws.py`: um **emulador AWS em memória** que fala o protocolo e **verifica a assinatura**. É o que roda nos testes e no `make panel-demo` (o modo demonstração já vem com o emulador ligado). Aceita injeção de falhas e de "serviço não suportado".
- `migration.py`: o plano, a execução em segundo plano, a verificação e o rollback.
- **Testes:** `tests/panel/test_migration.py` (21): vetor SigV4, bloqueio de endpoint real, credencial errada, validação de configurações, sonda, inventário e plano, execução completa + verificação + relatório, detecção de adulteração, serviço não suportado, falha e nova tentativa, rollback, ensaio, seleção de áreas, backup grande pulado, permissões, fluxo HTTP e a segunda execução adotando o RDS existente.

### 11.5 Validar com o Floci de verdade
```bash
make aws-up                      # sobe o Floci em 127.0.0.1:4566
# no painel: Migração AWS → Sondar serviços
```
Espere que **alguns serviços** apareçam como `nao_suportado` (emuladores gratuitos cobrem partes da AWS); isso é uma informação útil para o relatório, não um defeito. Se um serviço aparecer como `erro`, o texto do erro diz a chamada que falhou. **Não validado:** nunca rodamos o `aws.py` contra o Floci real. O protocolo foi implementado seguindo a documentação, então ajustes de detalhe (cabeçalhos, formato de resposta) podem ser necessários.

---

## 12. Kubernetes como destino de deploy

**Pergunta do grupo:** com o painel atual, dá para migrar para Kubernetes? **Resposta: sim, como um *segundo destino de deploy*, ao lado do Docker.** Uma aplicação escolhe onde roda; o pipeline (código, testes, build, segurança, candidato, smoke) é o **mesmo**; só os estágios de "subir" e "verificar" trocam de motor.

### 12.1 Conceitos de Kubernetes que a equipe precisa saber
| Termo | Em uma frase | Equivalente na plataforma |
|---|---|---|
| **Cluster** | O conjunto de máquinas gerenciado pelo Kubernetes | Um item em *Servidores* do tipo Kubernetes |
| **Namespace** | Uma "pasta" isolada dentro do cluster | `terabits` (configurável) |
| **Pod** | A menor unidade: um ou mais containers juntos | Uma réplica da aplicação |
| **Deployment** | "Quero N pods desta imagem" e o Kubernetes mantém e atualiza | A aplicação inteira, com suas réplicas |
| **Service** | Endereço estável para os pods | O que o proxy/health check usa |
| **Ingress** | Entrada HTTP(S) por domínio | O `domain` da aplicação (no lugar do Caddy) |
| **Secret** | Valores sensíveis | Variáveis de ambiente da aplicação |
| **PVC** | Disco persistente | Volumes da aplicação |
| **PDB** | "Nunca derrube pods demais ao mesmo tempo" | Criado quando há mais de 1 réplica |
| **Rolling update** | Troca pods aos poucos | Estratégia `rolling` |

### 12.2 Como a integração foi desenhada
- **Cluster = um registro em *Servidores*** com `kind='kubernetes'` e as colunas `kube_context`, `kube_namespace`, `kube_registry`, `kube_load_mode`, `kube_ingress_class`, `kube_issuer` (migração do banco automática).
- **O painel usa o `kubectl` da própria máquina** e o contexto escolhido do `kubeconfig`. Não guarda nenhuma credencial do cluster.
- **Cadastro:** *Servidores → Adicionar cluster Kubernetes* (`POST /api/clusters`, só admin). Valida nome, contexto, namespace, registry, classe do Ingress e ClusterIssuer, **testa** o acesso (`kubectl auth can-i create deployments`) e cria o namespace se não existir (com o rótulo Pod Security `baseline`).
- **Uma aplicação escolhe só o cluster** (não dá para misturar cluster com servidores Docker na mesma aplicação).

### 12.3 O que é criado no cluster (`kube.py`, função `manifests`)
Para a aplicação `loja`, com `replicas=3` e domínio `loja.exemplo.com.br`:
| Objeto | Detalhes |
|---|---|
| **Secret** `tb-loja-env` | Todas as variáveis de ambiente (`stringData`). O Deployment só **referencia** o Secret (`envFrom`): o valor nunca aparece no Deployment. |
| **Deployment** `tb-loja` | 3 réplicas; `RollingUpdate` com `maxUnavailable: 0` e `maxSurge: 1` (nunca fica abaixo da capacidade); anotação `terabits/env-hash` (quando uma variável muda, o hash muda e o Kubernetes **reinicia os pods**, porque Secret sozinho não reinicia nada); sondas de *readiness* e *liveness* no `health_path`. |
| **Endurecimento do container** | `allowPrivilegeEscalation: false`, `capabilities.drop: [ALL]` com apenas `NET_BIND_SERVICE` de volta (permite portas abaixo de 1024), `seccompProfile: RuntimeDefault`, `automountServiceAccountToken: false`, `requests` e `limits` de CPU e memória. |
| **Service** `tb-loja` | `ClusterIP` na porta do container. |
| **PersistentVolumeClaim** | Um por volume, `ReadWriteOnce`, 1Gi. |
| **PodDisruptionBudget** | Só se houver mais de 1 réplica. |
| **Ingress** `tb-loja` | Só se houver `domain` e classe de Ingress; com HTTPS quando há `ClusterIssuer` (anotação do **cert-manager**) — o certificado fica no Secret `tb-loja-tls`. |
| **Workers** | Mesmo Deployment, **sem** Service, Ingress nem sondas. |

**Como os manifestos são enviados:** um único JSON `List` pela **entrada padrão** do `kubectl apply -f -`. Segredos **nunca** vão para arquivo em disco nem para a linha de comando (um teste confere que o valor de uma variável secreta não aparece em nenhuma chamada do `kubectl`).

### 12.4 O deploy em cluster, estágio por estágio
1. **Código → Segurança:** idênticos ao Docker (a imagem é construída na máquina do painel).
2. **Candidato:** continua rodando **localmente** como portão de qualidade. Se a imagem não ficar saudável, **o cluster nem é tocado** (há teste).
3. **Envio da imagem** (`receive_image`), conforme `kube_load_mode`:
   - `registry`: `docker tag` + `docker push` para o registry configurado (usar em clusters reais);
   - `kind` / `minikube`: carrega a imagem direto no cluster local;
   - `none`: a imagem já é acessível ao cluster.
4. **Deploy:** `kubectl apply` e depois `kubectl rollout status` (espera os pods ficarem prontos). Se **não ficarem prontos**, o estágio falha e **o Kubernetes mantém as réplicas da versão anterior atendendo** (o `maxUnavailable: 0` garante isso).
5. **Smoke:** `/health` e `/version` pelo proxy do API server; o `/version` precisa devolver o commit publicado.
6. **Release command** (migrações): vira um **Job** com um Secret temporário, apagado ao fim.

### 12.5 Como cada recurso da plataforma se comporta em cluster
| Recurso | Comportamento |
|---|---|
| **Rollback** | Reaplica a imagem anterior (a etiqueta continua existindo); há também `rollout undo` (`rollback_native`). |
| **Escala** | Muda `replicas` do Deployment (um deploy do tipo "escala"). |
| **Variáveis** | Atualizam o Secret e o `env-hash` → reinício progressivo. |
| **Domínio / HTTPS** | Pelo **Ingress** (e cert-manager). Em cluster, a aplicação é **ignorada** no Caddy do painel. |
| **Estratégias** | Só `rolling`. `canary` e `bluegreen` são ignorados (o log avisa). |
| **Monitoramento** | Saúde pelo proxy do API server; CPU/memória por `kubectl top` (precisa do metrics-server no cluster). |
| **Logs** | `kubectl logs`. |
| **Terminal web** | `kubectl exec -it deployment/<nome>` (mesmas travas do cap. 9). |
| **Parar / retomar** | Escala para 0 e volta. |
| **Excluir a aplicação** | Remove tudo com o rótulo `terabits.workload=<nome>` (Deployment, Service, Ingress, PDB, Secret). |
| **Mover entre Docker e cluster** | Ao trocar o destino, o painel **remove o workload antigo** (container local ou Deployment) no próximo deploy. |
| **Bancos vinculados** | São containers da máquina do painel; **não são alcançáveis de dentro do cluster**. O log do deploy avisa; o caminho recomendado é apontar para um banco acessível (ex.: RDS, ver cap. 11). |

### 12.6 Testes
`tests/panel/test_kubernetes.py` (13), com um `kubectl` simulado (`FakeKubectl`): validação do cadastro e permissões, cluster offline sem permissão, manifestos endurecidos e segredos fora do Deployment, workers, conversão de unidades, deploy completo com 3 réplicas + Ingress + PDB, variável nova muda o hash, escala, monitoramento, rollback, imagem quebrada barrada antes do cluster, rollout que falha mantendo a versão anterior, recusa de misturar cluster com servidores, mover entre Docker e cluster nos dois sentidos, exclusão, terminal e Job de release.

### 12.7 Laboratório real com `kind` (**ainda não executado**)
Pré-requisitos: Docker, [kind](https://kind.sigs.k8s.io/) e `kubectl`.
```bash
make k8s-lab-up        # cria o cluster "terabits" (kind + Ingress NGINX)
```
No painel: **Servidores → Adicionar cluster Kubernetes**
- Nome `k8s-lab` · Contexto `kind-terabits` · Namespace `terabits`
- Como enviar a imagem: **kind load** · Classe do Ingress: `nginx`

Depois: **Nova aplicação** (por exemplo o template de um clique) → em *Servidores* marque **só** `k8s-lab` → *Fazer deploy*. Conferir:
```bash
kubectl --context kind-terabits -n terabits get deploy,po,svc,ing
curl -H "Host: <seu-dominio>" http://127.0.0.1:8081/health
```
Ao final: `make k8s-lab-down`. O roteiro `scripts/k8s-lab.sh` baixa o manifesto do Ingress NGINX do site do kind; **confira a URL na versão que for usar**.

**Pontos que podem precisar de ajuste no primeiro teste real:** a forma exata de saída de `kubectl top`/`rollout status` entre versões do kubectl, o tempo de espera dos pods em máquinas lentas, e o `kind load` com imagens grandes.

---

## 13. Armazenamento e catálogo de aplicações

**O que é:** a equipe escolhe **em qual disco** os dados de um banco ou serviço ficam e instala aplicativos/bancos a partir de **lojas** no estilo CasaOS/ZimaOS e Portainer, sem escrever `docker run` à mão.

### 13.1 Locais de armazenamento (aba *Catálogo → Armazenamento*)
- Um **local** é uma pasta num disco do computador do painel (ex.: `/mnt/ssd1`). O administrador cadastra; o painel confere o sistema de arquivos, o espaço livre e se o disco é diferente do disco do sistema.
- Os dados ficam em `<local>/terabits/db-<nome>/data` (bancos) e `<local>/terabits/svc-<nome>/…` (serviços do catálogo). O painel só escreve dentro de `terabits/`.
- **Travas:** caminho absoluto sem caracteres perigosos; nunca `/`, `/etc`, `/usr`, `/var/lib/docker`…; NTFS, exFAT, FAT e CIFS são **recusados** (não guardam permissões Linux); no disco do sistema só com confirmação; **se o disco for desmontado, a instalação é recusada** em vez de gravar em silêncio no disco errado; um local em uso não pode ser removido.
- Apenas discos **desta máquina**. Discos de outros servidores (NFS, SSH) ficam fora desta fase (NFS é aceito com aviso).
- A criação das pastas e a limpeza são feitas por um container descartável (`mkdir`/`rm -rf` só em `terabits/<nome>`), sem o painel precisar ser root.

### 13.2 Bancos no disco escolhido
Em *Bancos de dados → Novo banco* há agora **“Onde guardar os dados”**. Sem escolher, continua o volume do Docker de antes. Ao recriar um container (reiniciar após sumir), o painel usa a **mesma imagem e a mesma pasta** gravadas. Remover um banco **preserva os dados**; apagar exige marcar “Apagar também os dados” (fica na auditoria).

### 13.3 Fontes do catálogo (aba *Fontes*)
| Fonte | Formato | Observação |
|---|---|---|
| Embutida | — | PostgreSQL, MySQL, Redis (integrados), MariaDB, MongoDB, Valkey, Memcached. Funciona **sem internet** |
| Portainer | JSON `templates` (v2/v3) | tipo 1 (container) instala; tipos 2 e 3 (stacks) ficam como “não suportado” |
| CasaOS / ZimaOS | zip com `Apps/<Nome>/docker-compose.yml` e `x-casaos` | só compose de **um serviço**; stacks (ex.: Immich) ficam para a fase 3 |
Nada é baixado sem o administrador clicar em **Atualizar**. É possível cadastrar a sua própria loja (URL de um JSON ou zip).

### 13.4 Como o painel trata conteúdo de terceiros
O arquivo de uma loja **nunca é executado**. O painel lê um subconjunto seguro (imagem, portas, variáveis, pastas de dados, comando) com um leitor de YAML próprio (`miniyaml.py`, só biblioteca padrão, conferido contra o PyYAML em 18 arquivos reais da loja do CasaOS) e **recusa**: `privileged`, `cap_add`, `devices`, `network_mode`/`pid`/`ipc` do host, `security_opt: unconfined`, GPU/runtime, `entrypoint` próprio, `build`, `docker.sock` e pastas do sistema. YAML com âncoras, aliases ou tags é recusado. Cada item mostra o **motivo** do bloqueio. No catálogo real do CasaOS usado nos testes, 7 dos 18 apps foram bloqueados (Home Assistant, Pi-hole, Jellyfin, Plex, Portainer, Open WebUI e o stack Immich).
- Pastas do host viram pastas **dentro do disco escolhido** (ex.: `/DATA/AppData/x` → `<local>/terabits/svc-x/1-data`); pastas “compartilhadas” da loja (ex.: `/DATA/Downloads`) também são criadas lá, com aviso.
- **Senhas:** variáveis com nome de senha/segredo/token e valor vazio ou fraco (`casaos`, `password`, `admin`…) são **substituídas por senhas aleatórias**; elas aparecem **uma vez** ao instalar e depois só um administrador as revela (auditado). As variáveis ficam **cifradas** no banco do painel.
- Redes: o serviço só abre portas em `127.0.0.1`; **“abrir para a rede”** é uma escolha explícita e fica na auditoria.
- Downloads: bloqueio de SSRF (endereços de metadados `169.254.x.x` nunca; rede interna só se o administrador ligar), https obrigatório fora da rede interna, redirecionamentos conferidos de novo, limites de tamanho (JSON 8 MB, zip 150 MB, compose 2 MB).
- Só **administradores** cadastram fontes, instalam, revelam variáveis e removem.

### 13.5 Instalando
*Catálogo → Instalar*: nome, disco, variáveis (senhas em branco = geradas), portas. PostgreSQL/MySQL/Redis **oficiais** entram pelo caminho integrado (backup agendado, URL de conexão, vínculo com aplicações, página *Bancos de dados*). Os demais bancos (MariaDB, MongoDB, Valkey…) instalam como **serviço genérico**: rodam e guardam no disco escolhido, mas **sem backup automático nem injeção de URL** do painel (a conexão é manual). Em *Instalados*: iniciar, parar, reiniciar, logs, variáveis e remover (dados preservados, a menos que marcado).

### 13.6 Como testar de verdade (checklist)
1. Cadastre um disco real (`/mnt/…`) e confira o espaço e o sistema de arquivos na tela.
2. Instale PostgreSQL nele e verifique `ls <local>/terabits/db-<nome>/data` e `docker inspect` (mount do tipo bind).
3. Desmonte o disco e tente instalar: deve recusar. Monte de novo.
4. Atualize a fonte Portainer e a CasaOS (precisa de internet) e confira as contagens; instale um app simples (ex.: Vaultwarden) e acesse por túnel SSH em `127.0.0.1:<porta>`.
5. Tente instalar Home Assistant (privilegiado): deve mostrar o motivo do bloqueio.
6. Remova com e sem “apagar dados” e confira o disco.

**Limites desta fase:** não validado contra Docker real nem contra as lojas reais ao vivo (os testes usam arquivos reais baixados e um servidor local); stacks com vários serviços são a **fase 3**; sem logotipos externos (a política de segurança do painel não carrega imagens de terceiros).

---

## 14. Como explicar para outras pessoas

### 13.1 Roteiro de 5 minutos
1. **Problema (30 s):** "Publicar uma aplicação à mão é lento e arriscado. O cliente quer algo como Render/Vercel, mas aberto e barato."
2. **Solução (30 s):** "Construímos o Terabits Panel: aponta o repositório e ele publica sozinho, com testes, segurança e rollback."
3. **Demonstração (2 min):** `make panel-demo` → mostrar *Aplicações* → um deploy com os estágios → *Versões e rollback* → *Monitoramento*.
4. **Diferenciais (1 min):** segurança (cofre, 2FA), terminal web com auditoria, migração para a AWS simulada, Kubernetes como destino.
5. **Honestidade (1 min):** "Está validado por testes automáticos com simulação; o próximo passo é validar em Docker e cluster reais."

### 13.2 Perguntas que costumam aparecer
| Pergunta | Resposta curta |
|---|---|
| Por que não usar o Coolify? | Queríamos dominar e demonstrar a engenharia; o Coolify seria a alternativa de produção rápida. |
| Por que Python puro? | Zero dependências: instalar é copiar a pasta. |
| É seguro? | Cofre AES-256-GCM, 2FA, sessões, auditoria, painel só em localhost + túnel SSH; **falta revisão externa de segurança** (cap. 15). |
| E se o painel cair? | As aplicações continuam; o painel é um ponto único de falha (SQLite). |
| Funciona com Kubernetes? | Sim, como destino alternativo (cap. 12); validado por testes simulados. |
| E a AWS? | Há um ambiente de migração que simula 8 serviços contra um emulador e **recusa falar com a AWS real** (cap. 11). |
| Foi testado de verdade? | A lógica sim, com simulação. Docker/cluster/Floci reais ainda não (cap. 15). |

---

## 15. Limites, riscos e o que falta

### 15.1 O que **não** foi validado em ambiente real
| Item | Situação |
|---|---|
| Docker real (build, run, exec) e o terminal com `docker exec -it` | Só motor simulado |
| Caddy/HTTPS com domínio real e WebSocket atrás do proxy | Não testado |
| GitHub (webhook, status, Actions) | Simulado |
| Ansible e OpenTofu nos servidores | Sintaxe e simulação |
| **Kubernetes** (`kubectl` real, kind, Ingress, cert-manager, `kubectl top`) | Só `FakeKubectl`; roteiro no cap. 12.7 |
| **Catálogo e discos** (bind em disco real, lojas Portainer/CasaOS ao vivo) | Só motor simulado; testes com arquivos reais baixados e servidor local; roteiro no cap. 13.6 |
| **Floci / AWS** | Só emulador em memória próprio; protocolo implementado pela documentação |
| Teste de restauração de backup numa máquina limpa | Não feito |

### 15.2 Pendências conhecidas
1. **Validação real** de tudo acima (bloqueador antes de produção).
2. **Revisão de segurança independente** antes de expor à internet.
3. Rotação da chave mestra (hoje manual) e SSO/permissões por aplicação ou equipe.
4. Alta disponibilidade do painel (1 processo, 1 SQLite).
5. Exportação e retenção configurável da auditoria.
6. Kubernetes: bancos dentro do cluster, canário/blue-green nativos (Argo Rollouts), HPA e métricas avançadas.
7. WebAuthn/chaves de segurança no 2FA.
8. Catálogo: stacks com vários serviços (fase 3), backup/URL automáticos para MariaDB/MongoDB, discos em outros servidores.

### 15.3 Riscos (para a apresentação)
- **Terminal web = execução de comandos.** Mitigado por 7 travas, mas é a funcionalidade a revisar primeiro em um teste de invasão.
- **O painel controla o Docker da máquina** (acesso equivalente a root). Por isso: `127.0.0.1`, 2FA, túnel SSH e perfis.
- **Perder a chave mestra = perder os segredos cifrados.** Guardar cópia fora do servidor.

---

## 16. Glossário e perguntas frequentes

- **Deploy:** publicar uma versão. **Rollback:** voltar para uma versão anterior.
- **Pipeline:** sequência de estágios de verificação e publicação.
- **Imagem / container:** pacote imutável da aplicação / sua execução.
- **Réplica:** cópia da aplicação rodando em paralelo. **Health check:** URL que responde "estou bem".
- **Smoke test:** verificação rápida após o deploy. **Candidato:** versão nova rodando à parte antes da troca.
- **Canário / blue-green:** estratégias graduais ou com versão de reserva.
- **Motor:** a camada que executa containers (Docker, Kubernetes ou simulado).
- **SigV4:** assinatura de requisições da AWS. **Floci:** emulador gratuito da AWS (porta 4566).
- **TOTP / 2FA:** código de 6 dígitos que muda a cada 30 s. **Ticket:** senha de uso único e curta duração.
- **Idempotente:** repetir a operação não causa efeito duplicado.

**Perguntas frequentes**
- *Esqueci a senha do admin:* outro administrador redefine em Usuários. Se for o único, a senha inicial é definida por `PANEL_ADMIN_PASSWORD` no primeiro uso (`docs/01-INSTALACAO.md`); **não há comando de redefinição pela linha de comando** — é uma pendência (restaurar um backup do painel é o caminho de emergência).
- *O terminal não abre:* política desligada, terminal desligado na aplicação, sem 2FA ativo, container parado ou painel atrás de um proxy que não repassa WebSocket.
- *Aplicação não sobe no cluster:* `kubectl -n terabits describe pod ...` (ImagePullBackOff = imagem inacessível; veja `kube_load_mode`).
- *A migração AWS mostra `nao_suportado`:* o emulador não implementa aquele serviço; registre no relatório.

---

## 17. Comandos de bolso

```bash
make panel-demo              # conhecer a interface (dados de exemplo, sem Docker)  → http://127.0.0.1:8090  (admin / Demo-Painel-123)
make panel                   # painel de verdade
make test                    # todos os testes (sem Docker)
make aws-up | aws-down       # emulador AWS (Floci) em 127.0.0.1:4566
make k8s-lab-up | k8s-lab-down   # cluster kind local
make monitoring-up           # Prometheus + Grafana
ssh -N -L 8090:127.0.0.1:8090 usuario@servidor     # acesso remoto seguro
./scripts/tb login http://127.0.0.1:8090           # CLI
```

**Onde ler mais:** `docs/11` (painel), `12` (pipeline como código), `13` (backups/monitoramento), `14` (GitHub), `19` (rollback), `20` (infraestrutura, previews, canário), `21` (situação e pendências), `22` (marca e produção), `23` (acesso remoto, terminal e CLI).
