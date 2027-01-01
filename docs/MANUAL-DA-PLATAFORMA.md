# Manual da Opsteira

**Para quem é:** todo o grupo (Leonardo, Emerson, Halanna, Emanuella) e qualquer pessoa que precise entender, usar ou apresentar a plataforma.
**Como ler:** os capítulos 1 a 3 bastam para explicar o projeto em 10 minutos. Os outros explicam cada parte: o que ela é, **por que existe**, **como foi construída** e **como se usa**. O capítulo 15 é o roteiro de apresentação, e o 47 traz as mudanças mais novas.
**Outros documentos:** [guia rápido](GUIA-RAPIDO.md), [instalação](INSTALACAO.md), [API](API.md) e [o que mudou em cada versão](../CHANGELOG.md).

> **O que foi testado de verdade.** A maior parte dos testes automáticos imita o Docker, o GitHub e a AWS, para ser rápida. Outra parte publica, copia e restaura com Docker de verdade, a cada envio (47.13). A tabela do capítulo 16 diz, item por item, o que já rodou com o programa real e o que ainda não.

---

## Sumário
1. O que é a plataforma (em linguagem simples)
2. Visão geral e arquitetura
3. Mapa do código: o que cada arquivo faz
4. O caminho de uma publicação, passo a passo
5. Rollback, versões e estratégias de publicação
6. Dados: bancos, backups e variáveis
7. Segurança (cofre, 2FA, sessões, endurecimento)
8. Monitoramento, alertas e verificações
9. Terminal web por aplicação
10. Acesso remoto (túnel SSH) e a CLI `tb`
11. Migração para a AWS (ambiente de simulação)
12. Kubernetes como destino de publicação
13. Armazenamento e catálogo de aplicações
14. DevSecOps: segurança antes do build (shift-left)
15. Como explicar para outras pessoas
16. Limites, riscos e o que falta
17. Glossário e perguntas frequentes
18. Comandos de bolso
19. Acesso e login: captcha, entrada com Google e recuperação de senha
20. GitHub e GitLab, e o histórico de commits de cada publicação
21. Opsteira: identidade visual, interface, economia de recursos e `.gitignore`
22. Ansible: papéis reforçados e configuração gráfica na Opsteira
23. Erros de pipeline: diagnóstico, repetição automática, log e central de notificações
24. Hospedagem gratuita ou barata: Oracle Cloud (ARM), AWS e máquinas de 1 GB
25. Visual editorial, diagnóstico do ambiente e primeiros passos; o que falta para produção
26. Rumo à produção: CI do projeto, instalação em um comando, atualização pelo painel, domínio/HTTPS, registry e cache, consumo, cookie HttpOnly e política de senhas
27. Aplicações Docker Compose (vários serviços)
28. Cofres externos de segredos
29. Guardar as versões num registry
30. Restaurar tudo em uma máquina nova
31. Organizações: pessoas, papéis e rede separada
36. Rede: portas, redes entre containers, domínios e ajustes
37. Integrações: as contas de fora em um lugar só
38. Ambientes: testar antes e promover a mesma versão para a produção
39. Busca nos logs de todas as aplicações
40. Página da aplicação: o que fica em cada aba
41. Regras obrigatórias: o que nenhuma aplicação muda sozinha
42. Editor de código e playbooks escritos no painel
43. Testes de cada aplicação: do repositório, de outro repositório ou prontos
44. Horário para publicar e a fila
45. Duplicar uma aplicação e etiquetas
46. Mudança de nome: o que continua igual em quem já usa
47. Revisão de 26/12: o que mudou
48. Menos trabalho para quem desenvolve
49. Telas mais claras
50. Limites, carga e recuperação
51. Revisão de segurança
52. Projetos reconhecidos, versão da linguagem e logs
53. Fora do ar, manutenção, acessos e publicar a partir de casa
54. Duas pessoas ao mesmo tempo
55. Demora na publicação, CPU alta e ambientes

---

## 1. O que é a plataforma (em linguagem simples)

O cliente pediu uma **plataforma de publicação**: uma ferramenta onde você aponta um repositório do GitHub e ela **publica a aplicação sozinha** a cada alteração, no estilo Render, Vercel ou Railway, mas **open source, barata e portátil** (roda num servidor comum, sem depender de um provedor).

Analogia: pense em um **restaurante**. O código é a receita; o servidor é a cozinha. A plataforma é o **gerente de cozinha**: quando chega uma receita nova, ele (1) confere se a receita está completa, (2) prepara um prato de teste, (3) prova, (4) só então serve aos clientes e (5) se algo der errado, **volta para o prato anterior sem ninguém perceber**.

O que o gerente faz em termos técnicos:
- **Detecta** um commit novo (consulta o repositório a cada minuto ou recebe um aviso do GitHub);
- **Testa, constrói e verifica** a segurança;
- **Sobe** a nova versão ao lado da antiga, confere se está saudável e só então troca;
- **Volta atrás** sozinho se falhar e com **um clique** quando alguém pedir;
- **Guarda** bancos de dados, backups, variáveis secretas e tudo que a aplicação precisa;
- **Vigia**: CPU, memória, disponibilidade, alertas.

Decisão importante do grupo: **construímos nosso próprio painel** (hoje chamado **Opsteira**; o nome e a logo são editáveis em Configurações → Marca) em vez de adotar o Coolify. Motivos: aprender e demonstrar a engenharia por trás, controlar cada decisão de segurança e não depender de software de terceiros para o núcleo do produto.

---

## 2. Visão geral e arquitetura

```
 Pessoa ──navegador──▶ ┌──────────────────────────── Opsteira (1 processo Python) ───────────────────────────┐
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
| **FastAPI no servidor web** (com uvicorn) | Padrão de mercado: rotas declaradas, descrição da API gerada sozinha e um servidor mantido por muita gente. As versões e as somas ficam fixas em `panel/requirements.txt`, e o painel as instala sozinho na primeira partida (`panel/libs.py`), sem sudo e sem mexer no Python do sistema. O resto do código usa a biblioteca padrão, mais a `python3-cryptography`, que cifra o cofre. |
| **SQLite** (um arquivo) | Backup é copiar o arquivo; ideal para uma equipe pequena. Limite conhecido: sem alta disponibilidade (cap. 16). |
| **Telas em TypeScript, sem framework** (`ui/`) | Os tipos pegam erro antes de a tela abrir. O esbuild junta tudo em um arquivo só (`panel/static/app/`), que vai pronto no repositório: quem instala o painel não precisa de Node, e a primeira visita faz 2 pedidos em vez de 170. |
| **O painel chama o `docker`/`kubectl` instalados** | Reaproveita ferramentas maduras em vez de reimplementar o protocolo do Docker. |
| **Interface "Motor" com 3 implementações** | A mesma lógica de pipeline roda com Docker real, com Kubernetes ou com um **motor simulado**. É o que torna possível testar tudo sem Docker. Os testes com Docker de verdade conferem se a imitação não mente (47.13). |
| **Cookie HttpOnly no navegador, token na API** | O JavaScript da página não lê a sessão, e um cabeçalho próprio impede que outro site faça pedidos em nome da pessoa (CSRF). A API e a CLI usam token. |

---

## 3. Mapa do código: o que cada arquivo faz

Tudo fica em `panel/` (cerca de 11 mil linhas). Leia nesta ordem para entender o sistema.

| Arquivo | Responsabilidade |
|---|---|
| `__main__.py`, `cli.py`, `config.py` | Ponto de entrada (`python -m panel`), comandos do terminal, variáveis de ambiente (`PANEL_*`), encerramento limpo ao receber SIGTERM. |
| `db.py` | Esquema do SQLite e **migrações** (comandos `ALTER TABLE` aplicados automaticamente a bancos antigos). |
| `security.py` | Hash de senha, tokens, perfis (`viewer` < `dev` < `admin`), TOTP, varredura de segredos no código. |
| `vault.py` | **Cofre**: cifra com AES-256-GCM tudo que é segredo antes de gravar no SQLite. |
| `accounts.py` | 2FA por aplicativo autenticador, sessões e o **checklist de prontidão para produção**. |
| `routes/` | As rotas da API, um módulo por assunto (`account`, `apps`, `databases`, `git`, `monitoring`…). Só leem a requisição e chamam o `Panel`. |
| `web/` | Servidor web em FastAPI: `server.py` escuta a porta, `gate.py` confere todo pedido (limite, CSRF, cabeçalhos), `app.py` confere sessão e perfil e entrega às rotas, `terminal.py` é o WebSocket, `metrics.py` a porta do Prometheus. `api.py` só junta as peças. |
| `libs.py`, `requirements.txt` | Bibliotecas do servidor web, com versão e soma fixas, instaladas em `PANEL_DATA/bibliotecas` na primeira partida de cada versão. |
| `farm.py`, `builder.py`, `redislink.py` | Fila distribuída (cap. 50.7): o lado do painel, a máquina de build e a conversa cifrada pelo Redis. |
| `routines.py` | O segundo processo do painel: publicações e rotinas de fundo (cap. 50.4). |
| `service.py`, `areas.py`, `area.py` | Monta o **`Panel`** com as suas 18 **áreas** (`panel.apps`, `panel.deploys`, `panel.data`…). Cada área junta as partes de um assunto e diz em `needs` de quais outras depende. |
| `apps.py`, `deploys.py`, `servers.py`, `databases.py`, `users.py`, `notifyconfig.py`, `insights.py`, `background.py` | **O cérebro**: aplicações e variáveis; deploy, rollback e escala; servidores, clusters e domínios; bancos; usuários; canais de aviso; números da visão geral; rotinas em segundo plano. |
| `errors.py` | `PanelError`, o erro de negócio que vira mensagem na tela. |
| `pipeline.py`, `pipelinechecks.py`, `pipelinerelease.py`, `pipelinebase.py` | A publicação em **estágios** (cap. 4): a sequência; os estágios que só validam; os que mudam a produção e voltam atrás; as peças comuns. |
| `stackdetect.py` | Reconhece Node.js, Python, Java, Go e sites estáticos e **gera o Dockerfile** quando o repositório não tem um. |
| `appstate.py` | A situação de cada aplicação em uma palavra (no ar, fora do ar, agendada, aguardando aprovação…): fonte única para todas as telas. |
| `ui/src/` | A interface em TypeScript: `main.ts` (entrada), `core/` (API, componentes, rotas, gráficos, acessibilidade) e `views/` (uma tela por arquivo; `make ui` compila para `panel/static/app/`; as telas com abas têm uma pasta com o mesmo nome e um arquivo por aba, como `views/ansible/` e `views/devsecops/`; `views/app/` são as abas da aplicação e `views/settings/` os cartões de Configurações). |
| `engine.py` | `DockerEngine`: roda `docker` local ou por SSH. Define a interface que os outros motores imitam. |
| `simulated.py` | **Motor simulado**: cada "container" é um servidor HTTP de verdade numa porta, então os health checks são reais; mais o `FakeKubectl`. Usado nos testes e no `make panel-demo`. |
| `authx.py`, `googlelogin.py`, `recovery.py`, `otp.py`, `captcha.py`, `ui/src/views/login.ts` e `access.ts` | **Acesso e login** (cap. 19): captcha, Google (OpenID Connect), recuperação de senha, e-mail verificado, tela de login e página *Acesso e login* |
| `updater.py`, `releases.py`, `trial.py`, `bootguard.py`, `hookwizard.py`, `usage.py`, `pwpolicy.py`, `scripts/install.sh`, `bandit.yaml`, `tests/ui/` | **Atualização pelo painel, assistentes de webhook e domínio, consumo e cache de build, política de senhas, instalação em um comando e testes de interface** (cap. 26) |
| `docs/GUIA-RAPIDO.md`, `docs/INSTALACAO.md`, `docs/API.md` | Guia curto, instalação e API. A lista de rotas da API sai do código (`apidoc.py`) |
| `doctor.py`, `extras.py` | **Diagnóstico do ambiente** e instalação das ferramentas opcionais (cap. 25) |
| `firststeps.py` | **Primeiro acesso guiado**: leitura do repositório e primeiros passos (cap. 25.3) |
| `static/css/`, `ui/src/core/` | Design System da interface (cap. 25.1 e `OPSTEIRA_DESIGN_SYSTEM.md`) |
| `ansiblecfg.py`, `ansiblespec.py` (campos e validação), `ansiblejobs.py` (execução), `ansiblerepos.py` (playbooks de repositórios Git), `ansibletasks.py` (modelos, agenda e sequências), `ui/src/views/ansible/` | **Ansible gráfico** (cap. 22): catálogo de variáveis, validação, cofre de segredos, execução (validar/simular/aplicar) com log ao vivo, versões; a tela *Notificações* fica em `ui/src/views/inbox.ts` |
| `inbox.py`, `diagnose.py` | **Central de notificações** e **diagnóstico de erros** (cap. 23): regras de causa (rede, DNS/proxy, TLS, Git, Docker…), resumo, teste de conexão do repositório |
| `gitlab.py`, `github.py`, `history.py`, `ui/src/views/app/history.ts` | **Git e histórico** (cap. 20): GitHub + GitLab (status, CI, previews, webhooks), captura e tela do histórico de commits |
| `devsecops/`, `secops.py`, `imagetrust.py`, `runtimesec.py` | **DevSecOps** (cap. 14): scanners de segredos/SAST/SCA, política por preset, exceções com validade, registries isolados, SBOM + atestado, runtime endurecido, postura do host, rotação da chave mestra. |
| `kube.py` | `KubeEngine`: gera os manifestos Kubernetes e fala com o cluster pelo `kubectl` (cap. 12). |
| `gitops.py`, `repoconfig.py` | Clonar/atualizar repositórios; ler o `opsteira.toml` (pipeline como código). |
| `appconfig.py`, `templates.py` | Modelos por linguagem, grupos de variáveis, volumes, exportar/importar; templates de um clique. |
| `versions.py`, `rollout.py` | Central de versões/rollback; canário e blue-green. |
| `pipedefaults.py` | Pipeline padrão: os ajustes que valem para todas as aplicações que seguem o padrão. |
| `pipecode.py` | Código da pipeline: a linha de cada erro e a conversão do padrão entre os ajustes e o TOML. |
| `jobs.py`, `previews.py` | Workers e cron jobs; ambientes de **preview por Pull Request**. |
| `environments.py`, `pipelinepromote.py` | Ambiente de **teste** de cada aplicação e a **promoção** da mesma imagem para a produção (capítulo 38). |
| `backups.py`, `restoring.py`, `servicebackup.py`, `restoretest.py`, `pitr.py`, `rebuild.py`, `offsite/` | Backups de bancos, volumes, serviços do catálogo e do próprio painel; teste de restauração (cap. 47.6); reconstrução em máquina nova (cap. 30); cópia cifrada fora do servidor (cap. 47.5). |
| `monitor.py`, `usagealerts.py`, `certwatch.py`, `heartbeat.py`, `observability.py`, `monversions.py`, `checks.py`, `notify.py`, `telegram.py`, `actions.py` | Métricas, situação do Prometheus e do Grafana, alertas (os de uso e de HTTPS no cap. 47.7), verificações contínuas, notificações (webhook/e-mail) e links de ação seguros. |
| `github.py`, `ansible.py`, `infra.py` | GitHub (status no commit, CI como porta de qualidade), monitoramento do Ansible, OpenTofu/Terraform. |
| `proxy.py` | Gera o Caddyfile: domínio por aplicação, HTTPS automático, balanceamento. |
| `offpage.py`, `visits.py` | A página que o visitante vê quando o site não atende, o modo manutenção e a contagem dos acessos. |
| `tunnel.py` | O túnel da Cloudflare, para publicar sem abrir portas. |
| `clients.py`, `statuspage.py`, `orgs.py`, `orgnet.py`, `clientaccess.py`, `brand.py`, `diagram.py`, `diagnose.py`, `dockerhost.py` | Organizações, pessoas, rede separada e página de status pública (cap. 31); marca (white label); diagrama; diagnóstico de falhas; gerenciador dos containers Docker da máquina. |
| `websocket.py`, `terminal.py` | WebSocket (RFC 6455) escrito à mão e o terminal web (cap. 9). |
| `aws.py`, `simulated_aws.py`, `migration.py` | Cliente AWS mínimo com assinatura SigV4, emulador AWS em memória e o ambiente de migração (cap. 11). |
| `demo.py` | Dados de exemplo para conhecer a interface sem Docker. |

Fora de `panel/`: `scripts/tb` (CLI), `ansible/` (instala o painel e o monitoramento em servidores), `infra/tofu/` (OpenTofu), `infra/floci/` (emulador AWS), `lab/` (laboratórios), `monitoring/` (Prometheus, Grafana, Alertmanager), `apps/hello-api` (aplicação de exemplo), `tests/panel/` (testes).

### As áreas do painel
Até a 3.6.0, uma classe só juntava 110 partes: qualquer uma chamava qualquer outra, e não dava para ver quem dependia de quem. Agora são 18 áreas:

| Área | Assunto | Área | Assunto |
|---|---|---|---|
| `access` | login, sessões e pessoas | `monitoring` | métricas, alertas e logs |
| `orgs` | organizações e página de status | `git` | GitHub, GitLab e webhooks |
| `apps` | aplicações, variáveis e domínios | `assistant` | assistente de IA |
| `deploys` | publicação, fila e voltar versão | `security` | DevSecOps e varreduras |
| `testing` | testes, workers e tarefas agendadas | `vaults` | cofres de senhas externos e hospedados |
| `network` | redes, portas e rede local | `catalog` | Catálogo e serviços |
| `machines` | servidores, Docker, arquivos e terminal | `ansible` | Ansible |
| `data` | bancos de dados | `cloud` | OpenTofu, AWS e migração |
| `copies` | backups e restauração | `system` | versão, diagnóstico e rotinas |

- Dentro da própria área: `self.metodo()`. De outra área: `self.p.deploys.start_deploy(...)`, e a outra área precisa estar em `needs`.
- Nas rotas e nos comandos: `panel.deploys.start_deploy(...)`. O nome curto (`panel.start_deploy`) continua valendo só para os testes e para a conversa entre os dois processos (cap. 50.4).
- `tests/panel/test_areas.py` falha quando uma área usa outra sem declarar, quando dois lugares têm o mesmo nome e quando se chama um nome que não existe.

### Como os testes funcionam (importante para explicar a confiabilidade)
- `make test-panel` roda os testes em partes ao mesmo tempo (`-n auto`, do pytest-xdist): menos de 3 minutos em 4 núcleos, contra quase 10 em sequência. Cada parte tem a sua faixa de portas (`tests/panel/conftest.py`). Não abra vários `pytest` soltos ao mesmo tempo sem `-n`: eles usariam as mesmas portas. Quem já tinha o `.venv` precisa rodar `make setup` de novo.
- O `DockerEngine` de verdade também é testado sem Docker: `tests/panel/dockercli.py` põe no caminho um programa `docker` de mentira, que responde o que o teste combinou e anota cada comando recebido. `tests/panel/miniredis.py` faz o mesmo papel para a fila distribuída.
- **Tipos:** `make types` confere o Python com o mypy (`mypy.ini`), e `make check-ui` confere as telas. Dois números só podem baixar: o de funções sem o retorno declarado (`tests/panel/test_types.py`) e o de valores sem tipo nas telas (`LOOSE`, em `scripts/check-ui.sh`).
- `pytest tests` roda sem Docker: o painel é instanciado com o **motor simulado** e um repositório git temporário.
- Cada capítulo abaixo diz quais testes cobrem aquela parte. Para ver tudo: `make test-panel`.
- Um teste "passa" quando o *comportamento descrito* acontece no simulador. Isso não prova que o Docker real se comporta igual; por isso existem também os testes de `tests/docker/`, com Docker de verdade (47.13).

---

## 4. O caminho de uma publicação, passo a passo

Arquivo: `pipeline.py`. A tela mostra os estágios como no GitLab, cada um com status, tempo e log.

```
Código → Pré-verificação → Análise do código → Testes → [seus estágios] → Build → Segurança → [CI] → [Aprovação] → [Backup] → [Release] → Candidato → [Canário/Blue-green] → Deploy → Smoke → [Testes depois de publicar]
```
(colchetes = só aparecem se configurados)

| Estágio | O que faz | Por que existe |
|---|---|---|
| **Código** | Clona/atualiza o repositório no branch escolhido e anota o commit. | Reprodutibilidade: cada publicação sabe exatamente qual commit publicou. |
| **Pré-verificação** | Falha cedo: Docker de cada destino, Dockerfile, **disponibilidade e login das imagens do `FROM`**, sintaxe do comando de release, variáveis do `.env.example`, espaço em disco (cap. 14.1). | Erros de ambiente aparecem antes do build, não no meio. |
| **Análise do código** | **Segredos no código e no histórico do Git, SAST, SCA (OSV), tags mutáveis**, avaliados pela política (avisa/bloqueia) e pelas exceções com validade (cap. 14.2–14.4). | Segurança **antes** do build (shift-left). |
| **Testes** | Roda os testes cadastrados na aba *Testes* (cap. 43) e o comando de teste da pipeline, cada um num container isolado. | Não publicar o que não passa nos testes. |
| **Build** | `docker build` e etiqueta a imagem com `<número>-<commit>`. | A imagem fica guardada: é ela que permite o rollback sem reconstruir. |
| **Segurança** | Confere o Dockerfile (usuário não-root, HEALTHCHECK, versão da base), procura vulnerabilidades na imagem com o Trivy (cap. 14.9) e **gera o SBOM e o atestado assinado** da imagem. | Impedir que uma imagem vulnerável vá para produção e permitir provar que a imagem publicada é a construída. |
| **CI** | Espera o resultado do GitHub Actions no commit. | Usar o CI existente como porta de qualidade. |
| **Aprovação** | Pausa até um administrador aprovar (o link da notificação só **abre uma tela de confirmação**, nunca executa sozinho). | Controle humano em aplicações críticas. |
| **Backup / Release** | Faz backup dos bancos vinculados; roda o comando de *release* (ex.: migrações). | Mudança de banco com rede de segurança. |
| **Candidato** | **Confere a integridade do artefato** e sobe a nova versão **numa porta à parte, sem tirar a antiga do ar**, e espera o health check. Se falhar: **a produção nem foi tocada**. | O ponto-chave de segurança da publicação. |
| **Deploy** | Troca as réplicas uma a uma (ou canário/blue-green). | Zero ou mínimo de indisponibilidade. |
| **Smoke** | Confere `/health` e `/version` (que deve devolver o commit publicado) em cada réplica. Se falhar: **rollback automático**. | Garantir que a versão no ar é a que pensamos. |
| **Testes depois de publicar** | Roda os testes marcados para esse momento (cap. 43). Se um que barra falhar: **rollback automático**. | Conferir o caminho que a pessoa usa, com a versão já no ar. |

**Gatilhos:** commit novo detectado (a cada 60 s por `git ls-remote`, ou webhook do GitHub com assinatura HMAC), botão "Publicar", `tb deploy`, rollback e escala.

**Pipeline como código:** o arquivo `opsteira.toml` na raiz do repositório vale mais que a tela. Também dá para editar tudo em *Configurar, Pipeline*, por formulário ou por código. Tudo o que o arquivo aceita, e todo campo é opcional:

```toml
[app]
port = 3000
health_path = "/health"

[build]
context = "."                      # pasta dentro do repositório
dockerfile = "Dockerfile"

[test]
image = "node:22-alpine"
command = "npm ci && npm test"

[[stage]]                          # até 10 etapas suas, depois dos testes e antes do build
name = "lint"
image = "node:22-alpine"
command = "npm ci && npm run lint"
allow_failure = true               # se falhar, avisa e continua

[security]
trivy = true                       # procura falhas conhecidas na imagem
trivy_block = false                # true: falha crítica barra a publicação
policy = "standard"                # basic, standard ou strict (cap. 14)

[release]
command = "npm run migrate"        # roda na imagem nova, antes de publicar

[deploy]
approval = true                    # um administrador aprova
backup = true                      # copia bancos e volumes antes
require_ci = false                 # espera o GitHub Actions ou o GitLab CI

[resources]
memory = "512m"
cpus = "1"

[runtime]                          # também: read_only, tmpfs, user e network_isolation (cap. 14)
pids_limit = 200

[env]                              # variáveis sem segredo
LOG_LEVEL = "info"
```

Um erro no arquivo para a publicação na etapa *Código*, com a lista do que corrigir. Sem mexer na produção.

**De onde vem o valor de uma variável,** da que vale menos para a que vale mais: variáveis comuns (grupos), `[env]` do `opsteira.toml`, variáveis da aplicação e endereços dos bancos vinculados.

**Testes que cobrem:** `test_panel.py`, `test_phase2.py` a `test_phase6.py` (fluxo completo, falhas, aprovação, CI, canário, previews, workers).

---

## 5. Rollback, versões e estratégias de publicação

- **Rollback automático:** se o candidato não ficar saudável a produção não é tocada; se o smoke test falhar depois da troca, todas as réplicas voltam.
- **Cancelar uma publicação:** abra a publicação em andamento, na aba *Publicações*, e clique em *Cancelar* (ou `tb cancel minha-app`). O build, os testes e as esperas param na hora, e a versão no ar continua. Backup, comando de release e troca de réplica terminam antes de parar, para não ficarem pela metade; se a troca já tinha começado, a versão anterior volta sozinha. O que o release já mudou no banco continua mudado, e a publicação avisa. Quem cancelou fica na Auditoria.
- **Rollback manual:** aba *Versões e rollback* → "Voltar para esta versão". **Reaproveita a imagem antiga** (sem rebuild, em segundos). Antes de voltar, o painel confere: a imagem ainda existe? as migrações de banco são compatíveis? (`versions.py`). Opção de fazer backup antes.
- **Estratégias:** `rolling` (padrão), `canary` (a versão nova recebe uma fração do tráfego e sobe por etapas) e `bluegreen` (a nova sobe inteira e o tráfego troca de uma vez, com a antiga de reserva). Código em `rollout.py`.
- **Troca sem queda pelo domínio:** a versão antiga recebe um pedido para encerrar e tem até 10 segundos para terminar o que estava respondendo. Com o proxy ligado, o painel espera 3 segundos entre uma réplica e a próxima, para o domínio voltar a usar a que acabou de subir. Com uma réplica só, quem chega no meio da troca espera até 5 segundos; se a aplicação demora mais que isso para subir, use duas réplicas.
- **Previews por Pull Request:** cada PR aberto ganha uma cópia temporária com URL própria. Por segurança, PRs vindos de *fork* são ignorados, a cópia não recebe a URL do banco de produção e não roda comando de release.
- **Workers e cron:** processos contínuos sem porta e comandos agendados (`jobs.py`).

---

## 6. Dados: bancos, backups e variáveis

- **Bancos:** PostgreSQL, MySQL, MariaDB, MongoDB ou Redis em container com volume e senha gerada. Ao vincular, o painel injeta `DATABASE_URL`, `MONGODB_URI` ou `REDIS_URL`. A senha **nunca** vai na linha de comando (usa variável de ambiente do processo), e revelar a senha exige administrador e fica na auditoria.
- **Variáveis:** por aplicação e em **grupos compartilhados**; as marcadas como *secretas* aparecem mascaradas (`••••`) e são cifradas no cofre. O endpoint de exportação **não** inclui segredos.
- **Backups:** bancos (agendados, com retenção, restauração protegida), volumes das aplicações e o próprio painel (com cópia externa e conferência de hash). Arquivos de backup ficam com permissão 0600. Os volumes têm agenda própria (24 h, guarda 3); durante a cópia, os containers que usam o volume ficam parados por alguns instantes, para o arquivo não sair pela metade. Para levar tudo a outra máquina, veja o cap. 30.
- **Restaurar:** o estado atual vai antes para outro backup.
  - Volume: todos os containers que o usam param antes da troca dos arquivos e voltam depois, o banco primeiro. Se a troca falha, os dados de antes voltam.
  - MongoDB, MySQL e MariaDB vinculados: as aplicações saem do ar durante a restauração e voltam sozinhas, porque uma gravação no meio a deixaria incompleta. Com PostgreSQL e Redis, elas continuam no ar.
  - Durante uma publicação ou reinício da aplicação, a restauração é recusada.
  - Se o banco do backup foi removido, escolha outro do mesmo tipo. Um backup de MongoDB ou MariaDB com mais de um banco só entra em um com o nome do original.
  - Código: `panel/restoring.py`. Testes: `tests/panel/test_restoring.py` e `tests/docker/test_data.py`.
- **Volumes:** persistem dados entre versões. No Kubernetes viram `PersistentVolumeClaim` (cap. 12).

### 6.1 Rollback quando o banco mudou
Conferido com Docker e PostgreSQL de verdade, em uma aplicação que roda a migração no comando de release:

| O que a versão nova fez no banco | Voltar para a versão antiga |
|---|---|
| Criou uma coluna | Funciona, e nenhum dado se perde |
| Renomeou uma coluna que a versão antiga usa | A versão antiga não passa na verificação; a nova continua no ar |
| A migração falhou no meio | A publicação para antes da troca; a versão no ar e os dados não mudam (a migração do teste usava uma transação) |

Para voltar no segundo caso, restaure o backup *antes de publicar* na tela **Backups** e faça o rollback logo depois. Entre um e outro a versão nova dá erro, e o que foi gravado depois do backup se perde (o painel guarda antes uma cópia do banco atual). O diagnóstico do rollback que falhou já indica qual backup usar.

Os backups automáticos (antes de publicar, de rollback e de restauração) são limitados: ao fazer um novo antes de uma publicação ou rollback, ficam os **20 mais recentes** de cada banco ou volume. Os manuais e os agendados seguem a regra própria.

### 6.2 MariaDB e MongoDB
Funcionam como os outros bancos: backup a cada 24 h (guarda 7), restauração protegida, URL, vínculo e reconstrução em máquina nova.

- **Já instalados pelo catálogo:** ao abrir o painel atualizado, passam da lista de serviços para *Bancos de dados*. O container e os dados não são tocados. Vale também para imagens de outras lojas, como a do LinuxServer, desde que a senha do administrador esteja nas variáveis; sem ela, o MariaDB continua como serviço, sem backup automático.
- **MariaDB:** o backup leva todos os bancos criados por vocês. Usuários e permissões extras do servidor não entram. Restaurar troca cada banco por inteiro.
- **MongoDB:** o backup leva todos os bancos; ao restaurar, as contas do servidor ficam como estão, e coleções criadas depois do backup não são apagadas. A partir da versão 5, o MongoDB só liga em um processador com AVX. Quando o servidor não tem, o painel instala a 4.4, que não recebe mais correções do fabricante: deixe o banco só na rede interna. Em uma máquina virtual, escolher o tipo de processador `host` costuma liberar o AVX.
- O vínculo do MongoDB entrega a conta de administrador do servidor em `MONGODB_URI`.
- **Dentro de um Docker Compose:** o banco é salvo com os volumes da aplicação (cap. 27), e não por aqui.

**Código:** `panel/dbengines.py` reúne o que muda de um banco para outro. **Testes:** `tests/panel/test_dbengines.py`.

---

### 6.3 A página de um banco

Em *Bancos de dados*, o nome abre a página do banco. **Resumo** mostra tamanho, memória, conexões, quem usa e a última cópia. **Tabelas** (ou coleções, ou chaves) mostra o que há nele; para o administrador, o nome abre as primeiras linhas. **Consulta** aceita um comando que só lê, até 200 linhas e 15 segundos.

- **Só leitura de verdade:** no PostgreSQL, no MySQL e no MariaDB a consulta entra com a conta `opsteira_leitura`, que o próprio banco impede de mudar dados. No MongoDB só há busca com filtro, e no Redis só uma lista de comandos que leem. Cada leitura vai para a Auditoria com o texto da consulta (`dbquery.py`, `dbpage.py`).
- **Trocar a senha:** o painel cria outra, troca no banco, recria o container com ela e reinicia as aplicações vinculadas, se a pessoa quiser. Quem copiou a senha à mão precisa receber a nova.
- **Trazer um banco de fora:** crie o banco na mesma versão do servidor antigo, ou em uma mais nova, e use *Importar um arquivo*. Aceita `.sql`, `.sql.gz` e `.dump` (PostgreSQL), `.sql` e `.sql.gz` (MySQL e MariaDB), `.archive` e `.archive.gz` (MongoDB) e `.rdb` (Redis). Linhas de dono, permissão e nome de banco do outro servidor são retiradas. O conteúdo anterior vira um backup, que volta se o arquivo for recusado (`dbimport.py`).

### 6.4 Quando um banco não inicia

O cartão do banco mostra *não inicia* com o motivo, e a página dele explica a causa, o que fazer e a linha do log que mostrou isso (`dbtrouble.py`). O mesmo texto vai no alerta. O painel reconhece: processador sem AVX, kernel incompatível com a versão do MongoDB, dados de outra versão, pasta de dados ocupada, falta de memória, disco cheio, pasta sem permissão ou só para leitura, dados danificados e porta ocupada. Nos outros casos, ele diz que não reconheceu e mostra a última linha de erro.

*Usar a versão 4.4* (ou a 7) aparece quando trocar a versão resolve. O painel recria o container com o mesmo nome, senha e vínculos, e só faz isso com a pasta de dados vazia.

**Testes:** `tests/panel/test_dbtrouble.py` e, com Docker de verdade, `tests/docker/test_dbtrouble.py`.

### 6.5 Quando a aplicação precisa de um banco

O painel lê o `.env.example`, o `docker-compose.yml` e o código, também em subpastas como `backend/`, para saber qual banco o projeto procura e em que variável (`dbneeds.py`).

- **Antes de publicar:** o guia mostra a variável com *Criar um banco* já escolhido. A pré-verificação avisa quando falta.
- **Quando falha:** a página da publicação e o *Resumo* dizem se falta o banco, se ele está vinculado em uma variável que o código não lê ou se está fora do ar. O botão cria ou vincula, espera o banco responder e publica de novo. A notificação leva o mesmo motivo.
- **Ao vincular à mão:** o nome da variável já vem como o código espera.

É um aviso, e não uma barreira: um projeto pode ter um endereço próprio no código. Com SQLite como alternativa, ou mais de um banco possível, o painel não sugere nada. Redis só aparece quando o log da falha fala dele.

**Testes:** `tests/panel/test_dbneeds.py`.

## 7. Segurança

| Camada | Como funciona | Arquivo |
|---|---|---|
| **Cofre** | AES-256-GCM para variáveis secretas, senhas de bancos, tokens (Git/GitHub), chaves de IA, SMTP, webhooks e variáveis de infraestrutura. Chave mestra em `PANEL_MASTER_KEY` ou `data/master.key` (0600). Sem a biblioteca `python3-cryptography` o painel não liga e diz o comando que falta (até a 2.4.1 ele usava outra cifra; o que foi gravado com ela passa sozinho para o AES-GCM na primeira partida). **Banco cifrado sem a chave não sobe** (não cria outra em silêncio). **Guarde uma cópia da chave fora do servidor.** | `vault.py` |
| **Perfis** | `viewer` (só vê), `dev` (opera), `admin` (tudo). Ações perigosas (remover, revelar senha, terminal, migração) são só do admin. | `security.py` |
| **Login** | Senha forte, bloqueio após falhas (por usuário + IP), erro genérico, **captcha** (embutido ou Turnstile/hCaptcha/reCAPTCHA), **entrar com o Google** e **esqueci minha senha** por e-mail (cap. 19). | `service.py`, `authx.py` |
| **2FA (TOTP)** | Aplicativo autenticador, 10 códigos de recuperação, bloqueio de reuso do mesmo código. Política "exigir 2FA dos administradores". | `accounts.py` |
| **Sessões** | Lista com dispositivo/IP, encerrar uma ou todas; expiram por inatividade e por tempo total; trocar a senha encerra as outras. | `accounts.py` |
| **Tokens de API** | Em *Configurações, Minha conta*. A pessoa escolhe a validade (7, 30, 90 ou 365 dias) e o que o token faz: só ler, só publicar uma aplicação ou tudo o que a conta pode. Nunca passa do perfil da conta. | `apitokens.py` |
| **Endurecimento** | Limite de requisições (429), cabeçalhos de segurança, HSTS com HTTPS, logs sem query string, arquivos 0600, `/healthz` e `/readyz`, painel em `127.0.0.1` por padrão. | `api.py`, `logs.py` |
| **Aplicações** | Containers com limite de memória/CPU, sem privilégios extras; segredos nunca em linha de comando nem em arquivo. | `engine.py` |
| **Auditoria** | Quem fez o quê, quando e de onde, inclusive abrir terminal e revelar senha. Busca, exportação e tempo de guarda no cap. 34. | `auditlog.py`, `db.py` |
| **Prontidão** | Segurança → *Prontidão para produção*: 19 verificações com nota. | `accounts.py` |
| **DevSecOps** | Segredos/SAST/SCA antes do build, política por preset, exceções com validade, registries isolados, SBOM + atestado, runtime endurecido, postura do host e rotação da chave mestra. **Capítulo 14.** | `devsecops.py`, `secops.py` |

**Marca (white label):** nome, cor, logo e textos configuráveis (logo SVG validado: sem scripts, servido com `sandbox`). Fica em *Configurações, Marca*, só para administradores, e vale na tela de entrada, no navegador, nos e-mails e na página de status. A cor precisa ter contraste com o texto, e *Restaurar padrão* volta ao original.

---

## 8. Monitoramento, alertas e verificações

- **Dentro do painel:** CPU, memória, latência e disponibilidade por aplicação e por servidor, coletados a cada intervalo (`monitor.py`); métricas DORA; diagrama da plataforma.
- **Prometheus + Grafana** (opcional): o administrador liga e desliga em Monitoramento, aba Grafana ou Prometheus. A primeira vez baixa cerca de 700 MB; ligado, usa perto de 300 MB de memória. A senha do Grafana é criada pelo painel e aparece na tela. Desligar guarda o histórico. Pelo terminal continua valendo `make monitoring-up`. o painel expõe `/metrics` **protegido por token** (`make metrics-token`).
- **De onde vem "no ar":** do próprio painel, que testa cada aplicação publicada e cada serviço do catálogo a cada 15 segundos e entrega o resultado ao Prometheus em `opsteira_workload_up`. A aplicação não precisa ter nada instalado.
- **Aplicações e serviços do catálogo são contados à parte,** com os mesmos nomes no painel e no Grafana: "Aplicações no ar" (o que sai dos seus repositórios) e "Serviços do catálogo no ar" (programas instalados pelo Catálogo, como o Jellyfin). A Visão geral lista os serviços com a situação e o botão Abrir. Serviço desligado de propósito não conta como fora do ar. Contas de organização não veem os serviços, que são da plataforma.
- **Métricas próprias (opcional):** se a aplicação publica `/metrics`, o painel descobre sozinho e o Prometheus passa a ler, através do painel (`/sd/apps` e `/app-metrics/<aplicação>/<réplica>` na porta de métricas, com o mesmo token), porque ela escuta só em 127.0.0.1. É daí que saem requisições e erros 5xx por segundo. Não há endereço para editar no `prometheus.yml`. Em cluster ainda não funciona.
- **Tela Monitoramento, aba Prometheus:** mostra o que é lido, o que falhou, por quê e o que fazer. Comece por ela quando um gráfico aparecer vazio (`observability.py`).
- **Depois de atualizar o painel:** ele percebe em alguns minutos que `prometheus.yml`, `alerts.yml` ou `alertmanager.yml` mudaram e reinicia só o Prometheus ou o Alertmanager criados por esta pasta. O histórico fica.
- **Versões dos programas:** Prometheus 3.13 (linha com suporte longo, até julho de 2027), Alertmanager 0.35, Grafana 13.4 e Node exporter 1.13. Quando uma atualização do painel traz versões novas, a aba Prometheus avisa e o botão **Atualizar** baixa e recria só esses containers, com a mesma senha do Grafana e o mesmo histórico (`monversions.py`). Sem internet, as versões atuais continuam no ar. Pelo terminal, `./scripts/opsteira.sh up` faz o mesmo. O Grafana não baixa plugins extras nem envia estatísticas de uso.
- **Memória do Grafana:** na versão 13, cada tipo de fonte de dados é um programa separado e sempre ligado. A Opsteira usa só o Prometheus e o Alertmanager e desliga os outros 14; assim o Grafana usa cerca de 140 MB no lugar de 320. Se vocês ligam o Grafana direto a outro banco, ao Loki ou ao CloudWatch, escrevam `GRAFANA_DISABLE_PLUGINS=` (vazio) em `monitoring/.env` e rodem `./scripts/opsteira.sh up`.
- **Alertas:** regras em `monitoring/alerts.yml` e Alertmanager; cada regra diz o que houve e o que fazer. As marcadas com `origem: painel` não geram segundo aviso, porque o painel já avisa disso; notificações do painel por webhook (Slack/Teams/Discord) e e-mail.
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

**Como usar:**
1. Um administrador liga a política em *Configurações, Terminal web*. Ali também ficam a exigência de 2FA para abrir o terminal, os limites de tempo e por quantos dias guardar as gravações (90).
2. Um administrador liga o terminal **na aplicação**, em *Ações, Terminal*.
3. Quem abre precisa ser administrador, ter 2FA ativo (se a política exigir) e digitar a senha de novo a cada vez.
4. As gravações e o botão para encerrar uma sessão aberta ficam em *Configurações, Terminal web*.

---

## 10. Acesso remoto (túnel SSH) e a CLI `tb`

- **SSH:** o painel fica em `127.0.0.1`; a pessoa abre `ssh -N -L 8090:127.0.0.1:8090 usuario@servidor` e usa `http://127.0.0.1:8090`. Decisão: **não** criamos um servidor SSH no painel (seria código de segurança novo e sem revisão); usamos o SSH que já existe, e o painel não guarda chave nenhuma.
- **CLI `tb`** (`scripts/tb`, só Python padrão): `login`, `apps`, `status`, `deploy` (acompanha os estágios, código de saída 0/1), `rollback`, `scale`, `restart`, `logs`, `env`, `shell`. O `login` troca a senha por um **token de API de 90 dias** e encerra a sessão usada para entrar; o token fica em `~/.config/opsteira/config.json` (0600). O `shell` fala o mesmo protocolo WebSocket do navegador (cliente mínimo escrito à mão, modo raw do terminal, redimensionamento por `SIGWINCH`).
- **Testes:** `tests/panel/test_cli.py` (9) sobem o servidor HTTP real do painel com motor simulado e executam o `tb` como processo: login, token 0600, comandos, deploy acompanhado, deploy que falha, escala, rollback e shell.

**Túnel SSH, caso a caso** (deixe o comando rodando no seu computador):

| Situação | Comando |
|---|---|
| O normal | `ssh -N -L 8090:127.0.0.1:8090 usuario@servidor`, e abra `http://127.0.0.1:8090` |
| A porta 8090 já está em uso no seu computador | `ssh -N -L 9090:127.0.0.1:8090 usuario@servidor`, e abra a porta 9090 |
| O servidor fica atrás de outro | `ssh -N -J usuario@bastiao -L 8090:127.0.0.1:8090 usuario@servidor` |
| Túnel permanente | `autossh -M 0 -f -N -L 8090:127.0.0.1:8090 usuario@servidor` |

**CLI `tb`, os comandos:**

```bash
ln -s "$PWD/scripts/tb" ~/.local/bin/tb      # opcional: usar só "tb"
tb login http://127.0.0.1:8090 --user admin  # pede a senha e o código 2FA, se houver
tb apps
tb status minha-app
tb up                        # na pasta do projeto: cadastra, publica e mostra o endereço (cap. 48.7)
tb deploy minha-app          # acompanha cada etapa até o fim
tb cancel minha-app          # para a publicação em andamento
tb rollback minha-app        # --version N escolhe a versão
tb scale minha-app 3
tb restart minha-app
tb logs minha-app
tb env minha-app             # segredos aparecem mascarados
tb shell minha-app           # terminal no container (administrador)
tb logout
```

Em automações, use `TB_URL` e `TB_TOKEN`. `tb deploy` termina com erro se a publicação falhar, então serve como etapa de outra pipeline. Para cancelar o acesso, encerre a sessão `tb@<computador>` em *Configurações, Minha conta*. Outros programas usam a [API](API.md).

---

## 11. Migração para a AWS (ambiente de simulação)

**Pedido do grupo:** "ter pelo menos uma simulação com aquela API gratuita (Floci), vista **dentro da plataforma**, com testes passando", simulando **todos os serviços da plataforma** migrando para a AWS.

**Onde:** menu **Migração AWS** (só administrador) — é um ambiente separado dentro do painel (`migration.py`, `cutover.py`). **Por decisão do grupo, a AWS fica só no ambiente simulado:** o cliente vê a migração inteira, do inventário à virada, sem conta e sem custo.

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
| Redis, cron jobs, rede/HTTPS, alarmes, CI/CD, restauração dos dumps | ElastiCache, EventBridge Scheduler, VPC/ALB/ACM, CloudWatch Alarms etc. | **passos manuais** descritos no plano (ficam marcados `manual`); a virada é **ensaiada** na tela (passo 7) |

### 11.2 Como o ambiente funciona
1. **Nada para instalar:** o destino padrão é o **simulador do próprio painel** (`simulated_aws.py`). Ele liga na primeira vez que alguém usa, só atende a própria máquina, usa uma chave sorteada e guarda os arquivos do S3 em `data/aws-sim`, apagada quando o painel reinicia (a migração volta para *planejado*). Quem preferir informa outro emulador local, como o **Floci** (`make aws-up`, porta 4566).
2. **Sondar** (*probe*): testa cada um dos 8 serviços e marca `ok`, `nao_suportado` ou `erro`. Se o emulador não implementa um serviço, isso aparece na tela — **não falha em silêncio**.
3. **Inventariar e planejar:** o painel lê o que existe na plataforma e monta um plano por área (logs, backups, segredos, config, imagens, bancos, computação, DNS) + passos manuais que não dá para automatizar.
4. **Ensaio** (*dry-run*): mostra o que seria feito, sem chamar a AWS.
5. **Executar:** roda em segundo plano, uma execução por vez. Cada passo termina em `ok`, `erro`, `nao_suportado`, `pulado` (ex.: backup grande demais), `manual` ou `pendente`. É **idempotente**: repetir depois de um erro refaz só o que falta, e uma segunda migração **adota** o que já existe (ex.: uma instância RDS) sem trocar a senha mestra nem incluí-la no rollback.
6. **Verificar:** confere de verdade o resultado (SHA-256 dos backups no S3, valores de segredos e parâmetros, ECR existe, RDS disponível e cifrado, ECS com as réplicas, registros do Route 53). Adulterar um objeto no emulador faz a verificação **falhar** (há teste para isso).
7. **Dia da virada (simulado):** congela as gravações, leva os dados, liga os serviços, troca o DNS, testa e libera, com o tempo estimado de cada passo. Confere no simulador se backups, bancos, serviços e registros existem mesmo; se faltar algo, para **antes** do DNS. O botão *Simular uma falha e a volta* treina o dia ruim. O tempo é estimativa (tamanho do backup e TTL do DNS), não medição.
8. **Relatório** em Markdown e **Reverter** (*rollback*): desfaz na ordem inversa usando o "como desfazer" guardado em cada passo.

### 11.3 Travas de segurança
- **Nunca fala com a AWS de verdade:** `check_endpoint` recusa `*.amazonaws.com` e qualquer host público; só aceita loopback e redes privadas. É uma simulação, e isso é imposto no código.
- Segredos **nunca** vão para o plano, o log nem o relatório (são lidos na hora e enviados só ao emulador).
- Credenciais do emulador são fictícias (`test`/`test`).

### 11.4 Como foi construído (para explicar)
- `aws.py`: **assinatura SigV4** escrita à mão (verificada contra o vetor de teste publicado na documentação da AWS) e chamadas JSON/Query/REST/XML para os 8 serviços.
- `simulated_aws.py`: um **simulador da AWS** que fala o protocolo e **verifica a assinatura**. É o destino padrão no painel, nos testes e no `make panel-demo`. Aceita injeção de falhas e de "serviço não suportado".
- `migration.py`: o plano, a execução em segundo plano, a verificação e o rollback.
- **Testes:** `tests/panel/test_migration.py` (25): vetor SigV4, bloqueio de endpoint real, credencial errada, validação de configurações, sonda, inventário e plano, execução completa + verificação + relatório, detecção de adulteração, serviço não suportado, falha e nova tentativa, rollback, ensaio, seleção de áreas, backup grande pulado, permissões, fluxo HTTP e a segunda execução adotando o RDS existente.

### 11.5 Validar com o Floci de verdade
```bash
make aws-up                      # sobe o Floci em 127.0.0.1:4566
# no painel: Migração AWS → Sondar serviços
```
Espere que **alguns serviços** apareçam como `nao_suportado` (emuladores gratuitos cobrem partes da AWS); isso é uma informação útil para o relatório, não um defeito. Se um serviço aparecer como `erro`, o texto do erro diz a chamada que falhou. **Não validado:** nunca rodamos o `aws.py` contra o Floci real. O protocolo foi implementado seguindo a documentação, então ajustes de detalhe (cabeçalhos, formato de resposta) podem ser necessários.

---

## 12. Kubernetes como destino de publicação

**Pergunta do grupo:** com o painel atual, dá para migrar para Kubernetes? **Resposta: sim, como um *segundo destino de publicação*, ao lado do Docker.** Uma aplicação escolhe onde roda; o pipeline (código, testes, build, segurança, candidato, smoke) é o **mesmo**; só os estágios de "subir" e "verificar" trocam de motor.

### 12.1 Conceitos de Kubernetes que a equipe precisa saber
| Termo | Em uma frase | Equivalente na plataforma |
|---|---|---|
| **Cluster** | O conjunto de máquinas gerenciado pelo Kubernetes | Um item em *Servidores* do tipo Kubernetes |
| **Namespace** | Uma "pasta" isolada dentro do cluster | `opsteira` (configurável) |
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
| **Deployment** `tb-loja` | 3 réplicas; `RollingUpdate` com `maxUnavailable: 0` e `maxSurge: 1` (nunca fica abaixo da capacidade); anotação `opsteira/env-hash` (quando uma variável muda, o hash muda e o Kubernetes **reinicia os pods**, porque Secret sozinho não reinicia nada); sondas de *readiness* e *liveness* no `health_path`. |
| **Endurecimento do container** | `allowPrivilegeEscalation: false`, `capabilities.drop: [ALL]` com apenas `NET_BIND_SERVICE` de volta (permite portas abaixo de 1024), `seccompProfile: RuntimeDefault`, `automountServiceAccountToken: false`, `requests` e `limits` de CPU e memória. |
| **Service** `tb-loja` | `ClusterIP` na porta do container. |
| **PersistentVolumeClaim** | Um por volume, `ReadWriteOnce`, 1Gi. |
| **PodDisruptionBudget** | Só se houver mais de 1 réplica. |
| **Ingress** `tb-loja` | Só se houver `domain` e classe de Ingress; com HTTPS quando há `ClusterIssuer` (anotação do **cert-manager**) — o certificado fica no Secret `tb-loja-tls`. |
| **Workers** | Mesmo Deployment, **sem** Service, Ingress nem sondas. |

**Como os manifestos são enviados:** um único JSON `List` pela **entrada padrão** do `kubectl apply -f -`. Segredos **nunca** vão para arquivo em disco nem para a linha de comando (um teste confere que o valor de uma variável secreta não aparece em nenhuma chamada do `kubectl`).

### 12.4 A publicação em cluster, estágio por estágio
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
| **Escala** | Muda `replicas` do Deployment (uma publicação do tipo "escala"). |
| **Variáveis** | Atualizam o Secret e o `env-hash` → reinício progressivo. |
| **Domínio / HTTPS** | Pelo **Ingress** (e cert-manager). Em cluster, a aplicação é **ignorada** no Caddy do painel. |
| **Estratégias** | Só `rolling`. `canary` e `bluegreen` são ignorados (o log avisa). |
| **Monitoramento** | Saúde pelo proxy do API server; CPU/memória por `kubectl top` (precisa do metrics-server no cluster). |
| **Logs** | `kubectl logs`. |
| **Terminal web** | `kubectl exec -it deployment/<nome>` (mesmas travas do cap. 9). |
| **Parar / retomar** | Escala para 0 e volta. |
| **Excluir a aplicação** | Remove tudo com o rótulo `opsteira.workload=<nome>` (Deployment, Service, Ingress, PDB, Secret). |
| **Mover entre Docker e cluster** | Ao trocar o destino, o painel **remove o workload antigo** (container local ou Deployment) na próxima publicação. |
| **Bancos vinculados** | São containers da máquina do painel; **não são alcançáveis de dentro do cluster**. O log da publicação avisa; o caminho recomendado é apontar para um banco acessível (ex.: RDS, ver cap. 11). |

### 12.6 Testes
`tests/panel/test_kubernetes.py` (13), com um `kubectl` simulado (`FakeKubectl`): validação do cadastro e permissões, cluster offline sem permissão, manifestos endurecidos e segredos fora do Deployment, workers, conversão de unidades, deploy completo com 3 réplicas + Ingress + PDB, variável nova muda o hash, escala, monitoramento, rollback, imagem quebrada barrada antes do cluster, rollout que falha mantendo a versão anterior, recusa de misturar cluster com servidores, mover entre Docker e cluster nos dois sentidos, exclusão, terminal e Job de release.

### 12.7 Laboratório real com `kind` (**ainda não executado**)
Pré-requisitos: Docker, [kind](https://kind.sigs.k8s.io/) e `kubectl`.
```bash
make k8s-lab-up        # cria o cluster "opsteira" (kind + Ingress NGINX)
```
No painel: **Servidores → Adicionar cluster Kubernetes**
- Nome `k8s-lab` · Contexto `kind-opsteira` · Namespace `opsteira`
- Como enviar a imagem: **kind load** · Classe do Ingress: `nginx`

Depois: **Nova aplicação** (por exemplo o template de um clique) → em *Servidores* marque **só** `k8s-lab` → *Publicar*. Conferir:
```bash
kubectl --context kind-opsteira -n opsteira get deploy,po,svc,ing
curl -H "Host: <seu-dominio>" http://127.0.0.1:8081/health
```
Ao final: `make k8s-lab-down`. O roteiro `scripts/k8s-lab.sh` baixa o manifesto do Ingress NGINX do site do kind; **confira a URL na versão que for usar**.

**Pontos que podem precisar de ajuste no primeiro teste real:** a forma exata de saída de `kubectl top`/`rollout status` entre versões do kubectl, o tempo de espera dos pods em máquinas lentas, e o `kind load` com imagens grandes.

---

## 13. Armazenamento e catálogo de aplicações

**O que é:** a equipe escolhe **em qual disco** os dados de um banco ou serviço ficam e instala aplicativos/bancos a partir de **lojas** no estilo CasaOS/ZimaOS e Portainer, sem escrever `docker run` à mão.

### 13.1 Locais de armazenamento (*Infraestrutura → Armazenamento*)
- Um **local** é uma pasta num disco do computador do painel (ex.: `/mnt/ssd1`). O administrador cadastra; o painel confere o sistema de arquivos, o espaço livre e se o disco é diferente do disco do sistema.
- **Pasta que não existe:** o painel cria. A tela diz antes o que vai acontecer com o caminho escrito.
- **Pasta que precisa de permissão** (ex.: `/srv/opsteira`): abre uma janela com o caminho, o disco e o pedido de autorização. O administrador confirma com a **senha da Opsteira**, e quem cria é o Docker, que já roda como root. O container usado enxerga só a pasta nova, sem rede, e a entrega ao usuário do painel. A senha do computador nunca é pedida nem guardada. Cinco senhas erradas travam por 10 minutos; criação e senha errada vão para a auditoria.
- Mesmo com autorização, nada é criado em pastas do sistema nem em `/var/lib`, `/var/log`, `/var/cache`, `/var/spool`, `/var/mail` e `/var/backups`. Atalhos (links) que levam a essas pastas também são recusados.
- Se a pasta de um local já cadastrado sumir, o menu da linha oferece *Criar a pasta*. Se o que sumiu foi o disco, o painel recusa e pede para montá-lo.
- Docker Desktop e Docker instalado por snap não enxergam todas as pastas do computador: nesse caso o painel avisa que a pasta não apareceu.
- Os dados ficam em `<local>/opsteira/db-<nome>/data` (bancos) e `<local>/opsteira/svc-<nome>/…` (serviços do catálogo). O painel só escreve dentro de `opsteira/`.
- **Travas:** caminho absoluto sem caracteres perigosos; nunca `/`, `/etc`, `/usr`, `/var/lib/docker`…; NTFS, exFAT, FAT e CIFS são **recusados** (não guardam permissões Linux); no disco do sistema só com confirmação; **se o disco for desmontado, a instalação é recusada** em vez de gravar em silêncio no disco errado; um local em uso não pode ser removido.
- Apenas discos **desta máquina**. Discos de outros servidores (NFS, SSH) ficam fora desta fase (NFS é aceito com aviso).
- A criação das pastas e a limpeza são feitas por um container descartável (`mkdir`/`rm -rf` só em `opsteira/<nome>`), sem o painel precisar ser root.

### 13.2 Bancos no disco escolhido
Em *Bancos de dados → Novo banco* há agora **“Onde guardar os dados”**. Sem escolher, continua o volume do Docker de antes. Ao recriar um container (reiniciar após sumir), o painel usa a **mesma imagem e a mesma pasta** gravadas. Remover um banco **preserva os dados**; apagar exige marcar “Apagar também os dados” (fica na auditoria).

### 13.3 Fontes do catálogo (aba *Fontes*)
| Fonte | Formato | Observação |
|---|---|---|
| Embutida | — | PostgreSQL, MySQL, MariaDB, MongoDB, Redis (integrados), Valkey, Memcached. Funciona **sem internet** |
| Portainer | JSON `templates` (v2/v3) | loja oficial e a da comunidade (Lissy93); containers e stacks |
| CasaOS / ZimaOS | zip com `Apps/<Nome>/docker-compose.yml` e `x-casaos` | lojas oficiais e quatro da comunidade; um ou vários serviços |

Contando a embutida, são oito fontes. Em 24/12/2026 elas somavam cerca de **1.200 aplicativos instaláveis** (antes eram 144). O número muda conforme as lojas mudam.
A lista de uma loja só é baixada quando o administrador clica em **Atualizar**. É possível cadastrar a sua própria loja (URL de um JSON ou zip).

**Logos e descrições** (`panel/catalogart.py`).
- O endereço do logo vem da loja, mas quem baixa é o **painel**, na primeira vez que o item aparece na tela. Ele guarda a cópia em `data/catalog-logos/` e a entrega ao navegador, que nunca fala com o site de terceiros. A pasta pode ser apagada: ela se refaz.
- Se a loja não tem logo ou o endereço não existe mais, o painel tenta o do mesmo aplicativo em outra loja e depois a coleção aberta [dashboard-icons](https://github.com/homarr-labs/dashboard-icons). Sem nenhum, fica a letra. Uma falha só é tentada de novo depois de 1 hora.
- Limites: 1 MB por logo, tipo conferido pelo conteúdo (PNG, JPEG, WebP, GIF, ICO e SVG), a mesma proteção contra SSRF das lojas e resposta que não executa nada se for aberta sozinha.
- `panel/catalog_pt.txt` traz cerca de 900 frases em português, uma por aplicativo, no formato `chave|texto`. Para corrigir ou acrescentar uma, edite o arquivo e reinicie o painel. O que não está lá aparece com o texto da loja. O texto original fica na janela de instalação, em *O que será instalado*.
- A busca ignora acentos e procura também no texto original da loja.

### 13.4 Como o painel trata conteúdo de terceiros
O arquivo de uma loja **nunca é executado**. O painel lê um subconjunto seguro (imagem, portas, variáveis, pastas de dados, comando) com um leitor de YAML próprio (`miniyaml.py`, só biblioteca padrão, conferido contra o PyYAML em 18 arquivos reais da loja do CasaOS) e **recusa**: `privileged`, `cap_add`, `devices`, `network_mode`/`pid`/`ipc` do host, `security_opt: unconfined`, GPU/runtime, `entrypoint` próprio, `build`, `docker.sock` e pastas do sistema. Âncoras e aliases são aceitos com limite de cópias; tags são recusadas. Cada item mostra o **motivo** do bloqueio. No catálogo real do CasaOS usado nos testes, 7 dos 18 apps foram bloqueados (Home Assistant, Pi-hole, Jellyfin, Plex, Portainer, Open WebUI e o stack Immich).
- Pastas do host viram pastas **dentro do disco escolhido** (ex.: `/DATA/AppData/x` → `<local>/opsteira/svc-x/1-data`); pastas “compartilhadas” da loja (ex.: `/DATA/Downloads`) também são criadas lá, com aviso.
- **Senhas:** variáveis com nome de senha/segredo/token e valor vazio ou fraco (`casaos`, `password`, `admin`…) são **substituídas por senhas aleatórias**; elas aparecem **uma vez** ao instalar e depois só um administrador as revela (auditado). As variáveis ficam **cifradas** no banco do painel.
- Redes: o serviço só abre portas em `127.0.0.1`; **“abrir para a rede”** é uma escolha explícita e fica na auditoria.
- Downloads: bloqueio de SSRF (endereços de metadados `169.254.x.x` nunca; rede interna só se o administrador ligar), https obrigatório fora da rede interna, redirecionamentos conferidos de novo, limites de tamanho (JSON 8 MB, zip 400 MB, compose 2 MB).
- Só **administradores** cadastram fontes, instalam, revelam variáveis e removem.

### 13.5 Instalando
*Catálogo → Instalar*: a janela pede só o que exige decisão (nome, onde guardar os dados, quem pode abrir e senhas; em branco, o painel cria). O resto já vem preenchido em **Avançado**.

**Andamento.** A instalação roda em segundo plano (`panel/cataloginstall.py`). A janela mostra as etapas, os MB baixados, a velocidade e o tempo que falta. Dá para sair da tela ou fechar o navegador: uma caixa no canto acompanha em qualquer página, e *Instalados* mostra o mesmo.
- O download pode ser cancelado. Depois que ele acaba, espere terminar e remova o serviço.
- *Tentar de novo* aproveita o que já foi baixado e mantém as senhas de um serviço que chegou a ser criado.
- O painel só diz "instalado" depois de ver o container ligado por alguns segundos; se ele cair, a janela mostra as últimas linhas do registro.
- Se o painel reiniciar no meio, a instalação aparece como interrompida, com *Tentar de novo*.
- O limite do download é de silêncio (10 minutos sem andar), não de tempo total: internet lenta não derruba a instalação.

**Abrir a página.** Em *Instalados*, o botão **Abrir** leva à tela do serviço: o painel descobre qual das portas responde como página. Se só o servidor tem acesso e você está em outro computador, o botão explica os dois caminhos (liberar para a rede ou usar um túnel SSH). *Liberar para a rede* e *Fechar acesso* recriam o container com os mesmos dados.

**O que aparece em Instalados.** Tudo o que veio do Catálogo: serviços, aplicativos com vários serviços (botão *Ver a aplicação*) e bancos integrados (*Ver o banco*). No Catálogo, um item já instalado mostra **Ver** no lugar de *Instalar* e o nome de cada instalação; *Instalar outra cópia* cria mais uma, com outro nome. A marca vale para o item daquela loja: o mesmo aplicativo em outra loja continua com *Instalar*.

**Dados em pasta temporária.** `/var/tmp` não é mais aceito como local novo, porque o sistema pode apagar arquivos antigos dali. Quem já instalou lá vê um aviso com *Mudar os dados de local*: o serviço para, os dados são copiados, ele volta no local novo e a **cópia antiga não é apagada**.

| API (administrador) | O que faz |
|---|---|
| `POST /api/catalog/installs` com `{"item_id", "name", "storage_id", "env", "expose"}` | começa em segundo plano e devolve o `id` |
| `GET /api/catalog/installs` e `/{id}` | andamento; com o `id`, também registro e resultado |
| `POST /api/catalog/installs/{id}/cancel` ou `/retry`; `DELETE /{id}` | cancela, repete, descarta o aviso |
| `POST /api/services/{id}/expose` com `{"on": true}`; `/move` com `{"storage_id"}` | acesso pela rede; mudança de local |
| `POST /api/catalog/items/{id}/install` | o de antes: responde só no fim (para scripts) |

PostgreSQL/MySQL/MariaDB/MongoDB/Redis **oficiais** entram pelo caminho integrado (backup agendado, URL de conexão, vínculo com aplicações, página *Bancos de dados*). Os demais bancos (MariaDB, MongoDB, Valkey…) instalam como **serviço genérico**: rodam e guardam no disco escolhido, mas **sem backup automático nem injeção de URL** do painel (a conexão é manual). Em *Instalados*: iniciar, parar, reiniciar, logs, variáveis e remover (dados preservados, a menos que marcado).

**Aplicativos com vários serviços** (ex.: WordPress com banco): o painel converte o compose da loja em um compose seguro e cria uma **aplicação** de verdade, com publicação, logs, backup dos volumes e rollback. Na conversão, pastas do host viram volumes, portas ficam só em `127.0.0.1`, permissões extras saem e senhas fracas são trocadas por senhas fortes. O que não pode ser convertido com segurança aparece bloqueado, com o motivo. Se sobraram dados de uma instalação anterior com o mesmo nome, o painel pergunta antes de apagar.

### 13.6 Como testar de verdade (checklist)
1. Cadastre `/srv/opsteira` sem criar a pasta antes: deve pedir a sua senha da Opsteira e criar. Cadastre também um disco real (`/mnt/…`) e confira o espaço e o sistema de arquivos na tela.
2. Instale PostgreSQL nele e verifique `ls <local>/opsteira/db-<nome>/data` e `docker inspect` (mount do tipo bind).
3. Desmonte o disco e tente instalar: deve recusar. Monte de novo.
4. Atualize a fonte Portainer e a CasaOS (precisa de internet) e confira as contagens; instale um app simples (ex.: Vaultwarden) e acesse por túnel SSH em `127.0.0.1:<porta>`.
5. Tente instalar Home Assistant (privilegiado): deve mostrar o motivo do bloqueio.
6. Remova com e sem “apagar dados” e confira o disco.

**Limites:** oito aplicativos de vários serviços foram instalados de verdade (cap. 16.1); os outros foram convertidos e conferidos, mas não executados um a um.

---

### 13.7 Atualizar um aplicativo do Catálogo

Em *Catálogo → Instalados*, o menu de cada aplicativo tem **Atualizar**. O selo **versão nova** aparece quando a loja passou a indicar um número maior da mesma imagem, ou quando a versão instalada (`latest`, `15`) ganhou outro conteúdo no registry. O painel pergunta uma vez por dia, sem baixar nada, e **Procurar atualizações** pergunta na hora.

A ordem é sempre esta: baixar a versão nova com a atual no ar, copiar os dados, trocar o container e conferir se ele continua ligado. Se havia uma página respondendo antes, ela precisa responder de novo em até 3 minutos. Se algo falhar, a versão anterior e os dados de antes voltam sozinhos, e o aviso diz o motivo. A cópia fica em *Backups* como "Antes de atualizar". Pastas que você tirou do backup do aplicativo também ficam fora desta cópia.

Aplicativos com vários containers são aplicações, e bancos têm a própria página: os dois se atualizam por lá. O cofre hospedado pelo painel não entra nesta atualização.

### 13.8 Abrir os arquivos de uma pasta guardada

Só para administradores. Na aplicação, em *Configurar → Geral → Volumes → Ver os arquivos*; no Catálogo, em *Instalados*, menu do aplicativo, *Arquivos*. Dá para andar pelas pastas, ver textos de até 256 KB, baixar um arquivo ou a pasta inteira (`.tar.gz`) e enviar um arquivo de até 10 GB, se houver espaço no servidor do painel. Um arquivo com o mesmo nome só é trocado depois de uma pergunta. O enviado fica com o dono da pasta, ou com o dono e a permissão do que substituiu. Abrir, ver, baixar e enviar ficam na Auditoria, com o caminho.

Cada operação roda em um container descartável e sem rede, que só enxerga aquela pasta. Um atalho para fora dela não alcança o servidor. Apagar pela tela não existe de propósito: para isso, use o Terminal da aplicação.

## 14. DevSecOps: segurança antes do build (shift-left)

**Ideia central:** antes desta versão, a segurança só olhava a imagem **já construída** (shift-right). Agora o pipeline falha cedo: dois estágios novos rodam logo depois do código e **antes** de qualquer build, e o que foi construído é **atestado e conferido** até a publicação.

```
Código → Pré-verificação → Análise do código → Testes → Build → Segurança → … → Candidato → Deploy → Smoke
           (falhar cedo)       (shift-left)               (atesta)               (confere a integridade)
```

Arquivos: `devsecops/` (scanners, política e SBOM — funções puras, um assunto por arquivo), `secops.py` (política e exceções), `imagetrust.py` (registries e atestados), `runtimesec.py` (seccomp, runtime e host), `ui/src/views/devsecops/` (tela **DevSecOps**), testes em `tests/panel/test_devsecops.py` e `test_supplychain.py`.

### 14.1 Pré-verificação (estágio `preflight`)
Descobre antes do build o que antes só aparecia no meio do pipeline:
- o Docker/cluster de **cada servidor de destino** responde;
- o `Dockerfile` existe e está dentro do repositório; se faltar (com o nome padrão), o painel reconhece a tecnologia e gera um só para aquele build, mostrando o conteúdo no log;
- **cada imagem do `FROM`** está disponível (e as credenciais do registry servem): `docker manifest inspect` com login isolado — erro típico de GHCR privado aparece aqui, não no build;
- (opcional) assinatura `cosign` das imagens base, com a chave pública em `data/cosign.pub` (cap. 14.10);
- variáveis do `.env.example` sem valor no painel (aviso); porta do app × `EXPOSE`; **sintaxe do comando de release** e padrões perigosos (`rm -rf /`, `curl | sh`); espaço em disco.

### 14.2 Análise do código (estágio `scan`)
| Verificação | O que faz | Observação honesta |
|---|---|---|
| **Segredos no código** | Chaves AWS/Google/Stripe/GitHub/Slack, chave privada, URL de banco com senha, `password = "…"`. Ignora `.env.example`, `.md` e valores de exemplo. | Sempre bloqueia (todos os presets). |
| **Segredos no histórico do Git** | `git log --all -p`: acha segredo que foi **apagado depois**. Mostra tipo, arquivo e commit — **nunca o valor**. | Se o clone for raso, só vê o que foi baixado (o log avisa). |
| **SAST** | ~30 regras por padrão (Python, JS/TS, Java, PHP, Go, Ruby, shell): `eval`, `shell=True`, SQL montado com texto, `verify=False`, `yaml.load`, `innerHTML`… Ignora pastas de teste e dependências. | **É regex, não análise de fluxo de dados.** Pega o óbvio; não substitui Semgrep/CodeQL. Se `semgrep`/`gitleaks`/`trivy` estiverem instalados, o painel os usa **além** da análise embutida (cap. 14.10). |
| **SCA** | Lê lockfiles (npm, yarn, pnpm, pip/requirements, poetry, uv, Pipfile, Go, Cargo, Bundler, Composer), consulta a base **OSV** (`api.osv.dev`) e mostra a versão corrigida. Higiene: sem lockfile, dependência por URL/Git, sem versão fixa. Dependência de desenvolvimento só avisa. | **Precisa de internet.** Sem rede, só a higiene roda e o log avisa. Maven/Gradle não são lidos (use o Trivy). |
| **Imagens base** | Tag mutável (`latest`, `main`, sem tag), sem digest, registry fora da lista permitida; `curl \| sh`, `ADD` de URL, segredo em `ENV`, `EXPOSE 22`. | A lista de registries permitidos **sempre bloqueia** quando preenchida. |

Cada achado tem uma **impressão digital** `categoria:regra:alvo` (ex.: `sca:CVE-2021-23337:lodash@4.17.20`), mostrada no log — é ela que a exceção referencia.

### 14.3 Política: presets, por aplicação e no repositório
| | Básico | **Padrão** | Estrito |
|---|---|---|---|
| Segredos no código | bloqueia | bloqueia | bloqueia |
| Segredos no histórico | — | avisa | **bloqueia** |
| SAST | — | avisa | **bloqueia** (alta+) |
| SCA | — | **bloqueia crítica** | bloqueia alta+ |
| Tags mutáveis | — | avisa | **bloqueia** |
| SBOM + atestado | não | sim (bloqueia se violado) | sim |
| Comentário `# nosec` | aceita | aceita | **recusa** |
| Resposta em runtime | alerta | alerta | **quarentena** |
| Exceção: validade máxima | 90 d | 90 d | **30 d** |

- **Global** (tela *Regras de segurança → Política*) e **por aplicação** (aba *Aplicações*; “herdar” é o padrão). Só administrador altera; **afrouxar o preset global exige motivo** e fica na auditoria.
- **No repositório**, `opsteira.toml` pode pedir `[security] policy = "strict"` e endurecer o container com `[runtime]` (`read_only`, `tmpfs`, `user`, `network_isolation`, `pids_limit`). **Só endurece**: pedir um preset mais frouxo é ignorado (o log diz) — um colaborador não consegue desligar a segurança pelo código.
- Cada verificação pode ser ajustada individualmente (desligado / avisa / bloqueia) por cima do preset.

### 14.4 Exceções formais (waivers)
Para o risco **aceito**: administrador, **motivo (mín. 10 caracteres)**, **validade obrigatória** (limitada pela política), escopo (uma aplicação ou todas) e auditoria. O log do pipeline mostra o que foi isento, por quem e até quando. **Expirou ou foi revogada → o bloqueio volta no próximo pipeline** e aparece uma verificação “exceção expirou”. Vencimento em até 7 dias gera aviso. O alvo genérico (`*`) global é recusado.

### 14.5 Cadeia de suprimentos
- **Registries privados** (*Integrações, Docker Hub e registries*): senha cifrada no cofre; no pipeline o painel cria uma pasta `DOCKER_CONFIG` **temporária (0700)**, faz o login com a senha pela **entrada padrão** (nunca na linha de comando, nunca no `docker login` global) e apaga a pasta ao terminar. O botão *Testar* valida o login.
- **SBOM CycloneDX 1.5** a cada build (componentes dos lockfiles; sem lockfile, os da própria imagem, lidos pelo Trivy). Download na tela e em `GET /api/deployments/{id}/sbom`.
- **Atestado e integridade build → deploy:** no build o painel registra o **ID real da imagem**, o commit e o hash do SBOM e **assina** (HMAC derivado da chave mestra). Antes do release, do candidato, da publicação (e **de novo no servidor remoto**, depois do envio), do reinício e do rollback ele confere assinatura, campos, SBOM e o ID da imagem no motor. Imagem trocada no servidor ou registro adulterado → **bloqueia** (modo padrão). Rollback automático e manual para uma imagem adulterada também são barrados.
  - ⚠ **Limite:** é uma assinatura **interna** (prova que *este painel* produziu o artefato). **Não é Sigstore/cosign** e terceiros não conseguem verificá-la. Deploys feitos antes deste recurso aparecem como “sem atestado” (só avisa).
- **Verificação de assinatura das imagens base** com `cosign` (chave pública): opcional, modos aviso/bloqueio (cap. 14.10).

### 14.6 Runtime, rede e host
- **Todo caminho que sobe container** (pipeline, candidato, reinício, restauração após falha) aplica a política de runtime: `--read-only` + `tmpfs` (`/tmp` sempre incluso), **perfil seccomp** cadastrado (JSON do Docker; perfil “libera tudo” é recusado), **AppArmor** (o perfil já precisa estar carregado no host), `--user` não-root, `--pids-limit`. Além do que já existia: `no-new-privileges`, `cap-drop ALL`, limites de memória/CPU.
- **Rede por aplicação** (`network_isolation`): rede `tb-app-<app>` só com os bancos vinculados àquela aplicação — um app não enxerga o banco de outro. Em servidores remotos o perfil seccomp e a rede própria não se aplicam (o log avisa); no Kubernetes valem os mecanismos nativos.
- **Auditoria de runtime** (a cada verificação): compara o container em execução com o implantado — `privileged`, capacidades extras, `docker.sock`, rede/PID do host, dispositivos, **imagem diferente da atestada**, OOM, reinícios em laço. Vira achado crítico/alto (alerta). Com `runtime_response = quarantine` o painel **para o container** e notifica.
- **Postura do host (CIS-lite):** seccomp ativo, rootless/userns, `live-restore`, permissão do `docker.sock` e do `daemon.json`, SSH (root/senha), firewall `ufw`, atualizações automáticas, permissões da pasta de dados e do `master.key`, espaço em disco. Só leitura; nada é alterado.
- **Segredos:** idade das variáveis secretas (aviso quando passa do limite da política — a contagem começa quando o recurso é ligado); **rotação da chave mestra** na tela (*Política*) ou pela API: gera chave nova, recifra tudo **numa transação** (tudo ou nada), grava a nova com 0600 e guarda a antiga em `master.key.<data>.bak` (guarde fora do servidor e apague depois). Com `PANEL_MASTER_KEY` na variável de ambiente a rotação automática é recusada (o painel não consegue trocar a variável por você).

### 14.7 Como usar (roteiro de 10 minutos)
1. *Regras de segurança → Política*: deixe **Padrão** (ou **Estrito** nos projetos críticos).
2. Rode um deploy: o log de **Análise do código** lista cada achado com arquivo, linha, como corrigir e o `id`.
3. Corrigiu? Publique de novo. Risco aceito? *Exceções → Nova exceção* com prazo e motivo.
4. Imagens privadas: *Integrações, Docker Hub e registries → Novo registry → Testar*.
5. Endurecer o container: *Aplicações → Política* (rootfs somente leitura, rede própria, seccomp) ou `[runtime]` no `opsteira.toml`.
6. *Postura e runtime*: confira o host e os desvios.

### 14.8 O que **não** está nesta versão (honestidade)
- Os testes automáticos usam o motor simulado, repositórios sintéticos e um cliente OSV de mentira (`tests/panel/test_devsecops.py`, `test_supplychain.py`). O que já rodou com os programas de verdade está na tabela do cap. 16.1; **GHCR, AppArmor e perfis seccomp próprios ainda não**.
- SAST por regex tem falsos positivos e falsos negativos; SCA depende da base OSV e do lockfile estar correto; análise de imagem continua sendo o Trivy.
- Sem Sigstore/transparency log, sem política OPA/Kyverno no Kubernetes, sem DAST, sem varredura de IaC (Terraform/Ansible) e sem rotação automática das senhas dos bancos (a recomendação é trocar a senha e reiniciar os apps vinculados).
- A “resposta automatizada” é limitada a: rollback automático em falha, bloqueio por integridade e quarentena de container com desvio crítico.

**Testes que cobrem:** `test_devsecops.py` (scanners, política, avaliação, exceções), `test_supplychain.py` (pipeline ponta a ponta, registries, atestado, runtime, host, rotação da chave, rotas HTTP).

### 14.9 Trivy ligado por padrão
- Toda imagem passa pelo Trivy, que roda em um container (`aquasec/trivy`, versão fixa). Não é preciso instalar nada no servidor.
- **Aviso ou bloqueio:** por padrão, uma vulnerabilidade CRITICAL com correção disponível gera **aviso** e a publicação segue. Para barrar, marque *Bloquear* na configuração da aplicação ou use `trivy_block = true` em `[security]` no `opsteira.toml`. Aplicações que já usavam o Trivy continuam bloqueando.
- A base de vulnerabilidades fica em um volume. A primeira análise baixa a base; as seguintes levam menos de um segundo. Sem internet, usa a base guardada.

### 14.10 Gitleaks, Semgrep e assinatura de imagens
São programas opcionais, instalados na máquina do painel. *Diagnóstico* mostra quais faltam e instala com um botão. O log de **Análise do código** diz o resultado de cada um:
- `Gitleaks: ok, 2 achado(s)`: terminou e disse o que encontrou.
- `⚠ Semgrep NÃO verificou o código: …`: está instalado, mas falhou. O estágio fica amarelo. Uma varredura que falhou nunca aparece como "ok".
- `trivy não instalado`: a análise embutida continua valendo.

**Gitleaks** olha os arquivos de agora (bloqueia) e o histórico do Git (segue a política). Se duas ferramentas apontam o mesmo segredo no mesmo lugar, ele aparece uma vez só.

**Semgrep** baixa as regras `p/default` de semgrep.dev a cada varredura, então precisa de internet. Sem internet, ou para usar as regras da sua equipe, aponte `PANEL_SEMGREP_CONFIG` para um arquivo ou pasta de regras.

**Assinatura das imagens base (cosign).** Serve para só aceitar imagens que a sua equipe aprovou:
1. Crie as chaves: `cosign generate-key-pair`. Guarde a `cosign.key` fora do servidor.
2. Assine a imagem já enviada ao registry: `cosign sign --key cosign.key registry.exemplo.com/base@sha256:…`.
3. Copie a `cosign.pub` para a pasta de dados do painel (`data/cosign.pub`).
4. Em *Regras de segurança → Política*, mude **Assinatura das imagens base** para *avisa* ou *bloqueia*.

- Em *bloqueia*, só passa a imagem conferida. Imagem sem assinatura, assinada com outra chave, falta da `cosign.pub` ou do programa `cosign`: tudo isso para a publicação antes do build, e a versão no ar não muda.
- Todas as imagens do `FROM` precisam da assinatura, inclusive as oficiais. O caminho comum é ter cópias assinadas no seu registry.
- O painel confere o conteúdo que vai ser usado (`@sha256`), não só o nome da imagem, e usa o login cadastrado em *Integrações, Docker Hub e registries*.
- Assinaturas feitas com `--tlog-upload=false`, sem o registro público Rekor, são aceitas; o log informa qual foi o caso.
- Testado com Gitleaks 8.30.1, Semgrep 1.190.0, Trivy 0.77.0 e cosign 2.4.1.

---

## 15. Como explicar para outras pessoas

### 13.1 Roteiro de 5 minutos
1. **Problema (30 s):** "Publicar uma aplicação à mão é lento e arriscado. O cliente quer algo como Render/Vercel, mas aberto e barato."
2. **Solução (30 s):** "Construímos a Opsteira: aponta o repositório e ela publica sozinha, com testes, segurança e rollback."
3. **Demonstração (2 min):** `make panel-demo` → mostrar *Aplicações* → uma publicação com os estágios → *Versões e rollback* → *Monitoramento*.
4. **Diferenciais (1 min):** segurança (cofre, 2FA), terminal web com auditoria, migração para a AWS simulada, Kubernetes como destino.
5. **Honestidade (1 min):** "Publicar, copiar e restaurar são testados com Docker de verdade a cada mudança. Ainda faltam um domínio público com HTTPS e uma revisão de segurança independente."

### 13.2 Perguntas que costumam aparecer
| Pergunta | Resposta curta |
|---|---|
| Por que não usar o Coolify? | Queríamos dominar e demonstrar a engenharia; o Coolify seria a alternativa de produção rápida. |
| Por que Python puro? | Zero dependências: instalar é copiar a pasta. |
| É seguro? | Cofre AES-256-GCM, 2FA, sessões, auditoria, painel só em localhost + túnel SSH; **falta revisão externa de segurança** (cap. 16). |
| E se o painel cair? | As aplicações continuam; o painel é um ponto único de falha (SQLite). |
| Funciona com Kubernetes? | Sim, como destino alternativo (cap. 12), conferido num cluster K3s de uma máquina. |
| E a AWS? | Há um ambiente de migração que simula 8 serviços contra um emulador e **recusa falar com a AWS real** (cap. 11). |
| Foi testado de verdade? | Sim, em parte: a tabela do cap. 16.1 diz o que já rodou com os programas reais e o que ainda não. |

---

## 16. Limites, riscos e o que falta

### 16.1 O que foi e o que **não** foi validado em ambiente real
"Real" quer dizer: o programa de verdade rodando numa máquina Ubuntu (24 a 26/12/2026), não o motor simulado dos testes. As linhas com **a cada envio** são conferidas pelo GitHub em toda mudança (47.13).

| Item | Situação |
|---|---|
| Docker: build, versões, health check, versão quebrada, rollback, volumes, limites, tarefa agendada e Compose | **Real, a cada envio** |
| Backup, ensaio e restauração de PostgreSQL, MySQL, MariaDB, MongoDB e Redis, e das pastas de um serviço do Catálogo | **Real, a cada envio** |
| Voltar o PostgreSQL a um minuto exato | **Real, a cada envio**, na versão 16; na 17, conferido uma vez |
| Rede separada por organização e teste que não enxerga a aplicação | **Real, a cada envio** |
| Cópia fora do servidor | **Real** com um servidor compatível com S3 no mesmo computador; nas nuvens (AWS, R2, B2) e num segundo servidor ainda não |
| Aviso externo quando o painel cai | **Real** com um Healthchecks próprio; no Healthchecks.io e no Uptime Kuma ainda não |
| Telegram | Só simulado: falta o token de um bot |
| Rollback depois de uma migração do banco (PostgreSQL 16) | **Real**: ver a tabela do cap. 6.1 |
| MariaDB 11 e MongoDB 7: backup agendado, restauração, máquina nova e os instalados por uma versão antiga do painel | **Real** (cap. 6.2) |
| Docker Compose (site + banco + migração) | **Real** (cap. 27) |
| Registry privado com login: enviar, apagar a imagem daqui e voltar a versão baixando de lá | **Real** com o Docker Distribution; no **GHCR** ainda não |
| Next.js e NestJS: projetos criados com os geradores oficiais, sem Dockerfile, com nova versão e rollback | **Real** |
| Segundo servidor por SSH | **Real**, com um segundo Docker e com um servidor montado pelo Ansible (container Ubuntu com systemd); em nuvem ainda não |
| Kubernetes (K3s 1.31): 2 réplicas, nova versão, rollback, Secret, imagem de registry privado | **Real**, num cluster de uma máquina; Ingress e cert-manager ainda não |
| Prometheus, Grafana e Alertmanager lendo o painel, e o alerta voltando para o painel | **Real**, inclusive atualizar de uma versão anterior e as falhas de token, container parado e aplicação fora do ar |
| OpenTofu pelo painel (init, validate, plan, apply) | **Real**, contra o emulador Floci; nenhuma conta AWS foi usada |
| Migração para a AWS | Simulador do painel e emulador Floci; nenhuma conta AWS foi usada |
| Cofres Vaultwarden e OpenBao | **Real** (cap. 28); conta na nuvem do Bitwarden e Secrets Manager ainda não |
| Domínio com HTTPS pelo Caddy | **Real, a cada envio**, com certificado local e troca de versão com gente acessando; domínio público com Let's Encrypt ainda não |
| GitHub (webhook, status, Actions) com token de verdade, login Google, SMTP | Só simulado |
| Ansible: `site.yml` do zero em dois servidores Ubuntu 24.04, segunda execução e `update.yml` | **Real**, em containers com systemd e SSH; numa VM de nuvem ainda não. Ficaram de fora `caddy`, `k3s`, `auditd` e o `sysctl` |
| Restauração de backup numa máquina limpa | **Real** (cap. 30): 3 bancos, cofre e 2 aplicações com dados voltaram em 1 min 24 s |
| Trivy dentro da pipeline | **Real** (cap. 14.9) |
| Catálogo: aplicativos de vários serviços das lojas | **Real** para WordPress, Docmost, Etherpad, DocuSeal, Directus, Snipe-IT, Miniflux e Chatwoot; os outros foram só convertidos |
| Gitleaks e Trivy (código) dentro da pipeline | **Real** (cap. 14.10) |
| Semgrep dentro da pipeline | **Real** (cap. 14.10): regras locais na pipeline, e as regras prontas de semgrep.dev pelo mesmo código da análise |
| Assinatura das imagens base com cosign | **Real** (cap. 14.10), com chave própria e registry privado com senha; o registro público (Rekor) ainda não |

### 16.2 Pendências conhecidas
1. **Validação real** do que ainda falta na tabela acima, começando por domínio com HTTPS e GitHub.
2. **Revisão de segurança independente** antes de expor à internet.
3. SSO e subequipes dentro de uma organização (organizações com papéis já existem: cap. 31).
4. Alta disponibilidade do painel (1 processo, 1 SQLite).
5. Kubernetes: bancos dentro do cluster, canário/blue-green nativos (Argo Rollouts), HPA e métricas avançadas.
6. WebAuthn/chaves de segurança no 2FA.
7. Catálogo: discos em outros servidores.

### 16.3 Riscos (para a apresentação)
- **Terminal web = execução de comandos.** Mitigado por 7 travas, mas é a funcionalidade a revisar primeiro em um teste de invasão.
- **O painel controla o Docker da máquina** (acesso equivalente a root). Por isso: `127.0.0.1`, 2FA, túnel SSH e perfis.
- **Perder a chave mestra = perder os segredos cifrados.** Guardar cópia fora do servidor.

---

## 17. Glossário e perguntas frequentes

- **Deploy:** publicar uma versão. **Rollback:** voltar para uma versão anterior.
- **Pipeline:** sequência de estágios de verificação e publicação.
- **Imagem / container:** pacote imutável da aplicação / sua execução.
- **Réplica:** cópia da aplicação rodando em paralelo. **Health check:** URL que responde "estou bem".
- **Smoke test:** verificação rápida após a publicação. **Candidato:** versão nova rodando à parte antes da troca.
- **Canário / blue-green:** estratégias graduais ou com versão de reserva.
- **Motor:** a camada que executa containers (Docker, Kubernetes ou simulado).
- **SigV4:** assinatura de requisições da AWS. **Floci:** emulador gratuito da AWS (porta 4566).
- **TOTP / 2FA:** código de 6 dígitos que muda a cada 30 s. **Ticket:** senha de uso único e curta duração.
- **Idempotente:** repetir a operação não causa efeito duplicado.

**Perguntas frequentes**
- *Esqueci a senha do admin:* outro administrador redefine em Usuários. Se for o único, rode no servidor `python -m panel reset-password USUARIO`, que mostra uma senha provisória.
- *O terminal não abre:* política desligada, terminal desligado na aplicação, sem 2FA ativo, container parado ou painel atrás de um proxy que não repassa WebSocket.
- *Aplicação não sobe no cluster:* `kubectl -n opsteira describe pod ...` (ImagePullBackOff = imagem inacessível; veja `kube_load_mode`).
- *A migração AWS mostra `nao_suportado`:* o emulador não implementa aquele serviço; registre no relatório.

---

## 18. Comandos de bolso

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

**Onde ler mais:** [guia rápido](GUIA-RAPIDO.md), [instalação](INSTALACAO.md) e [API](API.md). Os textos de cada fase do projeto ficaram em [historico](historico/).

---

## 19. Acesso e login: captcha, entrada com Google e recuperação de senha

**Onde fica.** Tudo em *Pessoas e acesso, Acesso e login*, em blocos que mostram no título se estão ativos: política de senhas, duas etapas e sessões, Google, convites, código por e-mail, captcha e recuperação de senha. Os endereços antigos em Configurações e Integrações levam para lá.

**O que é.** Quatro recursos na porta de entrada do painel, todos configuráveis em **Acesso e login** (menu, só administradores): captcha, entrar com o Google, "esqueci minha senha" por e-mail e e-mail verificado por usuário. Arquivos: `authx.py` (captcha, sessão e configuração), `googlelogin.py`, `recovery.py`, `captcha.py` (imagem do captcha embutido), `ui/src/views/login.ts` e `access.ts` (tela de login e página de administração), `tests/panel/test_authx.py` (46 testes).

### 19.1 Captcha
| Modo | Quando aparece |
|---|---|
| Desligado | nunca |
| **Adaptativo** (padrão) | depois de 3 falhas (configurável de 1 a 4) vindas do mesmo IP **ou** contra o mesmo usuário (ataque vindo de vários IPs) |
| Sempre | em todo login |

- O captcha é conferido **antes** da senha: robô sem captcha não testa senhas. Uma tentativa sem captcha ou com captcha errado conta para o bloqueio (5 falhas → 15 minutos).
- **Embutido:** imagem SVG gerada no servidor (letras desenhadas como polígonos, sem `<text>`), resposta de **uso único** (errar também gasta o desafio), validade de 3 minutos, funciona offline e sem conta em terceiros.
- **Externo:** Cloudflare Turnstile, hCaptcha ou Google reCAPTCHA v2. A chave secreta fica cifrada no cofre e o token é conferido **no servidor**. A política de conteúdo (CSP) só libera o domínio do provedor enquanto ele está ativo.
- O captcha também protege o formulário "esqueci minha senha" (evita bombardear a caixa de e-mail de alguém).
- **Saída de emergência:** se o provedor externo sair do ar o login fica bloqueado (falha fechada). Inicie o painel com `PANEL_CAPTCHA=off` para desligar o captcha até resolver.
- Se a pessoa tem 2FA, a senha e o captcha valem uma vez só: o painel devolve um ticket de 5 minutos e a segunda etapa envia **apenas o código**.

### 19.2 Entrar com o Google (OpenID Connect)
1. No Google Cloud Console: *APIs e serviços → Credenciais → ID do cliente OAuth → Aplicativo da Web*. Em "URIs de redirecionamento" cole a URI mostrada na página *Acesso e login* (`<URL pública>/api/auth/google/callback`). O Google exige **HTTPS** (ou `localhost`).
2. Cole o ID e o segredo do cliente na página, defina os domínios permitidos (opcional) e ative.

Como funciona: fluxo de **código com PKCE**, `state` de uso único e `nonce`. O painel troca o código no servidor, confere emissor, destinatário (`aud`), validade, `nonce` e `email_verified`. A assinatura do `id_token` não é verificada de propósito: ele vem direto do endpoint do Google por TLS, o que a especificação aceita (OIDC Core §3.1.3.7). A sessão **não** vai na URL: o retorno entrega um código de troca de 2 minutos, de uso único, e a página só o aceita se o `state` for o mesmo guardado no navegador que iniciou o login (impede "login CSRF").

Quem entra:
- **Usuário já existente** cujo e-mail esteja **confirmado**: o primeiro login vincula a conta Google ao usuário (a partir daí vale pelo identificador `sub`, mesmo que o e-mail mude).
- **Conta nova**, só se o administrador ligar "criar contas automaticamente" **e** o e-mail for de um domínio permitido. Em domínio próprio exige conta Google **Workspace** daquele domínio (claim `hd`), para ninguém usar um e-mail "emprestado". O perfil criado é `viewer` ou `dev`; **nunca administrador**.
- Qualquer outra conta Google é recusada. Usuário desativado também.
- Quem tem 2FA no painel continua informando o código depois do Google.

### 19.3 Esqueci minha senha
- Na tela de login: usuário **ou e-mail** + captcha. A resposta é **sempre a mesma**, exista ou não a conta (não revela quem tem acesso).
- Só recebe o link quem tem **e-mail confirmado**, está ativo e há SMTP + URL pública configurados. Máximo de 3 pedidos por hora por conta e 5 por 15 minutos por IP.
- O link usa **sempre a URL pública configurada** (nunca o cabeçalho `Host`, que um atacante poderia forjar). Vale 30 minutos, uso único, guardado só como hash.
- Quem tem 2FA precisa também do código: recuperar a senha **não contorna** o 2FA.
- Ao trocar: todas as sessões e tokens da pessoa são encerrados e ela recebe um aviso por e-mail.
- **Sem e-mail configurado?** Em *Usuários*, o botão **link de senha** gera um link de uso único para o administrador entregar pessoalmente. Sem acesso ao painel: no servidor, `python -m panel reset-password USUARIO` define uma senha provisória.

### 19.4 E-mail por usuário
- O administrador pode cadastrar o e-mail de qualquer usuário (já vale como confirmado) e criar usuário **sem senha** informando o e-mail: a pessoa define a senha pelo link ou entra pelo Google.
- Cada pessoa pode trocar o próprio e-mail em *Configurações → E-mail e login com Google* (pede a senha); o novo endereço só vale depois de clicar no link de confirmação. E-mail não confirmado nunca é usado para recuperar senha nem para vincular o Google.
- No campo de login dá para digitar o e-mail confirmado no lugar do usuário.

### 19.5 Limites honestos
- O captcha embutido barra robôs simples; um robô com reconhecimento de imagem pode resolvê-lo. Contra isso use Turnstile/hCaptcha/reCAPTCHA (precisam de internet).
- Nada disso foi testado contra o **Google, o Turnstile, o hCaptcha, o reCAPTCHA nem um servidor SMTP reais**: os testes usam um Google e provedores de captcha de mentira (transporte injetado) e capturam os e-mails. Faça o roteiro abaixo uma vez no seu ambiente.
- Não há opção de desligar o login por senha (de propósito, para ninguém se trancar para fora). Não há login por link mágico nem passkeys.
- Os contadores do captcha adaptativo e os desafios ficam em memória: reiniciar o painel os zera.

### 19.6 Roteiro de validação no ambiente real
1. Em *Integrações, Canais de aviso* defina o e-mail (SMTP) e, em *Rede, Domínios*, o **endereço do painel** (https). Em *Usuários* cadastre seu e-mail.
2. Tela de login → "Esqueci minha senha" → confira o e-mail e redefina; veja a auditoria (`senha.recuperacao_solicitada`, `senha.redefinida`).
3. Em *Acesso e login* ative o captcha **Sempre**; confirme que o login pede a imagem.
4. Crie as credenciais no Google, ative, saia e entre com o Google; confira `google.vinculado` na auditoria.
5. (Opcional) troque para Turnstile e teste; se travar, `PANEL_CAPTCHA=off`.

---

### 19.7 Código por e-mail (6 dígitos) e convites

**Código por e-mail.** Em *Acesso e login → Código por e-mail*, escolha *Só em quem entra com o Google* ou *Em todo login*. Depois da senha (ou do Google) a pessoa recebe um código de 6 dígitos no e-mail **confirmado** e só então a sessão é aberta.
- Vale **5 minutos**, serve **uma vez**, aceita **5 tentativas** (e há limite por IP); reenvio só depois de 45 s e no máximo 3 vezes. O código fica no banco **apenas como hash com sal** e nunca aparece em log ou auditoria.
- **Falha fechada:** se o e-mail não puder ser enviado, o login é negado (não existe "pular o código"). Por isso, ao salvar, o painel exige SMTP configurado e manda um e-mail de teste para você; o modo *todo login* exige que o **seu** e-mail esteja confirmado, para você não se trancar fora.
- Quem tem autenticador (TOTP) **não** recebe o código por e-mail — o autenticador já é o segundo fator. Contas sem e-mail confirmado também ficam de fora.
- Saída de emergência (SMTP fora do ar): `python -m panel email-otp off`.

**Convites.** Lista de e-mails que podem entrar com o Google mesmo sem usuário no painel (*Acesso e login → Convites*). O primeiro login com um e-mail convidado cria a conta com o perfil escolhido (**viewer** ou **dev**, nunca administrador) e marca o convite como usado. O e-mail precisa estar **verificado pelo Google**; quem não está na lista nem em um domínio permitido é recusado. Dá para enviar um e-mail de convite (só traz o endereço do painel, nunca senha ou código). Auditoria: `convite.criado`, `convite.removido`, `google.conta_criada`, `login.otp_*`.

**Sessão em cookie HttpOnly (atualizado no cap. 26.6).** O navegador do painel agora guarda a sessão num cookie `HttpOnly` + `SameSite=Strict` (e `Secure` quando o acesso é por HTTPS), com token anti-CSRF; a API e a CLI continuam usando `Authorization: Bearer`.

## 20. GitHub e GitLab, e o histórico de commits de cada publicação

### 20.1 Dois provedores, o mesmo comportamento
Uma aplicação pode vir do **GitHub** ou do **GitLab** (gitlab.com ou um GitLab próprio). O painel reconhece o provedor pelo endereço do repositório (`https://…`, `git@…`, subgrupos como `grupo/sub/projeto`) e usa a mesma lógica para os dois:

| Recurso | GitHub | GitLab |
|---|---|---|
| Status do commit (`opsteira/deploy`) | Commit status | `POST /projects/:id/statuses/:sha` |
| Porta de qualidade "exigir CI" | check-runs + statuses | statuses do commit (jobs com `allow_failure` não reprovam; o status do próprio painel é ignorado) |
| Métricas de CI | workflow runs | pipelines (os do tipo `external`, criados pelo próprio painel, são ignorados) |
| Previews por PR | Pull requests | **Merge requests** (MR de fork é pulado, como no GitHub) |
| Webhook | `/api/webhooks/github/{id}` · assinatura HMAC (`X-Hub-Signature-256`) | `/api/webhooks/gitlab/{id}` · token (`X-Gitlab-Token`) comparado em tempo constante |
| Eventos | push, pull_request, workflow_run | Push Hook, Merge Request Hook, Pipeline Hook |
| Criar repositório a partir de um modelo | sim | sim (projeto privado e um único commit com todos os arquivos) |

**Configurar:** *Integrações, GitHub e GitLab* → cole o token de cada provedor (guardado cifrado, nunca volta para a tela). Para GitLab self-managed, liste o domínio em "hosts de GitLab". Token do GitLab: pessoal ou de projeto com escopo `api`; o painel aceita o formato antigo (`glpat-…`) e o novo, mais longo e com dois pontos no fim.

**Regra de segurança do token:** o token **global** do GitLab só é enviado para `gitlab.com` e para os hosts cadastrados pelo administrador. Um repositório apontando para outro host só recebe o token **da própria aplicação** (assim ninguém captura o token global cadastrando um repositório num servidor qualquer).

**Webhook do GitLab:** *Settings → Webhooks* do projeto → URL `https://SEU-PAINEL/api/webhooks/gitlab/ID`, *Secret token* = o segredo mostrado em *Configuração da aplicação*, eventos Push, Merge request e Pipeline. Se faltar, o painel continua consultando o repositório a cada minuto.

### 20.2 Histórico de commits (quem fez o quê)
A cada publicação, logo depois de clonar o repositório, o painel registra os commits **novos desde a publicação anterior** (na primeira vez, até 1000 commits da branch): autor, e-mail, data, mensagem completa, arquivos alterados e linhas adicionadas/removidas. Cada deploy fica ligado aos seus commits. Isso nunca derruba uma publicação (se der erro, o log do estágio "source" avisa).

Onde ver:
- **Aplicação → Versões → Commits**: linha do tempo por dia, filtro por texto (mensagem, arquivo, autor ou SHA), por autor e por publicação, quadro "Quem contribuiu" (clique para filtrar) e números de linhas. Clicar num commit abre o **detalhe**: mensagem, autor/committer, pais, arquivos (A/M/D com +/−), em quais deploys foi parar, link para o commit no GitHub/GitLab e o **diff** completo sob demanda.
- **Publicações**: cada uma mostra "N commits" e, dentro dele, os commits e autores que entraram.
- **Atualizar histórico** (papel dev): busca o remoto e importa commits sem publicar; os que ainda não foram implantados aparecem como "sem publicar".

Quem pode o quê: *viewer* vê o histórico com e-mails **mascarados**; o **diff completo** exige *dev* ou *admin*. Trechos que parecem segredo (tokens, senhas, chaves) são trocados por `[REMOVIDO]`/`[TOKEN-…]` em mensagens e diffs. Se o histórico for reescrito (force-push), o painel reimporta a branch.

API: `GET /api/apps/{id}/history` (`q`, `author`, `deployment`, `limit`, `offset`), `GET /api/apps/{id}/history/{sha}` (`?diff=1`), `POST /api/apps/{id}/history-sync`, `GET /api/deployments/{id}/history`.

### 20.3 Limites honestos
- **Nada foi testado contra um GitLab real**: os testes usam um servidor de mentira que imita a API v4 (formatos, estados e erros). Antes de confiar, rode o roteiro abaixo.
- Clonar repositório **privado** exige o token Git da própria aplicação (o do GitLab global serve para a API, não para o `git clone`). Use token de acesso pessoal/de projeto, não *deploy token*.
- O diff vem do clone local do painel; se o clone foi apagado, o detalhe mostra os arquivos mas avisa que o diff não está disponível.
- Commits anteriores à primeira publicação além do limite de 1000 não são importados (use *Atualizar histórico*).

### 20.4 Roteiro de validação no GitLab real
1. *Integrações, GitHub e GitLab* → token do GitLab → **Testar GitLab** (deve mostrar seu usuário).
2. Crie a aplicação com o endereço do projeto (e o token Git da aplicação se for privado) e publique; confira o status `opsteira/deploy` no commit, no GitLab.
3. Ligue "Exigir CI", quebre um job de propósito e veja o estágio `ci` reprovar sem tocar a produção.
4. Cadastre o webhook e dê um `git push`: a publicação deve começar na hora (`created_by = gitlab`).
5. Abra um merge request com previews ligados; confira o ambiente e o comentário no MR.
6. Versões, Commits: confira autores, arquivos e o diff do último commit.

---

### 20.5 CI da própria aplicação dentro do painel (GitHub Actions / GitLab CI)

Na aba **Publicações** de cada aplicação, a faixa **CI do repositório** lista as últimas execuções do CI do repositório (workflow, commit, evento, duração, status). Clique numa execução para ver os **jobs e passos**; o job que falhou abre sozinho, com um resumo ("Falhou no job «test», passo «Run npm test»"), uma dica pelo tipo de falha e o link para o log completo no provedor. Dentro de cada publicação, o CI daquele commit aparece desenhado por inteiro (seção 26.10).
- **Somente leitura**: usa o token já cadastrado (GitHub: permissão de leitura de *Actions* e *Contents*; GitLab: `read_api`). O painel nunca roda nem altera workflows; a publicação continua sendo da pipeline da Opsteira.
- Para ver o CI e as etapas da Opsteira juntos no mesmo commit, veja a seção 26.10. Atualiza sozinho enquanto algo está rodando; as consultas ficam em cache por 12 s para respeitar o limite de requisições do provedor.
- **Quando o quadro não abre,** ele diz o motivo e onde resolver: conta não cadastrada, token recusado (401), token sem permissão (403), repositório não encontrado (404), limite de consultas, site fora do ar ou servidor sem internet. Um GitLab próprio precisa estar no campo *GitLab próprio*, em Integrações, GitHub e GitLab. O quadro da Opsteira continua funcionando em todos os casos.
- **Tempo da execução:** soma só os períodos com job rodando. A espera por um job manual fica de fora.
- **Aviso:** quando o CI da aplicação falha, vai um item para *Notificações* (uma vez por execução; ao ligar o recurso, falhas antigas não geram aviso).
- Segurança: o id da execução só aceita dígitos e a consulta é sempre dentro do repositório da aplicação; textos passam pelo removedor de segredos e são exibidos como texto; links só aparecem se forem https do próprio provedor.
- Limite: a dica vem do nome do job/passo (regras simples), não de análise do log. Validado só com respostas simuladas das APIs (`tests/panel/test_ciview.py`), não com um GitHub/GitLab real.

## 21. Opsteira: identidade visual, interface, economia de recursos e `.gitignore`

### 21.1 Marca
O painel agora se chama **Opsteira** e usa a logo da nuvem com o laço infinito (arquivos em `panel/static/img/`, versões de 320, 96 e 64 px para pesar pouco). A logo é o centro da tela de entrada (grande, com brilho) e o ícone do menu e da aba do navegador. Continua possível trocar **nome, logo, cores e textos** em *Configurações → Marca* (ou voltar ao padrão): a logo enviada por você substitui a padrão, e "restaurar" volta à Opsteira.

### 21.2 Interface
- **Menu lateral em grupos recolhíveis** (Início, Projetos, Acompanhamento, Segurança, Infraestrutura, Administração), cada um numa moldura e com a explicação de cada item na dica. Telas parecidas dividem um item e viram abas no alto da página: *Variáveis e segredos* (Variáveis comuns e Cofres), *Proteção* (Situação, Verificações automáticas e Regras de segurança), *Automação* (Ansible, Infraestrutura como código e Migração AWS), *Pessoas e acesso* (Usuários, Organizações e Acesso e login) e *Configurações* (com o Diagnóstico), que fica embaixo, sempre à vista. Os endereços de cada tela não mudaram. O menu tem **busca** (tecla `/`; Enter abre o primeiro resultado), o grupo da página atual sempre aberto e o estado lembrado no navegador. No celular há uma barra fixa embaixo com Início, Aplicações, Containers, Alertas e Menu; o Menu abre a tela cheia com busca, recentes e as mesmas seções.
- **Desfoque (blur)** só onde faz sentido: menu lateral, cabeçalho fixo de cada página, modais, avisos, folha do celular e cartão de login, sobre um fundo com brilho estático (sem animação). Os cartões comuns ficam sem desfoque de propósito (muitos desfoques ao mesmo tempo pesam na placa de vídeo).
- **Modo leve** (*Configurações → Aparência*): tira desfoque e brilho. Também é aplicado sozinho quando o sistema pede "reduzir transparência"/"reduzir movimento".
- Tema escuro em azul-marinho combinando com a logo; tema claro e automático continuam.

### 21.3 Economia de recursos (o que mudou de verdade)
| Onde | Antes | Agora |
|---|---|---|
| Coleta de métricas | cada réplica era sondada **2 vezes** por ciclo (HTTP e Docker) | **1 vez** (metade das chamadas) |
| Painel sem uso | tudo rodava na velocidade máxima o tempo todo | **modo econômico**: com ninguém usando há 5 min e sem alerta crítico aberto, coleta, GitHub/GitLab, verificações e previews rodam **3× mais espaçados** (`PANEL_ECO_IDLE_FACTOR=1` desliga; backups e agendamentos cron não são afetados) |
| Telas que se atualizam sozinhas | a Visão geral consultava tudo a cada 2,5 s, mesmo com a aba escondida | 3 s só com pipeline rodando, **20 s** parada; **pausa com a aba escondida** ou modal aberto e atualiza na hora ao voltar |
| Arquivos da interface | sem compressão nem cache | **gzip** (≈ 70% menor), `ETag` e resposta `304` (não reenvia o que não mudou); JSON grande também vai comprimido |
| Banco SQLite | `fsync` a cada gravação | `synchronous=NORMAL` com WAL (seguro, bem menos escrita em disco), cache de 8 MB e tabelas temporárias em memória |
| Desfoque visual | desfoque em todo cartão (versão antiga do tema) | só em 5–6 superfícies; some no Modo leve |

O que continua igual de propósito: a coleta de métricas a cada 15 s enquanto alguém usa o painel ou há incidente, a retenção curta das amostras (24 h; 7 dias para as da máquina) e os limites de memória/CPU dos containers das aplicações (512 MB / 1 CPU por padrão, ajustáveis).

### 21.4 O que nunca vai para o Git (`.gitignore`)
Estado e planos do OpenTofu/Terraform (`*.tfstate*`, `*.tfplan`, `.terraform/`), **variáveis** (`*.tfvars`, `*.auto.tfvars`, `*.tfvars.json` — só ficam os `*.tfvars.example` e `floci.tfvars`, que não tem segredo), saídas com IPs (`outputs.json`), **inventários do Ansible** com IPs (`ansible/inventory/*`, menos o script e o exemplo), senhas do vault, `.env*` (menos `.env.example`), **chaves** (`*.pem`, `*.key`, `id_rsa*`, `id_ed25519*`, `*.token`, `master.key`, kubeconfig), `lab/.ssh/`, banco e backups do painel (`panel/data/`, `*.db`, `*.sqlite*`, `*.dump`). O arquivo `.terraform.lock.hcl` **deve** ir para o Git (trava as versões dos provedores). Há testes (`tests/panel/test_repo_hygiene.py`) garantindo que os segredos ficam ignorados e os exemplos continuam versionados.

> **Se algo já foi commitado**, ignorar não basta: `git rm --cached caminho/do/arquivo`, commit, e **troque a credencial** (ela continua no histórico). Para varrer o histórico use `gitleaks detect` antes de publicar.


### 21.5 Fluidez e consumo (dezembro/2026)
| O que mudou | Antes | Depois |
|---|---|---|
| Processador gasto por consulta da tela Monitoramento (40 aplicações) | 313 ms | 13 ms |
| Processador gasto por ciclo de coleta (a cada 15 s) | 35 ms | 3,3 ms |
| Voltar ao painel com rede lenta (80 ms de atraso) | 0,92 s | 0,32 s |
| Pedidos da Visão geral parada, em 6 s | 14 | 4 |

Como: `assets.py` serve a interface com endereço versionado, que o navegador guarda; a conexão é reaproveitada; o SQLite resume as medidas antes de mandar; a coleta usa uma leitura do Docker por ciclo. Medido com o motor simulado, numa máquina de 4 núcleos: em outra os números mudam.

**Segunda rodada (26/12/2026).** Medida com 60 aplicações, 2 dias de amostras e 40 publicações em cada uma; as duas primeiras linhas, com Docker de verdade:

| O que mudou | Antes | Depois |
|---|---|---|
| Publicar uma versão pequena (Python, com teste e Trivy) | 6,8 s | 5,2 s |
| Ler o consumo dos containers | 2,0 s | 0,03 s |
| Responder a Visão geral | 40 ms, 790 consultas ao banco | 16 ms, 21 consultas |
| Responder a lista de aplicações | 19 ms, 663 consultas | 8 ms, 13 consultas |
| Responder o Diagrama | 48 ms | 9 ms |
| Tamanho das métricas de 24 h de uma aplicação | 699 KB | 25 KB |
| Tamanho do Monitoramento | 468 KB | 105 KB |

Como: a espera pela saúde pergunta a cada 0,2 s nos primeiros 5 s, em vez de uma vez por segundo; `dockersock.py` lê o consumo pelo socket do Docker e compara com a leitura anterior (servidor remoto, outro contexto ou Docker anterior ao 20.10 continuam pelo `docker stats`); `appfacts.py` busca de uma vez o que a lista mostra de cada aplicação; os gráficos chegam resumidos, e na aba *Métricas* cada ponto guarda o pico do intervalo.

**Terceira rodada (28/12/2026).** Publicações seguidas, com commit novo em cada uma, em Docker de verdade e na mesma máquina de 4 núcleos:

| O que mudou | Antes | Depois |
|---|---|---|
| Publicar uma página em Python que não trata o pedido para encerrar | 24,5 s | 4,3 s |
| Publicar um projeto Node com 480 pacotes, teste e build, sem Dockerfile | 37,7 s | 27,3 s |
| Etapa Build desse projeto Node | 21,7 s | 13,7 s |

Como: os containers das aplicações sobem com um processo inicial (`--init`) que repassa o pedido para encerrar; sem ele, o Docker esperava 10 s até cortar, na candidata e em cada réplica. Imagem que já traz o próprio (s6, tini, systemd) fica como estava. A primeira publicação depois de atualizar ainda espera uma vez, porque a versão que está no ar foi criada do jeito antigo. O Dockerfile gerado copia primeiro os arquivos de dependências quando isso é seguro, e `pkgcache.py` guarda os downloads por aplicação: no build, em cache do BuildKit; nos testes, em um volume refeito a cada mês. As telas já respondiam em menos de 0,3 s e não mudaram.

**Quarta rodada (29/12/2026).** Todas as telas do menu abertas em um navegador, com 100 aplicações cadastradas e as oito ferramentas opcionais instaladas, na mesma máquina de 4 núcleos:

| O que mudou | Antes | Depois |
|---|---|---|
| Abrir o Diagnóstico | 2,3 a 2,8 s | 0,07 s |
| Abrir Backups | 2,7 s | 0,13 s |
| Versões de uma aplicação com 20 publicações | 0,73 s | 0,06 s |
| Rodada das verificações automáticas | 3,4 s | 0,2 s |

Como: o Diagnóstico guarda a versão que cada ferramenta respondeu, com a marca do arquivo dela (caminho, data e tamanho), e só pergunta de novo quando o arquivo muda; a rotina das ferramentas deixa isso pronto na partida. `inspect_runtimes`, `statuses` e `images_present`, em `engine.py`, fazem um pedido ao Docker para todos os containers ou imagens, em vez de um para cada. As outras telas abrem em até 0,4 s; a mais lenta é *Configurações, Sobre*, que consulta o git.

## 22. Ansible: papéis reforçados e configuração gráfica na Opsteira

> **O que rodou de verdade (24/12/2026):** `site.yml` completo em dois servidores Ubuntu 24.04 (containers com systemd e SSH): do zero em cerca de 2 minutos, com painel, monitoramento, registry, backup `restic` e um servidor de aplicação já cadastrado e recebendo deploy. Também rodaram a segunda execução, o `update.yml` e a restauração em máquina nova (cap. 30). **Não rodaram:** `caddy`, `k3s`, `auditd`, o endurecimento de `sysctl` e uma VM de nuvem.

### 22.1 O que o Ansible faz agora (pasta `ansible/`)
| Papel | O que configura |
|---|---|
| `common` | fuso, `sysctl` de endurecimento, `auditd`, `chrony`, `fail2ban`, SSH (`MaxAuthTries`, sessão ociosa, `AllowUsers` com trava contra se bloquear fora), atualizações automáticas e UFW. **Recusa rodar sem `admin_cidr`** (ou sem `allow_open_ssh` explícito). |
| `docker` | repositório apt oficial (`deb822`), versão opcional fixada, `daemon.json` com rotação de logs, `live-restore`, espelhos de registry. Só *recarrega* o Docker (reiniciar exige `docker_restart_on_change`). |
| `panel` | instala/atualiza a Opsteira na versão indicada (padrão `develop`; em produção use uma tag ou commit), serviço systemd, fator de economia. Repositório **privado**: preencha o segredo `panel_repo_token`; ele só existe na memória durante o download. |
| `caddy` | HTTPS automático com domínio (Caddyfile validado antes de recarregar). |
| `monitoring` | Prometheus/Grafana/Alertmanager, retenção configurável. (Os workers **não** recebem node-exporter: o painel já coleta as métricas deles por SSH.) |
| `backup` | `restic` cifrado com *timer* diário, verificação e **teste mensal de restauração** do banco do painel; instala também o `opsteira-restore` (cap. 30). |
| `k3s` | Kubernetes leve; portas liberadas só entre os nós. |

Playbooks: `site.yml` (tudo; workers **um de cada vez** por padrão — `workers_serial` — parando se algo falhar) e `update.yml` (atualiza a Opsteira com backup do SQLite antes, *health check* e **rollback automático** do código; o banco só é restaurado com `restore_db`). Há inventário dinâmico a partir do OpenTofu (`inventory/tofu_inventory.py`), `requirements.yml`, `.ansible-lint`, `.yamllint`, cenário Molecule e CI (GitHub Actions e GitLab CI).

Segredos (`vault_*`): `ansible/playbooks/group_vars/all/vault.yml.example` mostra os nomes; o `vault.yml` real é ignorado pelo Git. Todos os segredos usam `no_log`.

### 22.2 Configurar sem editar arquivo: *Ansible* no menu
A página tem quatro abas. Endereços antigos (`#/ansible/servidores`, `segredos`, `versoes`, `modelos`) continuam abrindo no ponto certo.
1. **Situação:** as pendências, cada uma com o botão **Resolver**, que abre o campo, o segredo ou a lista de servidores que falta preencher; mais as execuções, o desvio e os servidores sem Ansible. É o único lugar que lista pendências.
2. **Executar:** *Só validar sintaxe*, *Testar conexão*, *Simular (`--check`)* e *Aplicar*. Dá para limitar por partes (tags) e por servidor, escolher `site.yml` ou `update.yml` (versão, restaurar banco), ver o **log ao vivo**, cancelar e consultar o histórico. *Aplicar* exige administrador e uma caixa de confirmação. Os **modelos** salvos (22.4) ficam aqui.
3. **Playbooks:** os seus, escritos aqui ou vindos do Git (22.4).
4. **Configuração:** blocos que abrem e fecham, e o título de cada um mostra quantas pendências há dentro.
   - *Servidores:* o inventário (nome, endereço, função, usuário SSH, porta), importação da tela *Servidores* e teste de conexão. Exige exatamente 1 servidor de *controle*.
   - *Segredos:* escrita “somente ida”. O valor não volta para a tela, salvo *Mostrar o valor* (administrador, com registro na Auditoria, some em 30 s) ou *Gerar valor forte* (mostra uma vez).
   - *Opções:* formulários gerados do catálogo (`ansiblecfg.SECTIONS`), com ajuda, marca **alterado** ou **personalizado** e “voltar ao padrão”. Enquanto há mudança não salva, o painel mostra no alto o que ela causaria, por exemplo um `AllowUsers` que trancaria você para fora. Há **perfis** prontos que só preenchem o formulário; nada é gravado até **Salvar**.
   - *Versões e arquivos gerados:* cada vez que alguém salva vira uma versão com o antes e o depois, e o botão **Restaurar**; abaixo, os arquivos **sem segredos** (comando, inventário, variáveis) para rodar à mão.

O painel gera `inventory.yml`, `vars.json` e `secrets.json` numa pasta temporária (`0700`/`0600`) a cada execução, chama `ansible-playbook` e **apaga os arquivos ao terminar**. A verificação automática de desvio (`drift_every_days`) roda `--check` sozinha e alerta se algo saiu do estado desejado. A Opsteira precisa do `ansible-playbook` instalado na máquina dela (`sudo apt install -y ansible`); sem ele a tela avisa.

### 22.3 Segurança desta parte
- Segredos cifrados no cofre do painel; **nunca** em linha de comando, variável de ambiente, log ou histórico de versões. O log é varrido e os valores, mascarados.
- Entradas validadas por tipo e por lista de caracteres permitidos (sem `{{ }}`, aspas, `$`, crase, barra invertida ou quebra de linha), e os valores vão ao YAML sempre entre aspas.
- Só administrador edita/aplica; desenvolvedor pode validar, testar e simular; uma execução por vez.
- O painel guarda só o **caminho** da chave SSH, nunca a chave. Ao cadastrar um servidor de aplicação, o painel guarda a identidade dele no primeiro contato e registra a impressão digital na auditoria; se ela mudar depois, a conexão é recusada. Primeira conexão a um servidor novo aceita a chave (`accept-new`) por padrão; use `yes` se o `known_hosts` já estiver preenchido.
- Há um teste que compara o catálogo com as variáveis reais dos papéis (impede a tela e o Ansible de divergirem).

### 22.4 Seus playbooks, modelos, agenda e sequências
> **O que rodou de verdade (25/12/2026):** dois servidores Ubuntu 24.04 (containers com SSH), um repositório Git local com dois playbooks, um modelo com variável secreta, uma sequência de dois modelos e a agenda disparando sozinha. **Não rodaram:** repositório privado no GitHub com token, `ansible-galaxy` baixando coleções da internet e arquivos do `ansible-vault` reais.

**Playbooks.** A aba junta os que você escreve no próprio painel (capítulo 42) e os que vêm de um repositório. Para trazer um repositório, cadastre um endereço Git (com token, se for privado) e o painel lista os playbooks que encontrar. Ele roda sempre o commit que um administrador trouxe: *Ver novidades* mostra os commits novos e só *Usar este código* passa a usá-los. Se houver `requirements.yml`, os papéis e coleções são instalados numa pasta só daquele repositório. Quando o playbook pede um grupo que a Opsteira não tem (`hosts: web`), a tela pergunta quais servidores fazem esse papel.

**Modelos.** Uma execução pronta: playbook, modo (validar, simular ou aplicar), servidores, tags e variáveis. *Rodar* usa um clique; se algum passo aplica mudanças, pede confirmação. Em *Executar*, *Salvar como modelo* aproveita o que está preenchido.

**Agenda.** Todo dia, toda semana, todo mês ou uma expressão cron, no fuso horário do painel. Se o Ansible estiver ocupado, a tarefa espera a vez (até 6 horas), mesmo que o painel reinicie. Horários que passam com o painel desligado não são recuperados. Falha de tarefa agendada gera notificação.

**Sequência.** *Quando terminar bem, rodar* liga um modelo a outro. Simulação que encontra mudanças conta como terminar bem; falha, cancelamento, tempo esgotado ou nenhum servidor atingido param a sequência.

**Segurança**
- Um playbook é código e pode rodar comandos na máquina do painel, com o usuário da Opsteira. Use só repositórios em que você confia. A tela avisa quando encontra tarefas locais no código, mas essa busca é por texto e pode deixar passar algo.
- Só administrador cadastra repositórios, cria modelos, define agenda e aplica. Desenvolvedor roda modelos que não aplicam nada em nenhum passo da sequência.
- Os segredos da Opsteira nunca vão para playbooks de fora: eles recebem os servidores (endereço, usuário e caminho da chave) e as variáveis do modelo. As secretas ficam cifradas, não voltam para a tela e são mascaradas no log.
- O token do Git não fica na cópia local do repositório.

Quem já usa o Semaphore pode instalá-lo pelo Catálogo (busque *Semaphore UI*). Ele tem usuários e segredos próprios, separados da Opsteira.

## 23. Erros de pipeline: diagnóstico, repetição automática, log e central de notificações

### 23.1 O que acontece quando um pipeline falha
1. **Falha passageira de rede** (DNS, tempo esgotado, conexão reiniciada, erro 5xx) ao baixar o código: a Opsteira **tenta de novo sozinha, até 3 vezes**, e o log registra “falha passageira de rede… tentando de novo (2/3)”. Erros de verdade (senha errada, branch inexistente, teste que falha) **não** são repetidos.
2. Se continuar falhando, o cartão **Causa provável** mostra: um **resumo em uma frase** (“Código falhou: …”), a **categoria** (rede, repositório, build, testes, segurança, configuração…), a **primeira linha de erro** em destaque, a causa, **passos para corrigir** e os trechos do log que levaram à conclusão. O cartão vem no alto da página, logo depois do aviso de falha, com o botão para corrigir ou para ver o log da etapa. Se uma publicação mais nova já deu certo, a página diz que a falha é antiga e leva até ela. Se não houver regra para o erro, o resumo aponta a linha que parece ser a causa.
3. O **log completo** da etapa continua abaixo, com **Copiar**, **Baixar .txt**, **Baixar tudo** (todas as etapas) e **Só linhas de erro**. Segredos já vêm mascarados.
4. Para erros de rede aparece **Testar conexão do repositório**: resolve o DNS do host do repositório, tenta conectar, testa a internet por IP e lista os **proxies** configurados (variáveis de ambiente e `git config`, com a senha oculta), dizendo se o nome do proxy resolve. É o caso típico de `Could not resolve host: Rede10`: o nome *Rede10* não é o GitHub, e sim um **proxy** configurado na máquina; o teste aponta isso e o diagnóstico traz os comandos (`git config --global --unset http.proxy`, revisar `HTTP(S)_PROXY`, `NO_PROXY`, `systemctl edit`).
5. Regras novas: DNS/proxy, certificado/TLS, tempo esgotado/rede, branch inexistente, limite de requisições, Docker parado e Dockerfile não encontrado — além das que já existiam.

### 23.2 Notificações (menu *Início → Notificações*)
Toda notificação do sistema é gravada numa **caixa de entrada** do painel (mesmo sem Slack/e-mail configurados): publicação que **passou**, que **falhou** (e em qual etapa), que **passou com avisos** (etapa com `allow_failure` que falhou: “precisa de atenção”), aprovação pendente, alertas disparados/resolvidos, backup, infraestrutura, execuções do Ansible e desvios.
- O número no menu conta só o que **pede atenção** e ainda não foi lido: falha, alerta e aprovação (vermelho se houver falha). O que deu certo fica na lista, sem somar no número. Ele é atualizado a cada 45 s, **pausado com a aba escondida**.
- Abas **Todas / Pedem atenção / Não lidas / Falhas / Avisos / Sucessos / Informações**. O número do menu é o de *Pedem atenção*: falhas e avisos que você ainda não leu e que não foram resolvidos. Há também, busca, agrupamento por dia, “Carregar mais”.
- Cada item tem botão **Abrir** (leva ao pipeline, alerta ou tela certa) e **Marcar como lida/não lida**; “Marcar todas como lidas”. A leitura é **por usuário**. Repetições iguais em 10 minutos viram “N×” e voltam a não lidas.
- **Um aviso por problema:** a publicação que passou com avisos gera uma linha para cada problema, e o mesmo problema em outra aplicação entra na mesma linha. Publicar de novo com o mesmo problema não volta a contar para quem já leu. Quando a etapa repete só avisos que a versão anterior já tinha, a publicação sai como sucesso e diz que os avisos são os mesmos; a linha do problema continua na lista até ele acabar. Vulnerabilidade, segredo encontrado e varredura que não rodou avisam sempre. Quando a publicação nova não tem mais o problema, a linha fica "resolvido". Publicações sem ressalva do mesmo dia também ficam juntas. Quem é de uma organização vê só as próprias aplicações na lista.
- **Atualizar imagem base:** as falhas que vêm do sistema da imagem base (e não dos pacotes do projeto) têm aviso próprio. O botão baixa a imagem mais nova e publica de novo as aplicações da lista. Se o Dockerfile pede uma versão fixa e antiga, é preciso trocar a versão nele.
- Webhooks, e-mail, WhatsApp e Telegram ficam em *Integrações, Canais de aviso*, e a escolha do que avisar em *Configurações, Avisos* (cap. 32.2); a caixa de entrada é independente deles.

### 23.3 Segurança
- Todo texto passa pelo mesmo removedor de segredos do diagnóstico (tokens, senhas, chaves) **antes de gravar**; o título e o corpo têm tamanho máximo.
- Links só no formato `#/…` (letras, números, `/ . _ -`, sem `..`); qualquer outro vira “sem link”. A tela mostra tudo como **texto**, nunca como HTML.
- **Abrir uma notificação nunca executa nada.** Aprovar/rollback continuam exigindo confirmação na tela do pipeline.
- Itens sensíveis (infraestrutura, Ansible, backup) só aparecem para quem tem papel `dev` ou superior; *Limpar tudo* é só de administrador; marcar como lido só vale para o que o usuário pode ver.
- O teste de conexão é só para **desenvolvedor+**, testa **apenas o host do repositório da aplicação** (não aceita IP local, loopback ou nome malformado, evitando usar o painel para varrer a rede interna), tem tempo limite e fica na Auditoria; credenciais de proxy são mascaradas.
- Gravar uma notificação **nunca derruba** um deploy: falhas na caixa de entrada são engolidas.

### 23.4 Limites
O diagnóstico por regras reconhece os casos comuns; o resto recebe só o resumo da linha de erro (e a análise por IA, se configurada, com segredos removidos antes do envio). A repetição automática só cobre o clone/atualização do código, não os testes nem o build. O teste de conexão roda **na máquina do painel**: se o worker Docker estiver em outra rede, teste lá também.

## 24. Hospedagem gratuita ou barata: Oracle Cloud (ARM), AWS e máquinas de 1 GB

**Como usar.** Em *Ansible → Configuração → Hospedagem e memória* (ou o preset **VM de 1 GB**), escolha onde o servidor está e o swap. Tudo vira variáveis do papel `common`: `cloud_provider`, `common_swap_mb`, `common_swappiness`.

### 24.1 O que cada nuvem oferece (conferido em fontes oficiais em 16/12/2026)
| Opção | Situação | Para a Opsteira |
|---|---|---|
| **Oracle Cloud – Always Free (ARM Ampere A1)** | Até **4 OCPU e 24 GB** de RAM no total, em 1 a 4 VMs (3.000 OCPU-h e 18.000 GB-h/mês), **200 GB** de disco; boot mínimo de **47 GB**; não expira. Passou de 4 OCPU/24 GB: as VMs A1 são desligadas e apagadas após 30 dias. As 2 VMs AMD *E2.1.Micro* (1 GB) também são gratuitas. | **A melhor opção**: dá para rodar painel, builds e apps com folga. Exige cartão de crédito no cadastro. |
| **AWS** | Contas criadas **depois de 15/07/2025** não têm mais "12 meses de t2/t3.micro grátis": recebem **US$ 100 de crédito (+ até US$ 100)** e o plano gratuito acaba em **6 meses** ou quando o crédito termina. Contas antigas seguem no modelo antigo. | Serve para testes e migração (cap. 11). Uma t3.micro/t4g.micro tem **1 GB**: use swap. |
| Google Cloud e2-micro / Azure B1s | 1 GB de RAM (ou menos) e regras próprias. | Pequenas demais para build; só para um worker leve. |

> Valores de nuvem mudam com frequência: confirme na página oficial antes de decidir (Oracle: *Always Free Resources*; AWS: *Free Tier FAQs*).

### 24.2 Oracle Cloud: pontos que costumam travar
1. **"Out of host capacity"** ao criar a VM A1: tente outra *availability domain*, outro horário, ou uma região com mais capacidade; também é possível repetir a criação por script (OCI CLI) até conseguir. Escolher a região é definitivo: o volume gratuito só existe na *home region*.
2. **Firewall em duas camadas, mais uma:** (a) **Security List/NSG da VCN** (no console da OCI) precisa liberar 22 e 80/443; (b) o **iptables** da imagem Ubuntu da Oracle vem recusando tudo menos o SSH — com `cloud_provider: oracle` o Ansible insere as mesmas portas do ufw e grava as regras (`netfilter-persistent`); (c) o **ufw** do papel `common`. Faltando qualquer uma, a porta "não abre".
3. **ARM64:** o repositório do Docker já escolhe `arm64` automaticamente (`ansible_architecture`); Caddy, restic e k3s têm pacotes ARM. Imagens de aplicações precisam ter variante `linux/arm64` (veja a aba *Manifest* no Docker Hub) ou ser construídas na própria VM. Imagens só `amd64` falham com `exec format error`.
4. Use o shape **VM.Standard.A1.Flex** (e não pague por engano um shape fora da lista Always Free).

### 24.3 Máquinas de 1 GB (AWS, Oracle Micro, Google e2-micro)
- O papel `common` cria **swap de 2 GB** sozinho quando a RAM é menor que 2 GB e não há swap (`common_swap_mb: 0` = automático; `-1` = nunca; outro número = MB). Arquivo `/swapfile` com permissão 0600, entrada no `fstab` e `vm.swappiness=10`. Sem isso, `docker build` costuma ser morto pelo kernel (OOM).
- O preset **VM de 1 GB** também desliga o auditd e encurta logs e retenção de métricas.
- Ubuntu LTS recomendado; na AWS prefira `t4g.micro` (ARM, mais barata) ou `t3.micro` em us-east-1; no disco, 20–30 GB.

### 24.4 O que **não** foi validado
Nada disso foi executado em uma VM real da Oracle ou da AWS (o ambiente de desenvolvimento não tem acesso a elas). Validado: sintaxe, `ansible-lint`, `yamllint`, os testes do catálogo e a lógica de cálculo do swap. Na primeira VM rode `ansible-playbook playbooks/site.yml --check --diff --tags common` antes de aplicar, e confirme com `swapon --show`, `sudo iptables -S INPUT` e `sudo ufw status`.

## 25. Visual, diagnóstico do ambiente e primeiros passos; o que falta para produção

### 25.1 Visual
O visual segue o Design System da Opsteira: fundo grafite, linhas finas, azul só para interação e poucos cartões (referência: Linear no tema escuro). O escuro é o padrão; claro e automático ficam no menu da conta, no rodapé do menu lateral. Os valores estão em `panel/static/css/tokens.css`, e as regras de uso em `OPSTEIRA_DESIGN_SYSTEM.md`, na raiz do repositório. A cor principal continua sendo a da marca (*Configurações → Marca*).

### 25.2 Diagnóstico do ambiente (*Configurações, Diagnóstico*)
A conferência não executa nada além de `ferramenta --version`: Python, `git`, `docker` (e se o serviço responde ao painel), `ssh`, `ansible-playbook`, `tofu`, `kubectl`, `restic`, `caddy`, `trivy`, `gitleaks`, `semgrep`, `cosign`, DNS e espaço em disco. Cada falta mostra o comando para corrigir; itens obrigatórios (git, docker, Python, disco) são separados dos opcionais. A versão de quem está funcionando fica guardada enquanto o programa for o mesmo; *Verificar de novo* pergunta a todas outra vez, e uma ferramenta com falha é conferida a cada visita. No servidor: `python -m panel doctor` (retorna código 1 se algo obrigatório faltar — útil em scripts de instalação).

**Programas instalados pelo snap (`tofu`, `kubectl`).** O serviço do painel roda com `NoNewPrivileges`, que impede qualquer programa aberto por ele de ganhar privilégios. O snap depende disso, por isso `tofu` funciona no seu terminal e falharia no painel. Para pacotes de modo clássico, que são os dois acima, o painel cria atalhos em `snap-bin/`, dentro dos dados dele, para o programa que está em `/snap/<pacote>/current`; as atualizações do snap continuam valendo. Um pacote de modo restrito não abre assim: o Diagnóstico avisa e mostra como instalar sem o snap. Não tire o `NoNewPrivileges` do serviço para contornar. Código em `panel/snapbin.py`, testes em `test_snapbin.py`.

**Instalar o que falta.** O botão instala de uma vez Trivy, Gitleaks, Semgrep, Ansible, restic, OpenTofu, kubectl e cosign (só o administrador; Linux de 64 bits, Intel, AMD ou ARM). *Instalar só esta* faz uma.

- Tudo fica em `programas/`, dentro dos dados do painel: não usa `sudo` nem mexe no sistema. O que você já instalou e funciona continua sendo usado. As oito somam cerca de 490 MB de download e 1,2 GB em disco.
- A versão e a soma SHA-256 de cada arquivo estão fixadas no código. Arquivo diferente é recusado, e um programa que não abre nesta máquina não substitui o anterior.
- Queda de rede é tentada três vezes. Uma ferramenta que falha não impede as outras; o motivo fica na página, no registro e em Notificações.
- Quando uma versão nova do painel traz uma ferramenta mais nova, aparece *Atualizar ferramentas*.
- Uma instalação nova da Opsteira já faz isso em segundo plano. Para não fazer: `OPSTEIRA_TOOLS=0 ./scripts/install.sh`.
- `git`, `docker` e `ssh` precisam do sistema e vêm do instalador da Opsteira.
- Para tirar as que o painel instalou, apague a pasta `programas/`.

**Onde o painel procura.** Um serviço não conhece o PATH do seu terminal. Além das pastas do sistema, o painel olha `~/.local/bin` (pipx), `~/bin`, `~/go/bin` e o Homebrew, do usuário que roda o serviço. Instalado com `sudo pipx`, o programa fica na pasta do root, e o painel não o vê. Código em `panel/extras.py` e `panel/extras_reqs/`, testes em `test_extras.py`.

### 25.3 Primeiro acesso guiado e primeiros passos
Quem pode publicar e ainda não tem nenhuma aplicação cai no **guia** (`#/start`) na primeira entrada. Ele abre sozinho uma vez só por pessoa; depois fica no cartão *Primeiros passos* e em *Nova aplicação*. Quem já sabe o que quer escolhe *Preencher tudo à mão*, no próprio guia, e cai no cadastro completo. São quatro etapas:

1. **Escolher:** um projeto pronto, o próprio repositório ou o catálogo. Se o Docker não responde, o aviso aparece aqui, antes de qualquer cadastro.
2. **Conferir:** a pessoa conecta a conta do GitHub ou do GitLab ali mesmo e escolhe o repositório em uma lista, ou cola o endereço dele (vale o da página do navegador, inclusive com `/tree/<branch>`) e o painel lê o projeto: branch, pasta, tecnologia, porta, health check, testes e as variáveis do `.env.example`. Se há `DATABASE_URL`, `MONGODB_URI` ou `REDIS_URL` com o endereço de um banco conhecido, ele se oferece para criar o banco e ligar a variável.
3. **Publicar:** acompanha o pipeline em palavras simples. Se falhar, mostra a causa, o que fazer e os campos para corrigir e tentar de novo na mesma tela.
4. **No ar:** o endereço da aplicação e os próximos passos (domínio, avisos, backup, duas etapas).

A leitura (`POST /api/repo/inspect`, em `panel/firststeps.py`) baixa só o último commit numa pasta temporária, apagada no fim. Nada do repositório é executado, atalhos para fora dele são ignorados e valores de segredos do `.env.example` não são copiados. Limites: a porta e o health check são deduzidos do código; quando não aparecem, valem 3000 e `/`, e a tela pede para conferir.

**Conectar a conta sem sair do guia** (`ui/src/views/start/connect.ts`): são os mesmos cadastros de Integrações, *GitHub e GitLab*, e só o administrador conecta. O GitHub devolve sempre para Integrações; a aba do navegador lembra, por até 1 hora, que a pessoa saiu do guia e volta para ele. O token é testado ao salvar, e um token novo que o provedor recusa é apagado na hora.

**Explicação na primeira visita a cada tela** (`ui/src/views/intro.ts`): um quadro no canto diz para que a tela serve e por onde começar, só com o que a pessoa pode fazer. Fechar, apertar Esc ou ir para outra tela conta como visto; *Pular todas* vale para as que faltam. Fica na tabela `screens_seen`, por pessoa. Para rever, *Como funciona esta tela*, no menu da conta (no celular, no fim do Menu), ou *Mostrar de novo* em Configurações, Acessibilidade. Tela nova no menu precisa de um texto nesse arquivo, e `tests/panel/test_screens.py` confere.

O cartão *Primeiros passos* da *Visão geral* tem 7 itens calculados do estado real (Docker, primeira aplicação, primeira publicação com sucesso, avisos, endereço do painel, primeiro backup, 2 etapas do administrador). Some sozinho quando tudo está feito; o administrador também pode ocultá-lo. Quem é de um cliente vê só os itens das próprias aplicações.

### 25.4 O que ainda falta para ser usado em produção (lista honesta)
1. **Validar em ambiente real.** Boa parte já foi feita, e a tabela do cap. 16.1 diz o que ainda falta: domínio público com HTTPS, servidores separados por SSH e os serviços de fora com contas de verdade.
2. ✅ (feito no cap. 26) **Um modo de instalação simples:** hoje há instalador e Ansible, mas falta um único comando (`curl | bash` ou pacote .deb) que instale o painel como serviço, rode o diagnóstico e abra o assistente inicial.
3. **Alta disponibilidade e escala:** o painel é um processo único com SQLite. Serve bem para uma escola ou equipe pequena; para várias equipes seria preciso PostgreSQL e várias réplicas.
4. ✅ (feito no cap. 26) **Registro de imagens próprio e cache de build** (hoje as imagens ficam no Docker local de cada servidor): sem isso, deploy em vários workers reconstrói a imagem em cada um.
5. ✅ (feito no cap. 26) **Domínios e certificados por aplicação** com assistente (hoje exige Caddy configurado via Ansible).
6. ✅ (feito no cap. 26) **Atualização do próprio painel** (versão nova, migração do banco e rollback) pela interface.
7. ~~Cookie HttpOnly + CSRF e política de senhas~~ — feito no cap. 26 (expiração por idade ainda não).
8. ✅ (feito no cap. 26) **Testes de interface automatizados** (Playwright) no CI; hoje a interface é conferida por capturas de tela feitas à mão.

---

## 26. Rumo à produção: CI do projeto, instalação em um comando, atualização pelo painel, domínio/HTTPS, registry e cache, consumo, cookie HttpOnly e política de senhas

Este capítulo fecha a lista do 25.4 **no que dá para fazer sem infraestrutura real**. O que continua dependendo de ambiente real está na seção 26.9, sem maquiagem.

### 26.1 CI do próprio projeto e testes em paralelo
- `.github/workflows/panel-tests.yml` (e `.gitlab-ci.yml`, equivalente) roda em todo push/PR: **pytest em paralelo** (`-n auto`), **fumaça de interface com Playwright**, checagem de sintaxe do JavaScript, **bandit** (severidade média/alta), `yamllint`, `ansible-playbook --syntax-check`, `ansible-lint` e **Gitleaks**.
- A suíte em paralelo cai de ~6,5 min para ~3,3 min em 2 núcleos. Cada worker usa uma faixa própria de portas (`tests/panel/conftest.py`), senão os testes disputavam as mesmas portas.
- Localmente: `make test-panel` (paralelo), `make test-ui`, `make check-ui`, `make security-scan` e `make ci-local` (tudo isso junto). Dependências de desenvolvimento em `requirements-dev.txt`.
- **Testes de interface** (`tests/ui/`): sobem o painel de verdade em outra porta, entram com um navegador real (Chromium), visitam as páginas principais e falham se houver erro de JavaScript. Pulam sozinhos se Playwright/Chromium não estiverem instalados (`pip install -r requirements-dev.txt && playwright install chromium`).

### 26.2 Instalação em um comando
`scripts/install.sh` (Ubuntu/Debian, usuário comum, usa `sudo` só onde precisa): usa o clone atual (ou baixa o projeto, com `OPSTEIRA_REPO=<endereço do repositório>`), roda o instalador existente (`opsteira.sh install`: Docker, serviço do painel, monitoramento) e termina com o **diagnóstico** (`python -m panel doctor`). Também: `make install-oneline`. Variáveis: `OPSTEIRA_REPO`, `OPSTEIRA_BRANCH` (padrão `develop`), `OPSTEIRA_DIR` (padrão `~/opsteira`) e `OPSTEIRA_TOOLS` (`0` não baixa as ferramentas opcionais).

### 26.3 Atualização do próprio painel (Diagnóstico → Atualização do painel)
Só **administrador** e só em instalações feitas com `git clone`.
1. **Verificar agora:** consulta o repositório e mostra a próxima versão numerada, com o que muda nela (47.9).
2. **Atualizar:** exige a **senha** (e o código de 2 etapas, se ativo); recusa se houver alterações locais nos arquivos; uma publicação em andamento continua (cap. 50.4); faz **backup do banco do painel**; avança só em *fast-forward* (nunca sobrescreve commit local); confere que o código compila; **ensaia a versão nova** e só então reinicia (o systemd sobe de novo).
   - **Ensaio** (`panel/trial.py`): a versão nova abre em outra porta, com uma cópia do banco, enquanto a atual continua no ar. No ensaio não há Docker, tarefas de fundo nem avisos para fora. Se ela não abrir, a atualização é cancelada com o motivo, **sem o painel sair do ar**.
   - **Vigia** (`panel/bootguard.py`): depois do reinício, a versão nova tem três tentativas para abrir, com até 60 segundos em cada. Se não conseguir, o código volta sozinho ao commit anterior, e o Diagnóstico e as Notificações mostram o motivo. O banco não é trocado; o backup feito antes fica em *Backups*.
   - Pelo terminal, `./scripts/opsteira.sh update` faz o mesmo ensaio e a mesma vigia. Para ensaiar à mão a versão que está na pasta: `python -m panel trial`.
3. **Voltar à versão anterior:** restaura o commit guardado e reinicia (o banco não é revertido; use o backup do painel se precisar).
Tentativas erradas de senha são limitadas (5 em 15 min) e tudo fica na auditoria (`painel.atualizado`, `painel.revertido`…). Nada usa shell: o painel chama `git` com argumentos fixos.

### 26.4 Webhook guiado e assistente de domínio/HTTPS (aba *Configuração* da aplicação)
- **Webhook (push-to-deploy):** o painel cria (ou remove) o webhook direto no GitHub/GitLab com o segredo da aplicação (eventos: push, pull request/merge request, workflow/pipeline). Só administrador; o segredo nunca volta na resposta nem vai para log; recusa criar quando a URL pública do painel aponta para o próprio computador (o provedor não conseguiria chamá-la).
- **Domínio e HTTPS:** digite o domínio e o painel confere, passo a passo: IP público do servidor → registro DNS → portas 80/443 → certificado (validade e emissor), com a correção sugerida em cada falha. Recusa nomes locais e domínios que resolvem para endereços internos (nada de varredura da rede interna). Se tudo estiver certo, um botão grava o domínio na aplicação.
- **Mais de um endereço:** em *Configurar → Geral → Domínio e HTTPS*, **Outro endereço** acrescenta até 20. Cada um **leva ao principal** (redirecionamento permanente, o certo para o `www`) ou **abre o mesmo site**. Todos têm certificado próprio, então cada um precisa apontar para o servidor no DNS. Um endereço não pode estar em duas aplicações.
- **Senha para abrir o site:** o proxy pede usuário e senha antes de o acesso chegar à aplicação. No ambiente de teste, fica na aba *Ambientes*; nas outras aplicações, em *Configurar → Geral*. O painel guarda só o resumo da senha (bcrypt), cifrado. A senha vale para os endereços, não para a porta direta do container, e não funciona junto com uma API que usa o cabeçalho `Authorization`. Em cluster Kubernetes, os dois recursos ficam no Ingress do cluster.
- **Conectar o GitHub por um botão** (`panel/githubapp.py`): *Integrações → GitHub e GitLab → Conectar com o GitHub*. O painel cria um GitHub App só desta instalação, você confirma o nome na página do GitHub e escolhe os repositórios. Para repositórios de uma organização, escreva o nome dela antes; é preciso ser dono. Funciona também com o painel em `localhost`, porque quem vai e volta é o seu navegador. O painel guarda a chave do aplicativo, cifrada, e com ela pede um token de 1 hora por vez, que fica só na memória e só alcança os repositórios escolhidos. Um token colado à mão continua valendo para o que o aplicativo não alcança, e é ele que cria repositórios a partir de um modelo. **Desconectar** faz o painel esquecer a chave; para apagar o aplicativo, use a página dele no GitHub. Aplicações de organizações do painel nunca usam esta conta.

### 26.5 Registry próprio, cache de build e consumo
- **Papel Ansible `registry`** (tela do Ansible → *Registry de imagens*): Docker Distribution com senha (bcrypt), escutando só em `127.0.0.1` por padrão, container sem privilégios e sistema de arquivos somente leitura.
- **Cache de build** (Integrações, Docker Hub e registries): informe o endereço base (ex.: `127.0.0.1:5000/cache`) e cadastre o registry com usuário/senha. O build usa `--cache-from` e publica a imagem como cache ao final. **Falha no cache nunca derruba a publicação** (só aparece um aviso no log).
- **Consumo e limites** (aba *Métricas* da aplicação): média e pico de CPU/memória × limites configurados, em 1, 7 ou 30 dias, com dicas ("o pico chegou perto do limite", "limite folgado demais") e custo estimado quando a aplicação pertence a um cliente com preços. Os limites mudam na aba *Configuração*.

### 26.6 Sessão em cookie HttpOnly e proteção CSRF
- O navegador do painel recebe a sessão num cookie **HttpOnly** (JavaScript não consegue ler, então um XSS não leva o token embora), **SameSite=Strict**, **Secure** quando o acesso é por HTTPS (inclusive atrás de proxy confiável), sem `Max-Age` (some ao fechar o navegador). A interface não guarda mais token em `sessionStorage`.
- Pedidos que **alteram** algo, feitos por cookie, exigem o cabeçalho `X-TB-CSRF` (derivado da sessão) **e** origem igual à do painel (`Origin`/`Sec-Fetch-Site`). Um token CSRF de outra sessão não vale.
- **API e CLI não mudam:** continuam usando `Authorization: Bearer` (e não precisam de CSRF). Só o navegador (cabeçalho `X-TB-Client: web`) recebe cookie.

### 26.7 Política de senhas (Acesso e login → Política de senhas)
Tamanho mínimo (8 a 64), símbolo obrigatório (opcional), bloqueio de senhas comuns/repetitivas (ligado por padrão) e recusa de senha que contenha o nome do usuário (desligado por padrão); sempre exige maiúscula, minúscula e número. Vale para criação de usuário, troca e recuperação de senha. Alteração só do administrador e auditada.

### 26.8 Revisão interna de segurança (bandit)
Rodamos o **bandit** em todo o painel: os 5 achados de severidade alta eram hashes MD5/SHA-1 usados só por protocolo (handshake WebSocket, ETag, id de job) e foram marcados como não criptográficos; no SQL montado por texto, os nomes de coluna agora passam por `db.ident()` (só `[a-z0-9_]`), e as chamadas de saída (`urlopen`) só aceitam `http(s)://`. O que ficou aceito de propósito está em `bandit.yaml`, com o motivo de cada regra. **Isso não substitui uma revisão externa.**

### 26.9 O que continua faltando (lista honesta)
1. **Validação em ambiente real** continua valendo muito. A tabela do cap. 16.1 mostra o que já rodou de verdade e o que falta (Ansible nos servidores, domínio com certificado, GitHub/GitLab e SMTP). Há o roteiro do laboratório (Opsteira Lab) e o `install.sh`/diagnóstico para o primeiro teste numa VM de verdade.
2. **Revisão de segurança externa** (pentest): só fizemos revisão interna.
3. **Escala/HA:** continua um processo único com SQLite; PostgreSQL e várias réplicas **não** foram implementados.
4. **Front-end sem build:** o JavaScript continua em arquivos simples (agora com checagem automática de sintaxe e testes de interface), sem modularização/empacotamento.
5. **Expiração de senha por idade** não foi implementada (só tamanho, símbolo e bloqueio de senhas comuns).
6. Entre servidores Docker a imagem ainda vai por `docker save | load`; o registry (cap. 29) guarda as versões e abastece o Kubernetes.

### 26.10 As duas pipelines do mesmo commit (página da pipeline)
No topo da página de cada pipeline ficam as duas, uma sobre a outra e com o mesmo desenho de etapas ligadas: primeiro a do repositório (**GitHub Actions** ou **GitLab CI**), depois a da **Opsteira**. As duas atualizam sozinhas a cada 4 s enquanto algo estiver rodando.

- **Uma cor e um ícone para cada uma:** o bloco do GitHub ou do GitLab tem fundo azul-petróleo, e o da Opsteira usa a cor da marca. O quadro do log repete a cor da pipeline da etapa clicada.
- **A frase no alto** diz como uma depende da outra naquele momento, por exemplo "A publicação está esperando o GitHub Actions terminar: Testes" ou "O GitHub Actions falhou, mas esta versão foi publicada, porque a publicação não espera por ele".
- **Todos os jobs aparecem.** No GitHub, a ordem vem do `needs` do arquivo do workflow naquele commit, e os jobs que ainda não começaram entram como pendentes. No GitLab, as colunas são os estágios. Se o arquivo do workflow não puder ser lido (falta a permissão de leitura de *Contents* no token, ou é uma análise automática do GitHub), os jobs aparecem numa coluna só, com aviso.
- **Clique em qualquer etapa**, das duas, para ver embaixo os passos, o log e de quais jobs ela depende. O GitHub só entrega o log quando o job termina; o GitLab entrega também durante a execução. Os commits da publicação vêm logo depois.
- Se o commit tem mais de um workflow, cada um tem o seu desenho (até 6). De um workflow refeito, vale a execução mais nova.
- **Esperar o CI antes de publicar:** chave no fim do bloco da Opsteira (papel *dev* ou superior). Ligada, as próximas publicações ganham a etapa **CI**, que aguarda o CI daquele commit ficar verde; se falhar ou estourar o tempo, a produção não é alterada.
- **Repositório local:** no lugar da pipeline do provedor aparecem os passos para ligar a aplicação a um repositório no GitHub. O painel não faz esse vínculo sozinho.
- Segurança: só leitura, com os mesmos cuidados da seção 20.5. O log passa pelo removedor de segredos e mostra só o final (200 mil caracteres). O GitHub entrega o log por outro servidor, e o token não vai junto.
- Validação: `tests/panel/test_ciview.py`, `test_sidebyside.py` e `tests/ui`. O desenho foi conferido com as APIs reais do GitHub (este repositório, com log) e do GitLab (projeto público, sem log, que exige token).

### 26.11 Pipeline padrão: configurar uma vez para todas as aplicações
Em *Projetos → Pipeline padrão* (`#/pipeline`) ficam os ajustes que valem para todas as aplicações que seguem o padrão. Só administradores mudam; os outros papéis da equipe podem ver.

- **Formulário ou código:** o seletor no topo troca entre os campos e o editor (`#/pipeline/codigo`). Os dois mostram a mesma configuração, e o que foi mudado em um vai para o outro. O código é TOML, conferido enquanto você digita: cada erro diz a linha, e clicar leva até ela. *Inserir exemplo* traz etapas prontas. O que não estiver escrito volta ao valor de fábrica. Os comentários ficam guardados até alguém mudar um ajuste pelo formulário.
- **O desenho das etapas** diz o que cada uma faz na próxima publicação: *sempre roda*, *ligada*, *desligada* ou, no caso dos testes, *se houver teste*. Muda na hora conforme você mexe nas opções, e é o mesmo em *Configurar, Pipeline* de cada aplicação.
- **Testes e comando de release** do padrão são uma reserva: só rodam nas aplicações que seguem e não têm o próprio comando, e nunca são gravados nelas.
- **O que tem padrão:** testes, comando de release, publicação automática, etapas extras (até 10), Trivy (procurar e bloquear), exigir CI, aprovação, backup antes de publicar, estratégia de publicação (com a troca gradual), memória e CPUs.
- **O que fica em cada aplicação:** branch, pasta, Dockerfile, porta, health check e o caminho testado no canário.
- **Antes de salvar**, a tela mostra o que muda em cada aplicação, e avisa quando exigir CI faria falhar uma aplicação sem token do GitHub ou GitLab. A mudança vale na próxima publicação (o publicação automática vale na hora).
- **Aplicações novas** nascem seguindo tudo, menos o que for escolhido diferente no cadastro. **As que já existiam** antes desta função não seguem nada até alguém ligar, na aba *Aplicações* (uma ou todas) ou na própria aplicação.
- **Em cada aplicação** (*Configurar*, *Pipeline* e *Tipo e estratégia*), cada ajuste diz se segue o padrão. O que o código da aplicação define aparece travado no campo, com o aviso. Mexer em um ajuste faz valer só ali; *Seguir o padrão* desfaz.
- **Quem vale mais**, do menor para o maior: padrão, ajuste da aplicação, código da pipeline cadastrado no painel, `opsteira.toml` do repositório, regra obrigatória (capítulo 41). Se o arquivo sair do repositório, o ajuste que segue o padrão volta para ele na publicação seguinte.
- **Não se aplica:** estratégia só vale para aplicações web e exigir CI só para repositórios do GitHub e do GitLab; nas outras, o padrão não muda nada. Prévias de Pull Request copiam a aplicação de origem, e aplicativos do catálogo ficam de fora.
- **Trava:** sem o cadeado, um desenvolvedor da equipe pode trocar o ajuste na própria aplicação. Com ele, ninguém troca (capítulo 41). As trocas ficam na *Auditoria* (`pipeline.padrao_alterado`, `pipeline.padrao_seguido`, `app.alterada`).

| API | O que faz |
|---|---|
| `GET /api/pipeline-defaults` | o padrão e a situação de cada aplicação |
| `POST /api/pipeline-defaults/code` com `{"code": "..."}` ou `{"values": {...}}` | confere o código, com a linha de cada erro, ou escreve o código dos ajustes |
| `POST /api/pipeline-defaults/preview` | o que mudaria, sem gravar (administrador) |
| `PUT /api/pipeline-defaults` | grava os ajustes enviados, ou `{"code": "..."}` (administrador) |
| `POST /api/pipeline-defaults/follow` com `{"app_ids": [1], "dry_run": true}` | faz as aplicações seguirem tudo; com `dry_run`, só mostra (administrador) |
| `PATCH /api/apps/{id}` com `{"pipeline_follow": {"memory": true}}` | liga ou desliga um ajuste em uma aplicação |

Seções aceitas no código do padrão (as mesmas do `opsteira.toml`, mais `auto`, `strategy` e `[rollout]`; `[app]`, `[build]`, `[env]`, `[runtime]` e `policy` são recusados, com a explicação de onde configurar):

```toml
[deploy]
auto = true
require_ci = false
approval = true
backup = false
strategy = "canary"        # rolling, canary ou bluegreen

[rollout]
steps = [10, 50]

[security]
trivy = true
trivy_block = false

[resources]
memory = "512m"
cpus = "1"

[test]
image = "node:22-alpine"
command = "npm ci && npm test"

[[stage]]
name = "lint"
image = "node:22-alpine"
command = "npm ci && npm run lint"
```

**Código:** `panel/pipedefaults.py`, `panel/pipecode.py`, `ui/src/views/app/code-editor.ts`, `ui/src/views/pipeline.ts` e `ui/src/views/app/inherit.ts`. **Testes:** `tests/panel/test_pipedefaults.py` e `tests/ui/test_smoke.py`.

---

## 27. Aplicações Docker Compose (vários serviços)

### 27.1 Como usar
Em **Nova aplicação**, escolha *Docker Compose* em "Como o projeto roda" (ou o modelo **Site + Redis com Docker Compose**). O painel encontra `compose.yaml`, `compose.yml`, `docker-compose.yml` ou `docker-compose.yaml` na pasta do código.

- **Serviço principal:** é o que recebe as visitas. O painel escolhe pela porta; para escolher você, preencha o nome na aba *Serviços* ou use o rótulo `opsteira.main: "true"`.
- **Variáveis:** as da aba *Variáveis* preenchem os `${NOMES}` do arquivo e chegam ao serviço principal. Um serviço com `env_file: .env` que não está no Git recebe essas mesmas variáveis.
- **Migração de banco:** crie um serviço que roda e termina, e faça o principal esperar por ele com `condition: service_completed_successfully`.
- **Volumes:** ficam entre publicações e entram nos backups. Uma pasta como `./dados`, que não está no Git, vira volume sozinha.

### 27.2 O que acontece em uma publicação
1. O repositório é copiado para `data/compose/<aplicação>/<deploy>/` e o `docker compose config` resolve o arquivo. As variáveis do próprio painel **não** ficam visíveis para ele.
2. O painel monta um arquivo novo só com o que é aceito (`compose.py`). Todos os problemas aparecem de uma vez, antes de construir.
3. As imagens são construídas com a etiqueta da publicação e o `up` recria **só os serviços que mudaram**: um banco sem mudança nem reinicia.
4. O painel espera cada serviço ficar como deveria e confere o endereço de saúde. Se algo falhar, **a versão anterior volta sozinha**, mas uma migração já aplicada no banco não é desfeita.

As 5 últimas versões ficam guardadas para rollback. Nenhum segredo é gravado nessas pastas.

### 27.3 O que é recusado, e por quê
`privileged`, `cap_add` fora do padrão, rede/PID/IPC do servidor, dispositivos, `security_opt`, volumes e redes externas, pastas fora do repositório (inclusive por atalho e `docker.sock`), `include` e `extends` de outro arquivo. Opção desconhecida também é recusada. Só o serviço principal publica porta, em `127.0.0.1`.

### 27.4 Limites de hoje
Roda neste computador, com uma cópia de cada serviço (sem réplicas, servidores remotos ou Kubernetes). Não há canário: a troca causa uma pausa de alguns segundos. Para trocar entre Compose e outro tipo depois de publicar, crie outra aplicação.

**Testes:** `tests/panel/test_compose.py`. Com Docker real (Compose 5.8.1, Ubuntu) foram conferidos: site + Redis + migração, variáveis com símbolos, versão quebrada, migração que falha, rollback com os dados mantidos, reinício e arquivo perigoso.

---

## 28. Cofres externos de segredos

### 28.1 A ideia
A variável deixa de guardar a senha e passa a guardar o **caminho** até ela: `cofre://<conexão>/<item>#<campo>`. O valor é lido na hora de publicar, reiniciar ou rodar uma tarefa. Trocar a senha vira: mudar no cofre e reiniciar a aplicação.

A referência funciona na aba *Variáveis*, em *Variáveis comuns* e no `[env]` do `opsteira.toml`.

### 28.2 Quais cofres
| Cofre | Como o painel entra | Grava? |
|---|---|---|
| **Bitwarden / Vaultwarden** | e-mail e senha mestra, com chave de API pessoal se houver duas etapas | sim |
| **Bitwarden Secrets Manager** | token de acesso de uma conta de máquina | não |
| **OpenBao / HashiCorp Vault** (KV v2) | AppRole (melhor) ou token | sim |

Em **Cofres de segredos** há dois caminhos: *Conectar um cofre* e *Instalar um cofre aqui*. O segundo instala o **Vaultwarden**, servidor livre compatível com os aplicativos do Bitwarden (não é um produto da Bitwarden). Escolhemos ele porque o servidor oficial é bem mais pesado e porque hospedar o Secrets Manager exige plano Enterprise.

A instalação cria a conta do painel, conecta, **fecha os cadastros** e liga o backup diário (7 últimos). A página de administração do Vaultwarden fica desligada. Com um domínio e o proxy ligado, a equipe acessa por HTTPS.

### 28.3 Usar no dia a dia
- **cofre…** (em cada variável): busca o item e o campo. Só aparecem nomes, nunca valores.
- **Mover para o cofre:** grava, lê de volta para conferir e só então troca o valor pela referência.
- **Testar segredos do cofre:** diz quais referências abrem.

### 28.4 Segurança
- O protocolo do Bitwarden é falado direto pelo painel (`panel/secretvault/`). A senha mestra não sai daqui: o servidor só recebe um derivado dela.
- As credenciais da conexão ficam cifradas no banco do painel e nunca voltam para a tela. Mudar o endereço exige digitá-las de novo.
- O administrador decide se desenvolvedores usam o cofre e em quais aplicações. A regra é conferida ao salvar **e** ao publicar, inclusive para grupos e `opsteira.toml`.
- Use uma conta só para o painel, vendo apenas o necessário. Quem pode publicar uma aplicação consegue, pelo código dela, ler os segredos que ela recebe.

### 28.5 Quando algo dá errado
- **Item ou campo não existe:** a publicação para na pré-verificação, diz qual variável e a produção não muda.
- **Cofre fora do ar:** o painel usa a última cópia cifrada dos segredos já usados, avisa no log e abre um alerta. A cópia pode ser desligada por cofre; sem ela, publicar e reiniciar falham até o cofre voltar.
- **Valor com várias linhas** (ex.: chave PEM): variável de ambiente não aceita; guarde em base64.

**Testes:** `tests/panel/test_extvault.py`. Com servidores reais (Vaultwarden 1.38.0 e OpenBao 2.7.4) foram conferidos: instalar, entrar com senha e com chave de API, item de organização, mover, publicar, reiniciar com o cofre parado, backup, restauração, domínio com HTTPS local e AppRole vencido. **Não foram testados** com uma conta na nuvem do Bitwarden; o Secrets Manager foi conferido só com os vetores publicados e um servidor simulado. Contas no formato de criptografia mais novo do Bitwarden ainda não são lidas, e o painel avisa.

---

## 29. Guardar as versões num registry

Sem registry, as imagens das versões ficam só no disco do servidor do painel. Com ele, cada versão aprovada também é enviada para fora, e o rollback funciona mesmo que a imagem daqui tenha sido apagada.

### 29.1 Como ligar
1. *Integrações, Docker Hub e registries → Novo registry*: informe o endereço (`ghcr.io`, Docker Hub ou o seu) e o login, e clique em **Testar**.
2. No cartão **Guardar as versões num registry**, informe o endereço base (ex.: `ghcr.io/minha-empresa/apps`) e salve.

No GHCR o login é o usuário do GitHub com um token que tenha a permissão `write:packages`.

### 29.2 O que acontece
- Depois da etapa **Segurança**, a pipeline ganha a etapa **Registry**. Só vai para lá o que passou pelos testes e pela análise.
- Se o envio falhar, a publicação **continua** e a etapa fica com aviso: um registry fora do ar não pode impedir uma correção urgente.
- No rollback ou ao aumentar réplicas, se a imagem não está mais aqui, o painel baixa do registry e confere se é a mesma antes de usar.
- No Docker Compose, a imagem de cada serviço construído pelo projeto é enviada.
- O login usado fica num arquivo temporário apagado no fim; não sobra credencial no Docker do servidor.

### 29.3 Kubernetes com registry privado
Se o cluster usa um registry cadastrado com login, o painel cria o Secret `opsteira-registry` no namespace e os pods passam a baixar a imagem com ele.

### 29.3-A A página de um servidor

Em *Infraestrutura → Servidores*, o nome abre a página da máquina: processador, memória, disco, há quanto tempo está ligada e os containers, com de quem é cada um. As medidas vêm de uma conexão SSH só, na hora em que a página abre, e nada é instalado lá. *Neste computador* mostra o mesmo da máquina do painel. Em um cluster aparecem só as aplicações e o consumo delas.

**Corrigir o cadastro** serve para quando a mesma máquina mudou de endereço, usuário ou porta. O painel testa o endereço novo antes de salvar e recusa se as aplicações que rodam no servidor não estiverem lá.

### 29.4 Servidores com versões diferentes do Docker
O Docker 29 guarda as imagens de outro jeito e dá outro identificador para a mesma imagem. Por isso a conferência de integridade compara também o **conteúdo** (camadas e configuração). Conteúdo diferente continua bloqueado.

**Testes:** `tests/panel/test_publish.py` e `tests/panel/test_kubernetes.py`; o que rodou de verdade está no cap. 16.1.

---

## 30. Restaurar tudo em uma máquina nova

O servidor queimou ou vai ser trocado? O caminho é: instalar a Opsteira vazia, trazer a pasta de dados e mandar reconstruir. O painel recria sozinho os bancos (com as mesmas senhas), o cofre, os volumes e as aplicações (no mesmo commit que estava no ar).

### 30.1 Com a folha de recuperação (o mais simples)
Vale para quem ligou a **Cópia fora deste servidor** (cap. 47.5) e guardou a folha.

1. Instale a Opsteira na máquina nova e pare o painel (`sudo systemctl stop opsteira-panel`, ou Ctrl+C se ele roda no terminal).
2. Leve a folha para a máquina e rode, na pasta da Opsteira e com o mesmo usuário e a mesma `PANEL_DATA` do painel: `python3 -m panel offsite-restore folha-de-recuperacao.txt`. O comando traz o banco do painel, a chave mestra, os repositórios próprios e o último backup de cada banco, volume e serviço.
3. Ligue o painel, entre com o usuário e a senha de antes e clique em **Reconstruir nesta máquina**, em *Backups*.
4. Apague a folha da máquina.

### 30.2 Com o backup externo do Ansible
1. Rode o `site.yml` na máquina nova com o **mesmo** `backup_repository` e a mesma senha do restic.
2. Entre nela por SSH e rode:
   ```bash
   sudo opsteira-restore --list     # mostra as cópias
   sudo opsteira-restore            # restaura a mais recente (ou informe o ID)
   ```
3. Entre no painel com o usuário e a senha de antes.

Os dados que estavam na máquina nova não são apagados: ficam em `/var/lib/opsteira.antes-<data>`. Faça isso no mesmo dia da instalação, antes que a máquina nova grave a primeira cópia dela no repositório; se já gravou, escolha a cópia certa pelo ID.

### 30.3 Com a pasta de dados da máquina antiga
1. Pare o painel e copie a pasta de dados inteira da máquina antiga (`panel/data` ou o que estiver em `PANEL_DATA`), com o arquivo `master.key`. Se você só tem o backup do banco do painel, use `python -m panel restore-panel arquivo.sqlite.gz` e copie também `master.key`, `backups/` e `managed-repos/`.
2. Rode `python -m panel rebuild`, ou ligue o painel e use o botão **Reconstruir nesta máquina** em *Backups*.

### 30.4 Regras
- **O que já existe não é tocado.** Container presente fica como está, e volume presente nunca é sobrescrito. Pode rodar de novo sem medo.
- Um arquivo de backup com checksum diferente é recusado, e a aplicação que depende dele não é publicada com dados vazios.
- Enquanto faltar um volume que tem backup, publicar aquela aplicação é recusado. Sem essa trava, ela subiria com o volume vazio e pareceria pronta.
- Dados guardados em **outro disco** (cap. 13.1): monte um disco no mesmo caminho antes de reconstruir. Se as pastas de um serviço não vieram junto, o painel cria e põe nelas o último backup (cap. 47.6). Sem o disco, o item aparece como *precisa de você*.
- Sem a chave mestra (`master.key`), os segredos não abrem. Guarde uma cópia fora do servidor.
- Aplicações com aprovação obrigatória esperam a sua aprovação.

**Teste feito em 24/12/2026:** servidor antigo desligado; servidor novo montado pelo Ansible; `opsteira-restore` levou 1 min 24 s. Conferido um a um: 5.000 linhas no PostgreSQL, tabela no MySQL, chave no Redis, arquivo de 3 MB com o mesmo hash, 20.000 linhas no banco de um aplicativo do catálogo, login do cofre e o segundo servidor respondendo.

**Testes:** `tests/panel/test_rebuild.py`.

---

## 31. Organizações: pessoas, papéis e rede separada

Uma **organização** é uma empresa ou cliente que usa a plataforma (antes o menu se chamava *Clientes*). Ela junta pessoas, aplicações, rede, página de status e relatório de uso. Fica em *Pessoas e acesso, Organizações*.

**Aviso na página de status:** na organização, aba *Página de status*, o administrador escreve um aviso com título, texto, início e fim. Ele aparece assim que é salvo, com o período, e sai sozinho no fim. A opção *Mostrar na página de todas as organizações* serve para uma manutenção do servidor. Os encerrados ficam 90 dias na lista (`statuspage.py`).

### 31.1 Pessoas e papéis

Cada conta é da **equipe da plataforma** (vê tudo, conforme o perfil) ou de **uma** organização (vê só as aplicações dela).

| Papel na organização | O que faz |
|---|---|
| Só leitura | Acompanha aplicações, pipelines e resultados dos testes |
| Desenvolvedor | Publica, volta versões, edita variáveis e lê os logs |
| Responsável | O mesmo, e cuida das pessoas; se houver limite de aplicações, também cadastra as dela |

- O Responsável usa *Minha organização* para adicionar pessoas, mudar papéis e desativar contas. Ninguém digita a senha de outra pessoa: o painel gera um link de uso único. Ele não muda a própria conta, para a organização não ficar sem ninguém por engano.
- **Limite de aplicações:** com 0, só a equipe cadastra. Acima de 0, o Responsável usa *Nova aplicação* (o guia do primeiro acesso). Ele escolhe repositório, branch, pasta, porta e health check. Domínio, recursos, servidores e estratégia continuam com a equipe. Endereços deste computador e da rede interna são recusados.
- **O que quem é da organização não vê:** aplicações de outras, servidores, bancos, catálogo, segurança, auditoria e configurações. Pedir o endereço direto devolve "não encontrado". Toda rota da API nasce fechada para essas contas e só abre com a marca `client=` (`clientaccess.py`).
- Um administrador não pode ser de uma organização, e uma organização com pessoas ligadas não pode ser removida.

### 31.2 Rede separada no Docker

Com a rede separada, os containers da organização ficam em `tb-org-<número>`. Os das outras não chegam neles, nem pelo nome nem pelo IP.

- **Organização nova** já nasce separada. **As que existiam antes da atualização continuam na rede comum**, funcionando como sempre, até um administrador clicar em *Separar rede* na aba *Rede*.
- **O que vai junto:** bancos vinculados e serviços usados só por ela. Um banco vinculado a aplicações de duas organizações fica nas duas redes. O proxy entra na rede para os domínios continuarem abrindo.
- **Aviso antes:** o painel procura nas variáveis quem usa quem e lista o que deixaria de funcionar.
- **A troca é feita com tudo no ar:** primeiro liga a rede nova, depois desliga a antiga e confere a saúde. Se algo não responder, desfaz sozinho. Nada é reiniciado, mas pode haver uma oscilação de menos de um segundo.
- Mudar uma aplicação de organização leva os containers para a rede certa. Com um pipeline em andamento ou esperando aprovação, o painel pede para tentar depois.
- Se a rede da organização não puder ser criada, a aplicação não sobe na rede comum: a publicação falha e avisa.

**Limites:**
- A separação vale para o Docker. No Kubernetes as aplicações ainda não são separadas.
- Em servidores remotos, a porta de cada réplica fica aberta no servidor: libere no firewall só o endereço do painel. O mesmo vale para serviços que você *liberou para a rede*.
- O aviso só enxerga endereços guardados em variáveis, não os escritos dentro do código.
- Os containers de build e de testes usam a rede padrão do Docker.
- O Docker cria cerca de 30 redes com a configuração de fábrica. Para mais organizações, ajuste `default-address-pools` no `/etc/docker/daemon.json`.

**Testado com Docker real** (29.10): dados criados pela versão anterior, atualização, separação com pedidos em andamento (2 de 37 falharam na troca), bloqueio por nome e por IP entre organizações, banco, Redis e domínio respondendo, deploy novo, reinício, banco recriado e volta para a rede comum.

**Código:** `orgs.py` (pessoas e cadastro), `orgnet.py` (rede), `clientaccess.py` (acesso). **Testes:** `tests/panel/test_orgs.py` e `test_clientaccess.py`.

---

## 32. Configurações: acessibilidade, avisos e assistente de IA

Cada aba de *Configurações* tem endereço próprio e só busca o que mostra: Minha conta, Acessibilidade, Plataforma, Avisos, Assistente de IA, Terminal web, Marca.

### 32.1 Acessibilidade (todas as pessoas, inclusive clientes)
O menu da sua conta, no rodapé da barra lateral, abre a tela. Tudo muda na hora, e a área **Experimente aqui** mostra o resultado.

| Grupo | O que dá para mudar |
|---|---|
| Ajustes prontos | Padrão, Enxergar melhor, Leitura confortável, Menos distração |
| Texto | tamanho (100% a 150%; no celular o máximo é 130%), letra mais legível, espaço maior, links sempre sublinhados |
| Cores | tema e alto contraste |
| Efeito ao passar o mouse | Nenhum, Suave, Forte ou Contorno, separado para botões, nomes e links, linhas e cartões, e menu; cor do efeito |
| Dicas | ligar ou desligar, tamanho e tempo para aparecer. Também aparecem com a tecla Tab, e Esc fecha |
| Teclado e movimento | marca de foco mais forte, botões maiores, sem animações |

- As escolhas ficam na **conta** (coluna `users.prefs`, `panel/prefs.py`) e valem em qualquer computador. O navegador guarda uma cópia para aplicar antes de a tela aparecer (`ui/src/boot.ts`).
- Para criar uma opção nova: `OPTIONS` em `panel/prefs.py`, `DEFAULTS` em `ui/src/core/prefs.ts` e o visual em `static/css/a11y.css`. Um teste confere se as duas listas são iguais.

### 32.2 Avisos
Um bloco por canal: **Slack, Teams ou Discord**, **WhatsApp**, **Telegram** (cap. 47.4) e **E-mail**. Cada um tem a sua situação (desligado, falta testar, funcionando, com erro), o seu botão de salvar e o seu **Enviar teste**, que espera a resposta do serviço e mostra o motivo quando não chega.

- **WhatsApp:** a Meta só entrega texto livre até 24 horas depois da última mensagem que a pessoa mandou para o número.
- **Gmail e Outlook:** pedem uma "senha de app". A porta 465 já começa cifrada; a 587 usa STARTTLS.
- **Endereço do painel:** com `127.0.0.1` ou `localhost`, os botões das mensagens só abrem no próprio computador do painel.

### 32.3 Assistente de IA e a chave do Gemini
Cada provedor (Google Gemini, Anthropic Claude e OpenAI ou compatível) guarda a **sua** chave e o **seu** modelo. Trocar de provedor não apaga nada.

- Depois de salva, a chave não volta para a tela: aparecem só os últimos caracteres, a data da última troca e o resultado do último teste.
- **Testar**, **Substituir**, **Alterar modelo** e **Remover** são ações separadas. Trocar a chave não pede os outros dados de novo.
- Erro 503 ou de limite de uso é tratado como problema temporário do provedor: a chave continua salva. Só você remove.
- A mesma regra vale para GitHub, GitLab, Docker Hub, registries, e-mail, WhatsApp, Telegram, captcha e login com Google.

1. Abra o [Google AI Studio](https://aistudio.google.com/app/apikey), clique em criar chave e copie com o botão.
2. Cole em *Integrações, Assistente de IA* e clique em **Salvar e testar**.

A chave tem perto de 40 caracteres ou mais e começa com `AIza` ou `AQ.` (formato novo).

**Por que dava "chave inválida" com tudo preenchido:** o campo era do tipo senha, e o navegador colocava nele a senha salva do painel. O valor errado era gravado por cima da chave. Agora:
- campos de chave e token (`ui/src/core/secret.ts`) não são campos de senha, então o navegador não os preenche; o botão *Mostrar* deixa conferir;
- um valor que não parece chave é recusado e **não é enviado** ao Google; se já havia um salvo, a tela pede para colar de novo;
- se uma chave nova é recusada, a anterior, que funcionava, volta;
- a chave de um provedor nunca é enviada para outro.

**Testes:** `tests/panel/test_prefs_avisos.py`, `tests/panel/test_ai_gemini.py` e `tests/ui/test_smoke.py`.

---

## 33. Diagrama: o que está rodando e como tudo se liga
A tela *Diagrama* se organiza sozinha: não é preciso arrastar nem dar zoom, e nada fica por cima de nada.

| Visão | O que mostra |
|---|---|
| Caminho do acesso | três colunas, da esquerda para a direita: **Entrada** (o proxy que recebe os domínios), **Aplicações** e **Bancos de dados**, com linhas entre o que está ligado |
| Por servidor | um quadro por máquina, com as aplicações e quantas cópias rodam nela |

- **Filtros:** *Com problema* deixa só o que precisa de atenção; a busca procura pelo nome.
- **Detalhes:** clicar em um item (ou Tab e Enter) destaca as ligações dele e abre o painel com ações, ligações e configuração rápida. Esc fecha e volta para o item.
- **Vincular um banco:** abra a aplicação no painel, escolha o banco e clique em *Vincular banco*. A variável de conexão é criada na hora e entra em uso na próxima publicação. *Desvincular* desfaz.
- **Outros itens:** infraestrutura, monitoramento e containers que não são do painel ficam em uma lista fechada no fim.
- **Sem espaço para as colunas** (celular ou texto ampliado), elas viram blocos um embaixo do outro, e cada item diz por escrito a que está ligado.
- O estado de cada aplicação é o mesmo das outras telas (`app_view` em `panel/apps.py`), para o diagrama nunca dizer algo diferente.

**Código:** dados em `panel/diagram.py`; desenho em `ui/src/views/diagram.ts` e `views/diagram/{map,node}.ts`; visual em `static/diagram.css`. **Testes:** `tests/panel/test_docker_host.py` e `tests/ui/test_smoke.py`.

---

## 34. Auditoria: buscar, exportar e escolher o tempo de guarda
A tela *Auditoria* é só para administradores e mostra quem fez o quê, quando e de onde.

- **Buscar:** por texto, período, usuário e assunto. A tela traz 200 registros por vez; *Carregar mais* busca os seguintes.
- **Exportar:** no botão *Exportar*, *Planilha (CSV)* abre direto no Excel em português; *JSON* serve para outros programas. O arquivo leva **todos** os registros do filtro, com as horas no fuso do seu computador. Acima de 200 mil registros, o painel pede um período menor em vez de cortar o arquivo. Cada exportação fica registrada na própria auditoria.
- **Tempo de guarda:** o padrão é **guardar tudo**, e atualizar o painel não apaga nada. Em *Tempo de guarda* dá para escolher de 90 dias a 5 anos (pela API, de 30 a 3650 dias).

**Antes de escolher um prazo**
- Apagar não tem volta. Se já houver registros mais antigos que o prazo, a tela diz quantos saem e pede confirmação. Se precisar deles, exporte antes.
- Depois de salvo, a limpeza roda sozinha de hora em hora. A troca de prazo (`auditoria.prazo`) e cada limpeza (`auditoria.limpeza`) ficam registradas.
- Os backups do painel feitos antes da limpeza continuam com os registros antigos, até eles mesmos expirarem.

**Limite:** quem tem acesso direto ao arquivo do banco no servidor consegue alterar os registros. Para uma prova independente, exporte com frequência e guarde a cópia fora do servidor.

| API (administrador) | O que faz |
|---|---|
| `GET /api/audit?q=&user=&area=&since=&until=&before=` | uma página; `since` e `until` em segundos (epoch), `before` é o `id` do último recebido |
| `GET /api/audit/export?format=csv` ou `json` | exporta com os mesmos filtros; `tz` é o fuso em minutos |
| `GET /api/audit/retention?days=365` | quantos registros sairiam agora |
| `PUT /api/audit/retention` com `{"days": 365, "confirm": true}` | muda o prazo; `0` guarda tudo |

**Código:** `panel/auditlog.py` e `ui/src/views/audit.ts`. **Testes:** `tests/panel/test_auditlog.py` e `tests/ui/test_smoke.py`.

---

## 35. Busca rápida (Ctrl+K)
**Ctrl+K** (**⌘K** no Mac) ou **/** abre a busca no centro de qualquer tela. O botão **Buscar**, no topo do menu lateral, e o campo do **Menu** no celular abrem a mesma janela.

- **O que encontra:** telas, abas e ajustes, aplicações e cada aba delas, containers, bancos, servidores, organizações, pessoas, nomes de variáveis, os 200 pipelines mais novos (número, commit, autor), modelos do Ansible, cofres, programas instalados e os do catálogo.
- **Como digitar:** sem acento, só um pedaço do nome ou várias palavras em qualquer ordem: `logs da loja`, `smtp`, `tema claro`. Se nada combinar, a busca aceita uma letra errada por palavra.
- **Teclado:** setas escolhem, **Enter** abre, **Tab** completa o nome, **Ctrl+Enter** abre em outra aba (quando o resultado é uma página) e **Esc** fecha.
- **Campo vazio:** mostra os últimos lugares escolhidos na busca e, dentro de uma aplicação, os atalhos dela.
- **Ações:** *Publicar* e *Reiniciar* sempre pedem confirmação.

**Segurança:** cada pessoa só encontra o que o papel e a organização dela já permitem abrir. De variáveis aparece só o nome, nunca o valor. Os recentes ficam no navegador, só com o código do item.

**Limites:** com um formulário aberto o atalho não faz nada, para não perder o que foi digitado; dentro do terminal web, Ctrl+K é do próprio terminal. O texto dos logs e da auditoria não entra na busca.

**Código:** `panel/search.py`, `ui/src/core/palette.ts` e `ui/src/views/search.ts`. **Testes:** `tests/panel/test_search.py` e `tests/ui/test_smoke.py`.

---

## 36. Rede: portas, redes entre containers, domínios e ajustes
37. Integrações: as contas de fora em um lugar só
Fica em *Infraestrutura, Rede*. Todos da equipe veem; só administradores mudam. Atualizar o painel não altera nenhuma rede, porta ou container.

| Aba | O que mostra | O que dá para fazer |
|---|---|---|
| Portas | cada porta em uso, quem usa e se outros aparelhos alcançam; portas em disputa aparecem no topo | liberar ou fechar um serviço do catálogo, trocar a porta dele, marcar uma porta como esperada |
| Redes | as redes do Docker, com a explicação de cada uma | criar, remover, ligar e desligar containers |
| Domínios | cada endereço, o que ele abre e se está funcionando | ligar o proxy, dar, trocar, verificar ou remover o domínio de uma aplicação ou de um serviço do catálogo |
| Ajustes | as faixas de onde saem as portas novas | mudar as faixas e reservar portas que o painel não deve usar |

A aba *Domínios* também guarda o **endereço do painel**, usado nos links de e-mails e avisos, nos webhooks e no login com o Google. Antes ele aparecia em duas telas.

**O que o painel cuida sozinho:** não dá para remover nem mexer na rede comum, nas de organização e nas de aplicação. Também não dá para remover uma rede com alguém dentro, mesmo desligado.

**Avisos antes de mudar**
- Desligar um container procura, nas variáveis de todos, quem usa quem só por aquela rede. Também avisa se ele ficaria sem rede ou sem internet.
- Ligar pode furar a separação entre organizações: o painel pergunta antes, e a rede fica marcada.
- Uma porta já ocupada é recusada com o nome de quem está usando.

**Depois de um deploy:** a ligação feita em uma aplicação, banco ou serviço do painel fica guardada, e o container novo entra de novo na rede. Se a rede criada aqui for apagada pelo terminal, ela é recriada.

**Limites**
- Só este computador: redes e portas de servidores remotos e do Kubernetes não aparecem.
- O aviso só enxerga endereços em variáveis, não os escritos no código ou em arquivos.
- "Aberta para a rede" diz que a porta aceita outros aparelhos. Se a internet chega até ela depende do roteador e do firewall. O ufw não bloqueia portas publicadas pelo Docker.
- O Linux só mostra ao painel o nome dos programas do mesmo usuário; dos outros, a tela dá um palpite pela porta.
- Ligar a mais uma rede não interrompe as portas no Docker 28 ou mais novo. Nas versões anteriores, e ao desligar um container da rede principal dele, há uma oscilação de menos de um segundo.

**Testado com Docker real** (29.10): atualização a partir de dados da versão anterior sem recriar containers, ligar e desligar com pedidos em andamento, comunicação pelo nome, deploy novo mantendo a rede, porta em disputa, troca de porta de um serviço e do proxy, e domínios `.localhost` com HTTPS. Falta testar com um domínio público.

**Código:** `panel/networks.py`, `panel/ports.py`, `panel/enginenet.py` e `ui/src/views/network/`. **Testes:** `tests/panel/test_networks.py`.

---

## 37. Integrações: as contas de fora em um lugar só

Fica em *Administração, Integrações*. A primeira aba lista todas as contas com a situação de cada uma; as outras são onde se conecta.

| Aba | O que guarda | Antes ficava em |
|---|---|---|
| GitHub e GitLab | tokens, GitLab próprio e o CI de cada aplicação | menu Projetos |
| Docker Hub e registries | login do Docker Hub, espelhos, registries privados, onde guardar as versões e o cache de build | Configurações e Regras de segurança |
| Canais de aviso | Slack, Teams, Discord, WhatsApp, Telegram e e-mail | Configurações |
| Assistente de IA | chave e modelo de cada provedor | Configurações |
| Grafana e Prometheus | os endereços que o painel consulta | Configurações |

Outros ajustes também foram para perto do que mudam:

- **Cópia do backup fora do servidor:** em *Backups, Ajustes*.
- **Limites de CPU, memória e disco:** em *Configurações, Avisos*, junto do que avisar.
- **Endereço do painel:** em *Rede, Domínios*.

Os endereços antigos (`#/github`, `#/settings/ia`, `#/settings/plataforma` e `#/devsecops/registries`) levam à aba nova. Quem não administra vê só *GitHub e GitLab* e *Grafana e Prometheus*, sem as credenciais.

**Código:** `ui/src/views/integrations.ts` e a pasta `ui/src/views/integrations/`; os endereços que mudaram estão em `MOVED`, em `core/router.ts`. **Testes:** `tests/panel/test_places.py` e `tests/ui/test_smoke.py`.

---

## 38. Ambientes: testar antes e promover a mesma versão para a produção

Fica na aplicação, aba *Ambientes*. As prévias de Pull Request, que antes eram uma aba separada, agora ficam na mesma aba.

**Como funciona.** O ambiente de teste é uma cópia da aplicação, com endereço, variáveis, banco e volumes próprios. Enquanto ele existe:

1. Cada push publica **no teste**. A produção não muda.
2. A aba mostra as duas versões lado a lado, os commits que vão para a produção e as variáveis que só existem em um dos lados.
3. *Promover para a produção* leva **a mesma imagem**, sem construir de novo. O que passou no teste é exatamente o que entra no ar.

**O que é conferido antes de promover**

| Conferência | Impede? |
|---|---|
| O teste está no ar e respondendo | sim |
| A imagem testada ainda está no computador | sim |
| Nenhum pipeline em andamento na produção e servidores no ar | sim |
| Testes e segurança passaram | avisa |
| A produção tem as variáveis que o teste usa | avisa |
| O comando de release vai mexer em um banco sem backup | avisa e já marca o backup |

Depois disso valem as regras da produção: registry, CI, aprovação, backup, release, candidata, canário ou blue-green e a volta automática se algo falhar. A promoção aparece em *Publicações* com a etapa *Versão do teste*, e dá para voltar dela como de qualquer versão.

**Regras**

- *Só publicar em produção o que passou pelo teste* vem ligada. Com ela, publicar direto na produção é recusado, e só um administrador pode fazer isso, pelo menu *Ações*, numa urgência. Desligar a regra também é só do administrador.
- O teste usa sempre o pipeline da produção: os ajustes são copiados antes de cada publicação. Só branch, endereço, memória e CPU são dele. Aprovação, backup e troca gradual não valem no teste.
- As exceções de segurança da aplicação também valem na cópia.
- Com uma branch para cada ambiente (por exemplo, `develop` no teste) e a regra desligada, cada um segue a própria branch.
- Variáveis que apontam para um banco não são copiadas. As outras são, inclusive chaves de pagamento e de e-mail: troque pelas de teste do provedor.
- Remover o teste apaga a cópia e o container do banco dela, e a produção volta a receber os pushes, sem publicar nada na hora.

**Não vale para** tarefas agendadas (a cópia faria o trabalho duas vezes), Docker Compose (cada serviço tem a própria imagem) e aplicativos do catálogo. Nesses casos, use *Validar sem publicar*, na aba *Versões*.

**Limites:** o teste roda sempre neste computador, mesmo quando a produção está em outro servidor ou no Kubernetes.

**Testado com Docker real:** criar o teste, push que publica só nele, promoção em 4 segundos com a mesma imagem nos dois, recusa da publicação direto, volta de versão, nova promoção e remoção. Os servidores remotos e o Kubernetes foram conferidos só com simulação.

**Código:** `panel/environments.py`, `panel/pipelinepromote.py` e `ui/src/views/app/environments.ts`. **Testes:** `tests/panel/test_environments.py`.

---

## 39. Busca nos logs de todas as aplicações

Fica em *Monitoramento*, aba *Logs*. Serve para quando algo deu errado e não se sabe em qual aplicação: a mesma busca olha todas de uma vez. Na aba *Logs* de uma aplicação, o botão *Buscar* abre a mesma tela já com ela escolhida.

**Como procurar**

- Escreva uma ou mais palavras: a linha precisa ter todas. Entre aspas vale a frase exata. Acento e maiúscula não fazem diferença.
- Escolha o período (de 15 minutos a 7 dias) e onde procurar: todas as aplicações, só uma, bancos e serviços, ou tudo.
- *Só linhas de erro* mostra linhas com palavras como error, exception, fatal e falhou. Funciona também sem escrever nada.
- *Em volta* mostra as 15 linhas antes e as 15 depois. *Baixar* salva o que apareceu.

A tela mostra as 500 linhas mais novas e quantas foram encontradas em cada lugar. Se um log não pôde ser lido, ela diz qual e por quê, em vez de fingir que não havia nada.

**A versão anterior também entra.** O Docker apaga o log junto com o container, então quem publicasse uma correção perdia o log do erro. Agora, antes de trocar ou reiniciar, o painel guarda as últimas 5.000 linhas em `data/logs/apps/`, compactadas, por 7 dias. Saem junto com a aplicação.

**Quem vê:** desenvolvedores e administradores da equipe. Log de serviço do catálogo é só para administradores, como na tela dele. Pessoas de organizações clientes continuam vendo só o log das próprias aplicações.

**Limite de tamanho no disco.** Por padrão, o Docker guarda o log inteiro para sempre, e um container que escreve muito enche o disco. Os containers criados pelo painel agora guardam no máximo 3 arquivos de 20 MB. Vale a partir da próxima publicação ou reinício de cada um; no Docker Compose, os serviços são recriados uma vez na próxima publicação. Para mudar o tamanho, use a variável `PANEL_LOG_MAX` (por exemplo, `50m`); vazia, vale o que estiver no `daemon.json`.

**Consumo.** Nada é indexado nem fica rodando: a busca lê os logs na hora, em paralelo, por até 15 segundos por container. Medido com Docker real: 500 mil linhas em 1,5 segundo, com o painel em 54 MB de memória.

**Testado com Docker real:** busca em duas aplicações e em um PostgreSQL, versão anterior depois de uma publicação e de um reinício, limite de tamanho e remoção. Servidores remotos e Kubernetes foram conferidos só com simulação; no Kubernetes, a versão anterior não é guardada.

**Código:** `panel/logsearch.py`, `panel/enginelogs.py` e `ui/src/views/monitoring/logs.ts`. **Testes:** `tests/panel/test_logsearch.py`.

---

## 40. Página da aplicação: o que fica em cada aba

A página abre no *Resumo*, que responde o que se quer saber primeiro sem procurar em outras abas: se está no ar, em que endereço, qual versão, quanto consome e o que falta resolver. As abas parecidas ficaram juntas, e nenhuma função saiu.

| Aba | O que tem |
|---|---|
| *Resumo* | Situação, versão no ar, processador, memória, tempo no ar em 24 h, endereço com botão de copiar, bancos com a data do último backup, últimas publicações e curvas de 6 horas. O que precisa de atenção aparece em cima, com o motivo e o próximo passo. Em tarefa agendada, mostra a próxima execução e o resultado da última |
| *Publicações* | Todas as publicações, etapa por etapa |
| *Versões* | *Publicadas*: voltar para uma versão. *Commits*: a linha do tempo do repositório, com autores e mudanças. A lista de commits que ficava embaixo das versões e o antigo *Histórico* viraram uma só: cada commit mostra se está no ar, se já foi publicado, se foi junto com outro ou se nunca foi, e o menu dele publica, valida ou volta |
| *Serviços* / *Execuções* | Só em Docker Compose / tarefas agendadas |
| *Testes* | Os testes da aplicação, com os resultados (capítulo 43) |
| *Logs* e *Métricas* | Como antes |
| *Variáveis e bancos* | As duas abas, lado a lado |
| *Ambientes* | *Teste e produção* e *Prévias de Pull Request* |
| *Configurar* | *Pipeline*, *Tipo e estratégia* e *Geral* |

O *Terminal* foi para o menu *Ações*, porque é usado de vez em quando e só por administradores. Os endereços de todas as abas continuam os mesmos: favoritos e links antigos funcionam.

Pessoas de organizações clientes veem o mesmo Resumo, sem os bancos, as abas que já viam e os resultados dos testes (47.12).

A aba *Versões* também ficou mais rápida: antes, cada abertura baixava as novidades do repositório antes de mostrar a lista. Agora só *Commits* procura novidades, sem segurar a tela.

**Código:** `ui/src/views/app/sections.ts` (a lista das abas), `summary.ts` e `app_summary` em `panel/insights.py`. **Testes:** `tests/panel/test_appsummary.py`.

---

## 41. Regras obrigatórias: o que nenhuma aplicação muda sozinha

A Pipeline padrão era um ponto de partida: qualquer pessoa da equipe podia trocar um ajuste na própria aplicação, até desligar a aprovação. Agora cada ajuste de *Projetos → Pipeline padrão* tem um cadeado. Só administradores mudam.

| Cadeado | O que acontece |
|---|---|
| *Opcional* | Como antes: a aplicação pode seguir o padrão ou ter o próprio valor |
| *Obrigatório* | O valor é igual em todas as aplicações. Nelas o campo aparece travado, com o aviso, e a mudança é recusada também pela API, até para administradores: muda-se na Pipeline padrão |
| *Sempre desligado* | O mesmo, quando a opção está desligada: ninguém liga em uma aplicação só |

- **Alcance:** vale também para quem não seguia o padrão. Antes de salvar, a tela mostra o que muda em cada aplicação. Prévias de Pull Request e aplicativos do catálogo ficam de fora; o ambiente de teste segue as regras da produção, porque é nele que a versão é construída.
- **O código não escapa:** o que o `opsteira.toml` ou o código cadastrado disser sobre um ajuste obrigatório é ignorado na publicação, e o log da etapa *Código* diz o que foi ignorado. O resto do arquivo continua valendo.
- **Testes:** obrigatório quer dizer ter testes, não ter os mesmos. Cada aplicação pode usar os próprios, no comando da pipeline ou na aba *Testes* (capítulo 43); sem eles, usa os do padrão. Se não houver nenhum dos dois, a publicação para na etapa *Testes*, com a explicação. A tela avisa antes quais aplicações estão nessa situação.
- **Etapas extras:** todas rodam as do padrão, e só elas.
- **Destravar** não muda valor nenhum: cada aplicação volta a poder escolher.
- **Não tem cadeado:** o comando de release, que depende de cada aplicação. E não há exceção para uma aplicação só: se uma precisa ser diferente, o ajuste fica opcional.

No código da Pipeline padrão, as regras ficam em uma seção própria:

```toml
[rules]
locked = ["deploy.approval", "security.trivy", "test"]
```

Nomes aceitos: `deploy.auto`, `test`, `stage`, `security.trivy`, `security.trivy_block`, `deploy.require_ci`, `deploy.approval`, `deploy.backup`, `deploy.strategy`, `resources.memory` e `resources.cpus`.

**Código:** `locks_for` e `split_locked` em `panel/pipedefaults.py`. **Testes:** `tests/panel/test_pipelocks.py`.

---

## 42. Editor de código e playbooks escritos no painel

Os campos de código ganharam um editor no estilo do VS Code: cores, linhas numeradas, partes que recolhem, busca e troca, várias posições de cursor, desfazer, sugestões em português e o erro marcado na linha.

| Onde | O que o editor sabe |
|---|---|
| *Pipeline padrão → Código* e *Configurar → Pipeline* da aplicação | Sugere seções, chaves e valores aceitos, com o que cada um faz |
| *Automação → Ansible → Playbooks* | Sugere os módulos mais usados e confere a escrita enquanto você digita |
| *Segurança → Regras → Perfis seccomp* | Cores e busca em JSON |

Atalhos: Ctrl+F busca, Ctrl+espaço sugere, Ctrl+S salva, Ctrl+Z desfaz, Tab recua, Esc e depois Tab sai do campo (para quem usa só o teclado). *Tela cheia* aumenta o editor.

**Escrever um playbook.** *Escrever playbook* abre um arquivo com um exemplo que já funciona, e *Inserir exemplo* traz outros. Dá para ter vários arquivos, com pastas (`roles/web/tasks/main.yml`, `templates/site.j2`). *Salvar e escolher servidores* leva para *Executar* no modo que só mostra o que mudaria. O texto fica no banco do painel, dentro do backup dele. Só administradores escrevem; desenvolvedores leem, e as regras de segurança são as mesmas dos repositórios: os segredos da Opsteira não são entregues.

- O que é digitado e não é salvo continua lá se você trocar de tela, com o aviso *Não salvo*, até recarregar a página.
- Arquivo com erro de escrita não é salvo. A conferência da tela pega os erros mais comuns (recuo, tabulação, `{{ }}` sem aspas, falta de `hosts`); a completa é o modo *Sintaxe*, em *Executar*, feita pelo próprio Ansible.
- Os playbooks de um repositório Git abrem só para leitura, no commit que está em uso.
- **Limites:** 200 arquivos de até 200 KB. Não há histórico de versões do que é escrito aqui; para isso, use um repositório Git.

**Peso.** O editor (CodeMirror 6, licença MIT) baixa 0,14 MB, uma vez, só quando um campo de código aparece. Nada roda no servidor. O VS Code completo pesa 554 MB de memória por pessoa; quem quiser pode instalar pelo Catálogo, com o nome code-server. Se o editor não carregar, o campo vira uma caixa de texto comum com as mesmas funções.

Para mudar o editor ou atualizar a versão: edite `scripts/editor/` e rode `scripts/build-editor.sh` (precisa do Node só nessa hora; o arquivo pronto fica no repositório).

**Código:** `ui/src/core/editor.ts`, `scripts/editor/editor.js`, `ui/src/views/app/toml-words.ts`, `ui/src/views/ansible/files.ts` e `panel/ansiblefiles.py`. **Testes:** `tests/panel/test_ansiblefiles.py` e `tests/ui/test_smoke.py`.

## 43. Testes de cada aplicação: do repositório, de outro repositório ou prontos

Na página da aplicação, a aba **Testes** guarda quantos testes você quiser (até 50). Cada um tem o próprio resultado, com os casos, o tempo, o log e os últimos resultados em quadrados verdes e vermelhos.

| De onde vem | Como cadastrar |
|---|---|
| Do repositório da aplicação | *Novo teste* mostra o que o código já tem: npm, Vitest, `node --test`, pytest, Django, Maven, Gradle, Go, PHPUnit, RSpec, Rust, .NET, Playwright e Cypress. Clique e confira o comando |
| De outro repositório | Informe o endereço (e um token, se for privado) e clique em *Procurar testes*. O código da aplicação vai junto, na pasta `/app` |
| Prontos da Opsteira | *Páginas abrem*, *Tempo de resposta*, *Links quebrados*, *Várias pessoas ao mesmo tempo*, *HTTPS válido* e *Abrir no navegador* (Chromium). Só preencher |

**Testes desligados.** Os testes que já estão no código só rodam na publicação depois de ligados aqui, mesmo que rodem no GitHub ou no GitLab. Enquanto nenhum estiver cadastrado, a etapa *Testes* da Visão geral mostra *desligados*, e o botão *Ligar os testes* cadastra todos e já roda na versão no ar. Eles só avisam se falharem; para barrar a publicação, edite o teste. Os que abrem a aplicação (Playwright, Cypress) ficam de fora do botão, porque podem criar dados. Código: `panel/idletests.py`.

**Quando rodar**

- **Antes de publicar:** os que só precisam do código rodam antes do build; os que abrem a aplicação rodam contra a candidata, que ninguém acessa ainda. Se falhar, a versão nova não vai ao ar.
- **Depois de publicar:** rodam com a versão nova no ar, na etapa *Testes depois de publicar*. Se falhar, a versão anterior volta sozinha.
- **Em um horário**, ou a qualquer hora pelo botão *Rodar*. Falha no horário marcado vira aviso e se resolve quando o teste passa de novo.
- Cada teste **barra** ou **só avisa**.

**O que cada teste recebe**

- Um container só dele, descartado no fim, com uma cópia do código (sem o histórico do Git). Nenhuma pasta do computador entra no container.
- Limites: 1 GB de memória e 15 minutos (dá para mudar), um núcleo, sem privilégios, numa rede em que um teste não alcança o outro nem as aplicações. Dois testes rodam ao mesmo tempo; os outros esperam.
- Nenhuma variável da aplicação, a não ser as que você marcar. Os valores marcados aparecem como `***` no log.
- As variáveis `CI`, `COMMIT_SHA`, `REPORT_DIR` e, se o teste abre a aplicação, `TEST_URL` (ex.: `http://aplicacao:3000`). Teste de outro repositório recebe também `APP_DIR`.

**Resultado caso a caso.** Grave um relatório JUnit em `$REPORT_DIR`. Maven, Gradle e jest-junit já gravam sozinhos nas pastas de costume, e o painel lê direto do log o `go test -v`, o `cargo test`, o `unittest -v` e o TAP. Sem nada disso, vale o código de saída do comando.

**Com ambiente de teste** (capítulo 38), os testes escritos pela equipe que abrem a aplicação rodam nele, nunca na produção, e um teste que barra e falhou segura a promoção. Os prontos só leem páginas, por isso também conferem a produção quando você clica ou no horário marcado. Uma versão promovida não repete os testes de *Depois de publicar*, porque já passou por eles.

**Obrigatório.** O administrador pode marcar um teste como obrigatório: só ele muda, desliga ou remove. A regra *Testes* da Pipeline padrão (capítulo 41) aceita o comando da pipeline ou um teste desta aba que barre antes de publicar.

**Limites**

- O teste alcança a internet, para baixar dependências, e portanto também as portas que o computador da Opsteira deixa abertas para a rede. Não cadastre teste de quem você não confia.
- Docker Compose só tem uma cópia no ar por vez: teste que abre a aplicação roda só depois de publicar. Worker e tarefa agendada só aceitam testes de código. Aplicativos do Catálogo não têm a aba.
- Num cluster Kubernetes, o teste chega pelo domínio da aplicação. Sem domínio, ele fica como *não se aplica*.
- *Abrir no navegador* baixa uma imagem de cerca de 1 GB na primeira vez.
- Submódulos do Git não entram na cópia. O painel guarda os últimos 30 resultados de cada teste.

As etapas extras da pipeline (`[[stage]]`) continuam trabalhando na pasta da publicação, porque podem criar arquivos que o build usa, e também passaram a rodar sem privilégios, com limite de memória e fora da rede das aplicações. O token do repositório não fica mais guardado na cópia do código.

**Código:** `panel/apptests.py` (cadastro, execução e agenda), `panel/enginetests.py` (o container isolado), `panel/testkinds.py` (prontos), `panel/testdetect.py` (achar no repositório), `panel/testreport.py` (casos), `panel/pipelinetests.py` (pipeline) e `ui/src/views/app/tests.ts` e `test-form.js`. **Testes:** `tests/panel/test_apptests.py` e `tests/ui/test_smoke.py`.

## 44. Horário para publicar e a fila

Escolha os dias e as horas em que uma versão nova pode ir ao ar. Fora deles, o commit que chega espera na fila, e quando o horário abre sai **só o mais recente**.

| Onde | O que muda |
|---|---|
| *Pipeline padrão → Código* | O horário de todas as aplicações que seguem o padrão. Com o cadeado, nenhuma muda sozinha |
| *Configurar → Pipeline* da aplicação | O horário só dela |

Dá para ter até 7 horários (por exemplo, segunda a sexta de 08:00 a 18:00 e sábado de 09:00 a 12:00). Um horário que termina antes de começar, como sexta de 22:00 a 02:00, atravessa a meia-noite.

**Quem espera**

- O commit novo, visto pelo painel ou pelo webhook, espera sozinho.
- Quem clica em publicar, publica um commit escolhido ou promove a versão do teste recebe a pergunta: deixar na fila ou publicar agora mesmo. Publicar fora do horário fica na Auditoria. Se o horário for regra obrigatória, só um administrador passa por cima.
- A página da aplicação mostra a versão que espera, quando ela sai e os botões *Publicar agora* e *Tirar da fila*. Na lista de aplicações aparece *versão na fila*.

**Quem não espera:** a primeira publicação, o ambiente de teste, as prévias de Pull Request, voltar uma versão, mudar réplicas, reiniciar e a validação sem publicar. Um pipeline que começou dentro do horário termina, mesmo que o horário feche no meio; a aprovação de um administrador também vale a qualquer hora.

**A fila serve também para o commit que chega durante uma publicação.** Antes ele era ignorado até o commit seguinte; agora espera e sai quando a publicação em andamento terminar. Há uma posição por aplicação, e ela continua lá se o painel reiniciar. Uma promoção na fila só sai se o teste ainda estiver na mesma versão; se não sair, chega um aviso.

**Fuso.** Ao lado de cada campo de horário aparece que horas são no relógio da Opsteira, e o administrador muda o fuso ali. Vale também para as tarefas agendadas, os testes e o Ansible.

**No código da Pipeline padrão:** `window = "seg-sex 08:00-18:00; sab 09:00-12:00"`, em `[deploy]`. O arquivo do repositório não define o horário, porque ele é conferido antes de o código ser baixado.

**Pela linha de comando:** `tb deploy <app> --fila` ou `--agora`. **Pela API:** `POST /api/apps/{id}/deploy` com `{"queue": true}` ou `{"now": true}`; sem nenhum dos dois, fora do horário a resposta é 409 com a próxima abertura.

**Código:** `panel/publishwindow.py` (o horário), `panel/deployqueue.py` (a fila), `ui/src/views/app/window-field.ts`, `ui/src/views/app/publish.ts` e `ui/src/core/clock.ts`. **Testes:** `tests/panel/test_publishwindow.py` e `tests/ui/test_smoke.py`.

## 45. Duplicar uma aplicação e etiquetas

**Duplicar** fica no menu de cada aplicação (na lista e em *Ações*, na página dela) e na busca do Ctrl+K. Serve para a aplicação parecida com outra: a do próximo cliente, a de outra branch ou a de outra pasta do mesmo repositório.

| Vai junto | Não vai |
|---|---|
| Tipo, porta, health check, réplicas, servidores, memória e CPU | Domínio (cada endereço é de uma aplicação só) |
| Pipeline inteira: ajustes, código, etapas extras, estratégia, horário para publicar e o que segue o padrão | Versões publicadas, logs, métricas e a chave do webhook |
| Variáveis próprias, com os segredos, e os grupos vinculados | Variáveis que apontam para um banco da original |
| Testes da aba *Testes* | Resultados dos testes |
| Volumes, como pastas vazias | Os arquivos deles |
| Etiquetas, organização e regras de segurança | Redes extras ligadas na tela Rede |

Na janela dá para trocar o repositório, a branch e a pasta, desligar o que não interessa, criar bancos novos e vazios do mesmo tipo (ligados na mesma variável) e publicar em seguida. O token do Git só acompanha a cópia quando o repositório é do mesmo servidor (por exemplo, os dois no github.com). Depois de criada, a cópia muda sozinha.

Aplicativos do Catálogo, ambientes de teste e prévias não são duplicados: instale outro pelo Catálogo, ou duplique a aplicação de origem. Quem é de uma organização cliente continua cadastrando pelo guia.

**Etiquetas** agrupam a lista de aplicações. *Mais ações → Etiquetas* marca as que já existem ou cria outra, até 8 por aplicação e 30 letras cada. Com etiquetas em uso, a lista ganha o filtro *Todas as etiquetas*, e a busca (na lista e no Ctrl+K) também procura por elas. "Loja" e "loja" são a mesma etiqueta: vale a grafia da primeira. O ambiente de teste mostra as etiquetas da produção, e elas vão no arquivo de exportação.

**Código:** `panel/duplicate.py` e `ui/src/views/app/duplicate.ts`. **Testes:** `tests/panel/test_duplicate.py` e `tests/ui/test_smoke.py`.

## 46. Mudança de nome: o que continua igual em quem já usa

O projeto já teve outros nomes e hoje é só **Opsteira**. Quem instala agora não encontra um nome antigo em lugar nenhum. Quem já tinha instalado atualiza como sempre (*Diagnóstico → Atualização do painel*) e não precisa fazer nada: nenhum dado, senha, endereço ou aplicação muda.

**O que continua com o nome da época numa instalação que já existia,** porque trocar exigiria parar tudo ou mudar dados de lugar:

| Continua | Por quê |
|---|---|
| A rede do Docker das aplicações e dos bancos | O Docker não renomeia uma rede, e é por ela que a aplicação encontra o banco |
| As pastas de bancos e serviços que já estão no disco | Os dados ficam onde estão; o que for instalado depois vai para a pasta `opsteira/` do mesmo local |
| O namespace e os rótulos nos clusters já cadastrados | O Kubernetes não deixa trocar o seletor de um Deployment; cluster cadastrado depois já usa o nome novo |
| A pasta do projeto, a de configuração na sua conta e o serviço do systemd | O `./scripts/opsteira.sh` reconhece todos; veja o nome com `systemctl list-units '*-panel*'` |
| Usuário, pastas e serviço de um servidor preparado pelo Ansible | O playbook percebe que o servidor é anterior e continua com os nomes de lá, sem criar um segundo painel |
| Usuário do registry próprio e prefixo dos recursos do OpenTofu, se já estavam em uso | Trocar derrubaria os logins feitos e recriaria os servidores |

**O que aceita o nome novo e os antigos:** o arquivo de configuração no repositório (vale o `opsteira.toml`; um antigo só é lido quando ele não existe, e o log da etapa *Código* lembra de renomear), o arquivo de exportação de aplicações, os rótulos de containers e redes, o comentário que ignora um achado de segurança (`opsteira-ignore`), as variáveis do instalador e o login da CLI `tb`.

**O que muda e pode pedir uma ação sua:**

- **Terminal:** o comando agora é `./scripts/opsteira.sh`. O anterior continua funcionando e chama o novo.
- **GitHub e GitLab:** o status publicado no commit passou a se chamar `opsteira/deploy`. Se uma regra de proteção da branch exige o status antigo, troque o nome nela.
- **Grafana:** os três painéis mudaram de endereço e leem as métricas `opsteira_*`, então os gráficos deles recomeçam no dia da atualização. O Prometheus que ainda não releu a configuração continua recebendo também os nomes antigos, e nenhum aviso para. Para ele usar só os novos, rode `./scripts/opsteira.sh up`.
- **Consultas próprias:** quem escreveu consultas ou alertas com as métricas antigas deve trocar o começo do nome por `opsteira_`.
- **Laboratório Kubernetes:** o cluster criado antes continua com o nome dele; para apagar, `K8S_LAB_NAME=<nome> scripts/k8s-lab.sh down` (`kind get clusters` mostra o nome).

**Código:** `panel/legacy.py` é o único arquivo do painel que conhece os nomes antigos; fora dele, só os scripts de instalar e desinstalar, a CLI `tb` e algumas tarefas do Ansible, todos para reconhecer uma instalação anterior. **Testes:** `tests/panel/test_legacy.py`, que também recusa um nome antigo em qualquer outro arquivo do repositório.

---

## 47. Revisão de 26/12: o que mudou

Atualização que volta sozinha: cap. 26.3. Versões do monitoramento: cap. 8.

### 47.1 Aviso antes de sair sem salvar

- Quem muda um campo e troca de tela, usa o botão voltar do navegador ou fecha a aba recebe a pergunta **"Sair sem salvar?"**. *Continuar aqui* mantém tudo como estava.
- Voltar o campo ao valor de antes, salvar ou apagar o próprio item não pergunta. Buscas e filtros também não.
- A atualização automática da tela não apaga mais o que está sendo preenchido.
- O Ansible continua guardando o rascunho ao trocar de tela; ali só fechar a aba pergunta.
- **Para quem desenvolve** (`core/unsaved.ts`): todo `btn('Salvar…')` já liga a proteção nos campos ao redor. Se o botão tem outro nome, passe `{ 'data-save': true }`. O que não é um campo comum (lista que perde uma linha, por exemplo) chama `edited(elemento)`. Tela que guarda o próprio rascunho usa `data-free` e `keepsDraft()`.

### 47.2 Diagrama em telas de notebook

O desenho com as três colunas aparece inteiro em qualquer largura. Quando não há espaço para o Resumo ao lado (telas de até cerca de 1440 px com o menu aberto), ele desce para baixo do desenho.

### 47.3 O número das notificações

- O número do menu conta só o que ainda pede alguém. O aviso sai da conta quando o assunto se resolve: aprovação decidida, alerta que passou, publicação ou backup seguinte que deu certo, aplicação removida.
- O aviso continua na lista, com a marca **resolvido**, e volta a contar se o problema voltar.
- **Para quem desenvolve:** `notifier.send(..., about="backup:…")` diz do que o aviso trata, e `notifier.settled("backup:…")` o tira da conta.

### 47.4 Avisos pelo Telegram

Em *Integrações, Canais de aviso, Telegram*. Funciona como o WhatsApp, o e-mail e o Slack: recebe os avisos escolhidos em *Configurações, Avisos*, tem o próprio salvar e o próprio teste. É grátis.

1. No Telegram, abra o **@BotFather**, envie `/newbot`, escolha o nome e copie o token.
2. Cole o token na Opsteira e salve. O painel confere o token na hora e mostra o nome do bot.
3. Quem vai receber abre o bot e toca em **Iniciar**. Em um **grupo**, coloque o bot nele e envie `/start`. Em um **canal**, coloque o bot como administrador e publique uma mensagem.
4. Clique em **Procurar conversas**, escolha quem recebe e envie um teste.

- O Telegram não deixa um bot começar a conversa: sem o passo 3, a mensagem não chega. A procura mostra só quem escreveu nas últimas 24 horas; quem já está na lista continua recebendo.
- *Aprovar* e *Voltar versão* chegam como botões e abrem a confirmação no painel, com login. Se o endereço do painel for `localhost`, o Telegram recusa o botão e o link vai escrito na mensagem.
- Use um bot só para a Opsteira. Um bot que já responde por outro programa não mostra as conversas; nesse caso, informe o número da conversa à mão.
- Quando uma pessoa bloqueia o bot, as outras continuam recebendo e a tela diz quem falhou.
- O token fica cifrado no banco e nunca volta para a tela.
- **Para quem desenvolve:** `panel/telegram.py` fala com a Bot API; `panel/notifyconfig.py` guarda; a tela é `views/integrations/telegram.ts`.

### 47.5 Cópia dos backups fora do servidor

Em *Backups, Cópia fora deste servidor*. Antes, só o backup do próprio painel podia ir para outra pasta. Agora vão **todos**: bancos, volumes, serviços, cofre e painel.

| Lugar | O que precisa |
|---|---|
| **Nuvem (S3)** | AWS S3, Cloudflare R2, Backblaze B2, MinIO ou outro que fale S3: endereço, região, bucket e um par de chaves |
| **Outro servidor** | Um servidor já cadastrado em *Infraestrutura, Servidores*. Usa a mesma chave SSH |
| **Pasta** | Um disco externo ou de rede já montado |

- **Sai cifrado.** Os arquivos são fechados neste servidor (AES-256-GCM) com a *senha da cópia*. Quem guarda não consegue ler. O botão **Gerar** cria uma senha forte.
- **Folha de recuperação:** um texto com o endereço, as chaves e a senha. Guarde fora do servidor. Com ela, uma máquina nova volta com um comando (cap. 30.1). Sem ela, as cópias não abrem.
- **Testa antes de salvar:** o painel grava, lê e apaga um arquivo pequeno. Se falhar, diz o motivo e não salva.
- **O que vai:** o backup mais recente de cada item, logo depois que ele termina. Os feitos sozinhos antes de uma publicação ficam só aqui. Se a rede cair, na volta sobe só o último de cada item.
- **O que fica lá:** as últimas 14 cópias de cada item (dá para mudar). Apagar um backup aqui não apaga a cópia de fora.
- **Trazer de volta:** em *Ver cópias*, o botão **Trazer** baixa o arquivo para o histórico. De lá ele é restaurado como qualquer outro.
- Se um envio falha, aparece um alerta e o painel tenta de novo sozinho, em 10 min, 30 min, 2 h e depois a cada 6 h.
- A cópia antiga (só o painel, sem cifra, em uma pasta) continua funcionando para quem já usava. A tela mostra e oferece desligar.
- Na nuvem, crie uma chave só para isto, com acesso só a este bucket. Use uma pasta diferente para cada instalação da Opsteira.
- **Para quem desenvolve:** `panel/offsite/` (`crypt.py` a cifra, `stores.py` os lugares, `kit.py` a folha e o comando). Um lugar novo precisa só de `put`, `get`, `files` e `delete`.

### 47.6 Backup dos serviços do Catálogo e teste de restauração

**Serviços do Catálogo.** Um programa instalado pelo Catálogo (Jellyfin, Valkey e outros) guarda dados em pastas. Agora elas são copiadas a cada 24 horas, e ficam as 3 últimas cópias. Tudo aparece em *Backups, O que é copiado*, e volta pelo histórico como qualquer outro backup.

- **Escolher o que copiar:** no menu do serviço, *Escolher pastas e agenda* mostra cada pasta com o tamanho. Deixe de fora filmes, músicas e fotos que já têm cópia em outro lugar.
- **Sem escolha,** ficam de fora só as pastas que o programa refaz sozinho: `cache`, `tmp`, `logs` e `transcode`.
- **Não enche o disco:** se os dados passam de 5 GB e ninguém escolheu as pastas, a cópia automática não é feita e um aviso pede a escolha. Nenhuma cópia começa se for deixar menos de 1 GB livre.
- O serviço fica parado enquanto é copiado, para o arquivo sair inteiro. Serviço desligado não é copiado.
- **Restaurar** troca só as pastas que estão na cópia. Antes, o estado atual vai para outro backup.
- Os bancos instalados pelo Catálogo continuam em *Bancos de dados* (cap. 6.2), e o cofre mantém o backup próprio (cap. 28).

**Teste de restauração.** Uma cópia só vale se ela volta. Todo mês (ou toda semana, ou nunca: *Backups, Teste de restauração*) o painel abre o último backup de cada item:

| Item | O que o teste faz |
|---|---|
| Banco | cria um banco temporário e isolado, restaura nele, conta tabelas, coleções ou chaves e apaga tudo |
| Volume e serviço | lê o arquivo até o último byte |
| Painel | abre a cópia do banco, confere a integridade e se a chave mestra abre os segredos |

- **Nada do que está no ar é tocado.** Um item por vez, e nunca durante uma publicação. O primeiro teste de um item espera um dia.
- Se a cópia fora do servidor está ligada, o arquivo testado é o de lá. Assim a senha da cópia também é conferida.
- Se um backup não volta, ou volta vazio com o banco cheio, aparece um alerta crítico com o motivo. O alerta some quando um teste passa.
- *Testar restauração*, no menu de cada item, faz o teste na hora.

**Teste feito em 26/12/2026 com Docker real:** PostgreSQL 16, MySQL 8.4, MariaDB 11, MongoDB 7 e Redis 7 restaurados no banco temporário em 2 a 9 segundos cada; um serviço com três pastas voltou com o mesmo conteúdo, donos e permissões, na mesma máquina e em um disco vazio.

- **Para quem desenvolve:** `panel/servicebackup.py`, `panel/restoretest.py` e `panel/enginecopies.py` (o que roda no Docker). Um banco novo precisa de `count_command` em `panel/dbengines.py`. Testes: `test_servicebackup.py` e `test_restoretest.py`.

### 47.7 Avisos de uso por aplicação e de HTTPS vencendo

**Uso.** Antes, só o servidor avisava de CPU, memória e disco. Agora cada aplicação avisa também:

| Aviso | Começa em | O que quer dizer |
|---|---|---|
| Memória | 90% do limite da aplicação | se chegar a 100%, o Docker encerra o container |
| CPU | 90% do limite da aplicação | os acessos começam a esperar |
| Tempo de resposta | 1.000 ms no health check | a aplicação está no ar, mas lenta |

- O aviso sai depois de **5 minutos seguidos** acima do limite, e fecha quando a média volta para baixo. Um pico não avisa.
- Com várias cópias, basta **uma** no limite. O texto diz qual.
- Os limites gerais ficam em *Configurações, Avisos, Limites dos alertas*. Uma aplicação pode ter os seus: abra ela em *Métricas* e clique em **Mudar avisos**. Vazio segue o geral; 0 desliga.
- Os outros serviços de um Docker Compose ficam de fora, porque cada um tem o próprio limite no arquivo.

**HTTPS.** O proxy renova os certificados sozinho, mas ninguém ficava sabendo quando ele não conseguia. Agora o painel lê o certificado de cada domínio duas vezes por dia.

- Avisa **14 dias** antes de vencer, e vira crítico com **3 dias** ou se o certificado já venceu ou é de outro endereço. Em certificados curtos, o prazo diminui na mesma proporção.
- *Rede, Domínios* mostra em quantos dias cada um vence.
- Vale para as aplicações, os serviços do Catálogo, os domínios do cluster e o endereço do painel. Nomes locais, como `.localhost`, ficam de fora.
- Domínio novo, ainda sem certificado, não gera alerta: use *Verificar* para ver o que falta.
- O Let's Encrypt parou de mandar e-mail de vencimento em 2025. Quem avisa agora é o painel.

Ao apagar uma aplicação, os alertas dela saem da tela na hora.

- **Para quem desenvolve:** `panel/usagealerts.py` e `panel/certwatch.py`. Testes: `test_usagealerts.py` e `test_certwatch.py`, este com um servidor TLS de verdade.

### 47.8 Aviso quando a própria Opsteira cai

Com o painel fora do ar, nenhum canal de aviso dele funciona. Por isso quem avisa precisa estar em outro lugar. Em *Configurações, Avisos, Se a própria Opsteira cair*, o painel visita um endereço de fora a cada 1, 5 ou 15 minutos. Quando as visitas param, o serviço de fora manda a mensagem.

| Serviço | Quando usar |
|---|---|
| [Healthchecks.io](https://healthchecks.io) | o mais simples: conta grátis, avisa por e-mail, Telegram, Slack e outros |
| **Uptime Kuma** (monitor do tipo *Push*) | se vocês já têm um, em **outro** computador |
| Better Stack, Cronitor e parecidos | qualquer um que dê um endereço para visitar |

1. Crie o monitor no serviço, com o mesmo intervalo do painel e uns minutos de folga, para uma atualização não virar alarme.
2. Copie o endereço que ele mostra e cole no painel. O painel faz uma visita de teste antes de salvar.
3. Escolha no serviço quem recebe o aviso.

- A visita só acontece com o painel **saudável**: banco, cofre e disco. Se um deles falha, o painel para de visitar e o aviso sai do mesmo jeito.
- O endereço vale como senha. Ele fica cifrado e não aparece na tela.
- Endereço deste mesmo computador é recusado, porque cairia junto.
- Se três visitas seguidas falham com o painel no ar, aparece um alerta aqui.
- Ao desligar, pause também o monitor no serviço de fora.
- Quem já tem um monitor que visita sites pode apontar ele para `/readyz` do painel. Dá no mesmo, mas o painel precisa ter um endereço aberto na internet.

- **Para quem desenvolve:** `panel/heartbeat.py`; testes em `test_heartbeat.py`, com um servidor HTTP de verdade.

### 47.9 Versões numeradas, com a lista do que mudou

Antes, o botão de atualizar trazia o último envio da `develop`, tivesse ele passado nos testes ou não. Agora a Opsteira tem versões com número, e a atualização instala só elas.

- *Diagnóstico, Atualização do painel* mostra a versão instalada, a próxima e **o que muda**, antes de instalar.
- Uma versão só ganha número depois que **todos** os testes passam no GitHub.
- No menu de três pontos: o que mudou em cada versão, voltar para a anterior e **Escolher o que receber**. Quem desenvolve a Opsteira pode escolher *Cada mudança, sem esperar a versão*.
- Se já há mudanças na branch, mas ainda sem número, a tela avisa e mostra o botão **Receber sem esperar a versão**, que faz essa mesma escolha.
- `./scripts/opsteira.sh update` segue a mesma escolha.
- Se o servidor já tem mudanças mais novas que a última versão, ele espera a próxima. Atualizar nunca volta o código.

**Como lançar uma versão**

1. Escreva o que mudou no `CHANGELOG.md`, no alto, com o número e a data: `## 2.2.0 (05/01/2027)`.
2. Troque o número em `panel/__init__.py`. Um teste confere se os dois combinam.
3. Envie para a `develop`. Se tudo passar, o GitHub cria a etiqueta `v2.2.0` e a página da versão sozinho.

O primeiro número muda quando algo deixa de ser compatível, o segundo quando entra função nova e o terceiro quando é só correção. O que ainda não vai sair pode ficar em `## Próxima versão`.

- **Para quem desenvolve:** `panel/releases.py`, `views/updates.ts` e o job `versao` de `panel-tests.yml`. Testes: `test_releases.py`, com repositórios git de verdade.

### 47.10 Voltar o PostgreSQL a um minuto exato

O backup agendado guarda uma foto de tempos em tempos. Se alguém apaga uma tabela às 14:32, voltar para a foto da madrugada perde o dia inteiro. Com a volta ao minuto ligada, o banco guarda também **cada mudança**, e dá para voltar às 14:31.

1. Em *Bancos de dados*, abra o menu do banco e clique em **Voltar no tempo**.
2. Escolha o prazo (3, 7, 14 ou 30 dias) e ligue. O banco reinicia uma vez e fica alguns segundos sem responder.
3. Quando precisar, escolha a data e a hora, e uma das opções:
   - **Só criar um backup desse momento:** o banco continua como está. O backup aparece em *Backups*, com o motivo *Momento escolhido*.
   - **Voltar o banco para esse momento:** pede o nome do banco, guarda o estado atual em outro backup e troca os dados.

- O momento é montado em um banco de ensaio isolado. O banco do ar continua atendendo até a troca, que leva um instante.
- Dá para voltar de novo, até para um minuto **antes** da volta. O histórico não se perde.
- A hora digitada vale no fuso da Opsteira, que aparece embaixo do campo.
- Só o **PostgreSQL** criado pelo painel tem esta opção. Os outros bancos continuam com o backup agendado.
- O histórico fica **neste servidor**, junto do banco. Se o servidor se perder, o que vale é a cópia de fora (47.5).
- Se o banco não conseguir guardar as mudanças, sai um alerta crítico. Sem espaço em disco, elas se acumulam na pasta de dados.
- Desligar apaga o histórico.

**O que mudou em toda restauração de PostgreSQL.** O backup agora entra em um banco novo, ao lado, e os nomes só são trocados quando tudo deu certo. Assim, um backup com defeito não deixa o banco pela metade, e uma tabela criada depois do backup não sobra. Durante a restauração, o banco ocupa o dobro do espaço.

- **Para quem desenvolve:** `panel/pitr.py` (regras) e `panel/enginepitr.py` (WAL, `pg_basebackup` e `recovery_target_time`). Testes: `test_pitr.py`. Conferido com PostgreSQL 16 e 17 de verdade.

### 47.11 Organização na lista de aplicações

Em *Aplicações*, a coluna **Organização** diz de quem é cada aplicação, e o filtro **Todas as organizações** mostra só as de uma delas (ou as que não têm nenhuma). A busca também encontra pelo nome da organização. A coluna e o filtro só aparecem quando alguma aplicação pertence a uma organização. Um ambiente de teste ou uma prévia aparece com a organização da aplicação original.

- **Para quem desenvolve:** `AppFacts.org` em `panel/appfacts.py`, lida de uma vez para a lista toda.

### 47.12 Testes visíveis para as organizações

Quem é de uma organização agora tem a aba **Testes** nas aplicações dela, só para acompanhar: quais testes existem, quando rodam, se passaram, cada caso com o motivo da falha e os últimos resultados.

- **O que continua só com a equipe:** cadastrar, mudar, rodar, cancelar e remover. O comando, a imagem, o repositório de testes e os nomes das variáveis nem são enviados ao navegador dessas pessoas. Um teste desligado não aparece.
- **O log do teste** segue a regra do log da aplicação: na organização, só o perfil *Desenvolvedor* lê.
- **Para quem desenvolve:** `FOR_ORGS` em `panel/apptests.py` diz o que é enviado. Um campo novo nasce escondido.

### 47.13 Testes com Docker de verdade

Os testes do painel usam um Docker imitado, que é rápido, mas aceita o que o de verdade recusaria. Agora, a cada envio para a `develop`, o GitHub também liga o painel num computador com Docker e confere:

- **Publicar:** build, versão nova, versão ruim que não vai ao ar, volta de versão, variáveis, limites, volumes, tarefa agendada, Compose e o domínio trocando de versão com gente acessando.
- **Dados:** backup, ensaio e restauração de PostgreSQL, MySQL, MariaDB, MongoDB e Redis, a volta ao minuto e as pastas de um serviço do Catálogo, com dono e permissões.
- **Isolamento:** uma organização que não alcança a outra e um teste que não enxerga a aplicação.
- **Motor:** registry, ações da tela *Containers*, consumo, redes e pastas.

Uma versão numerada só sai quando estes testes também passam. As regras do Prometheus, a infraestrutura (OpenTofu) e os scripts, que só eram conferidos na `main`, agora são conferidos na `develop` quando mudam.

**O que os testes já acharam.** O proxy recarregava em toda publicação, mesmo sem nada para mudar, e cada recarga podia derrubar uma conexão que acabava de chegar. Agora ele só recarrega quando um domínio muda, e a publicação com domínio ficou 3 segundos mais rápida.

- **Para rodar no seu computador:** `python -m pytest tests/docker -n 2`. Tudo o que é criado tem um código sorteado no nome e some no fim. O teste do domínio é pulado se o proxy da Opsteira já estiver no ar.
- **O que não entra:** servidores remotos por SSH, Kubernetes e a busca de falhas conhecidas, que dependem de outros computadores ou de sites de fora.
- **Para quem desenvolve:** `tests/docker/` e o trabalho `docker` em `.github/workflows/panel-tests.yml`.

### 47.14 Documentação em um lugar só

A pasta `docs/` tinha 17 arquivos, muitos escritos em fases antigas, e alguns diziam coisas que já não eram verdade. Agora são quatro documentos, e só eles são atualizados:

- **[Guia rápido](GUIA-RAPIDO.md):** ver a demonstração, publicar a primeira aplicação e achar cada coisa.
- **[Instalação](INSTALACAO.md):** computador, servidor, HTTPS, Ansible e todas as variáveis de ambiente.
- **Este manual,** que recebeu o que só existia nos textos antigos: o `opsteira.toml` completo (cap. 4), o túnel SSH e a CLI (cap. 10) e o uso do terminal (cap. 9).
- **[API](API.md),** nova: como entrar, os pedidos mais usados, os erros e a lista de todas as rotas, com quem pode usar cada uma.

Os textos antigos não foram apagados. Estão em [historico](historico/), com o aviso de que não valem como instrução.

- **Para quem desenvolve:** a lista de rotas sai do código com `python -m panel.apidoc`. `tests/panel/test_docs.py` recusa uma rota que não está na página, um link quebrado, uma variável de ambiente que não existe e um documento solto em `docs/`.

---

## 48. Menos trabalho para quem desenvolve

O que o painel passou a fazer sozinho, do repositório até a aplicação no ar, e o que fazer com uma linguagem que ele não conhece.

### 48.1 Conta Git conectada uma vez

O token de *Integrações, GitHub e GitLab* agora também **baixa o código** e **lista os repositórios**. Não é mais preciso colar um token por aplicação.

- No guia (*Publicar, Usar o meu repositório*), escolha o repositório na lista. Quem já foi publicado aparece com o nome da aplicação.
- **Quem pode usar a conta:** administradores. Para liberar aos desenvolvedores da equipe, ligue *Desenvolvedores da equipe também podem usar*, na mesma tela. Eles passam a ver a lista inteira que o token alcança, inclusive os privados.
- Quem é de uma organização nunca usa a conta da plataforma: continua informando o próprio token.
- A permissão fica gravada na aplicação. Trocar o repositório confere de novo quem está trocando.
- O token só vai por HTTPS e só para o servidor a que pertence. O token próprio de uma aplicação continua valendo mais que o da conta.
- **Permissões no GitHub:** leitura em *Contents* basta para baixar. Os pull requests dos itens 48.5 e 48.6 pedem escrita em *Contents* e em *Pull requests*.

### 48.2 Testes, migração, backup e o projeto inteiro de uma vez

Ao ler o repositório, o guia já deixa ligado o que o código mostra:

| O que ele acha | O que ele liga |
|---|---|
| Testes (os mesmos da aba *Testes*, cap. 43) | rodam antes de publicar e **só avisam**; dá para mudar para barrar |
| Prisma, Drizzle, Knex, Sequelize, Django, Alembic, Flask-Migrate, Laravel, Rails ou um script `migrate` | o comando de release que atualiza o banco, e o backup do banco antes |
| Flyway, Liquibase, Entity Framework ou `migrate` no comando de partida | só o backup: o próprio programa atualiza o banco ao ligar |
| `DATABASE_URL`, `REDIS_URL` e a variável usada pelo Prisma | a criação do banco, já vinculado |

- Se o repositório tem Dockerfile próprio, a migração vem **desligada**: o painel não sabe se a ferramenta está na imagem.
- Quando duas pastas têm o mesmo tipo de teste (por exemplo `client/` e `server/`), o nome de cada um leva a pasta: *Testes do Node.js (client)* e *Testes do Node.js (server)*.
- SQLite fica de fora, porque o arquivo do banco nasceria dentro de um container que some.

**Frontend, backend e banco juntos.** Quando o repositório tem mais de um projeto (por exemplo `front/` e `back/`), a tela mostra todos e o botão **Publicar tudo**:

- Cada parte vira uma aplicação, com a mesma etiqueta. Desmarque o que não quiser.
- As partes que pedem o mesmo tipo de banco usam **o mesmo banco**.
- Variável como `VITE_API_URL` ou `CORS_ORIGIN` já vem com o endereço da outra parte. Entre containers, vale o nome interno; no navegador, o endereço do servidor. Ao cadastrar um domínio, troque o valor e publique de novo.
- As publicações saem **duas de cada vez**, para não tomar o servidor. Se algo falhar no cadastro, nada fica pela metade.

**Variáveis do navegador.** As que começam com `VITE_`, `NEXT_PUBLIC_`, `REACT_APP_`, `VUE_APP_`, `NUXT_PUBLIC_`, `PUBLIC_`, `GATSBY_` ou `EXPO_PUBLIC_` agora chegam ao build do site. Elas ficam gravadas nos arquivos que qualquer visitante baixa: nunca ponha segredo nelas. Com Dockerfile próprio, declare `ARG NOME` antes do build; o log avisa quando falta. Uma versão promovida do teste para a produção leva os valores do teste, porque a imagem é a mesma.

### 48.3 Corrigir e publicar de novo

Quando a publicação falha e a causa tem uma correção certa em um ajuste da aplicação, aparece **Correção pronta**, com o valor de antes e o de depois. Um clique corrige e publica.

| Falha | Correção |
|---|---|
| Porta errada | a porta que o Dockerfile ou o código usa |
| Health check com 404 | a rota de verificação que existe no código, ou a página inicial |
| Faltou memória | o próximo degrau (512m, 1g, 2g, 4g) |
| Branch que não existe | a branch principal |
| Sem acesso ao repositório | usar a conta Git conectada |
| `node --test pasta/` no Node 21 ou mais novo | o comando que acha os testes sozinho |

A correção some se alguém mudar o ajuste ou publicar depois. Ela respeita o cadeado da Pipeline padrão (cap. 41), o `opsteira.toml` e o que cada perfil pode mudar.

### 48.4 Linguagens: as de fábrica e as que você cadastra

Sem Dockerfile, o painel reconhece o projeto e monta a imagem: Node.js, Python, Java, Go, **C# e outros .NET, PHP, Ruby, Rust, C, C++, programa já compilado para Linux (como o do Delphi)** e site estático. A lista está em *Pipeline padrão, Linguagens*. Em Node.js, ele também conhece **Angular, Astro, Docusaurus, Gatsby, SvelteKit, Nuxt e Next.js**, e os projetos que usam **Bun**; em Python, os que usam **uv** e **Poetry** (cap. 52).

**Uma linguagem nova** é cadastrada ali por um administrador, sem mexer no código do painel:

1. **Nome** e **arquivos que identificam** o projeto, como `mix.exs` ou `*.nim`.
2. **Como montar e ligar:** um Dockerfile com `{{PORT}}` e `{{HEALTH}}`, que o painel troca pelos valores de cada aplicação. Há exemplos de Deno, Perl e Dart, e um modelo comentado para qualquer outra.

Vale na hora para todas as aplicações sem Dockerfile próprio. A cadastrada vem antes das de fábrica, então também serve para trocar o Dockerfile que o painel montaria.

**O que não roda em container Linux** recebe uma explicação e o caminho, no guia e na pipeline: tela do Windows (Delphi VCL, WinForms, WPF), .NET Framework, Visual Basic 6 e aplicativo de celular.

**Delphi:** o compilador só existe para Windows. Compile no seu computador para a plataforma *Linux 64-bit* e envie ao repositório o arquivo de `Linux64/Release`. O painel confere as bibliotecas e liga o programa.

**Peso:** reconhecer um projeto de 3.000 arquivos leva menos de 1 ms quando a linguagem é conhecida, também com 40 linguagens cadastradas, e cerca de 20 ms quando não é. Quem tem Dockerfile próprio não passa por isso.

### 48.5 Dependências atualizadas por pull request

Na aba *Testes* da aplicação, seção **Dependências**. O painel procura pacotes com falha conhecida (base pública OSV), sobe para a menor versão que corrige e abre um **pull request** (merge request no GitLab).

- **Não troca a versão principal,** que costuma quebrar o código. O que pede isso vai listado no pull request.
- Atualiza sozinho: `requirements.txt`, npm (`package-lock.json`), Go e Cargo. Os outros gerenciadores não são alterados.
- **Conferir toda semana** faz isso sem ninguém pedir e avisa quando há um pull request. Vem desligado.
- Há no máximo um aberto por aplicação: o seguinte atualiza o mesmo. Se alguém acrescentar um commit nele, o painel não mexe mais ali e abre outro.
- O painel nunca junta o pull request nem escreve na sua branch.

### 48.6 Correção escrita pela IA

Em *Integrações, Assistente de IA*, o administrador liga **Deixar a IA escrever a correção em um pull request**. Vem desligado, porque manda trechos do código para o provedor escolhido.

- Nas publicações que falharam aparece **Pedir a correção à IA**, para administradores e desenvolvedores da equipe. Quem é de uma organização não vê.
- **O que é enviado:** o fim do log, com os segredos retirados, a lista de arquivos e até oito arquivos ligados à falha. Nunca vão `.env`, chaves, arquivos do CI nem arquivo que pareça ter uma senha.
- **O que volta:** trocas só nesses arquivos, ou um Dockerfile novo. Se a resposta fugir disso, nada é feito.
- O resultado é sempre um pull request. **Nada é publicado** até uma pessoa ler e juntar.

### 48.7 `tb up`: publicar pelo terminal

Dentro da pasta do projeto, depois de um `tb login`:

```bash
tb up                          # mostra o que vai fazer, pergunta e publica
tb up --yes --env-file .env    # sem perguntas, com as variáveis do arquivo
tb up --push                   # envia antes os commits que faltam
tb fix 42                      # aplica a correção pronta da publicação 42 e publica de novo
```

- Na primeira vez, cadastra tudo como no guia. Nas seguintes, publica as aplicações daquele repositório, branch e pasta.
- O painel publica o que está no servidor Git. O `tb up` avisa do que ainda não tem commit ou não foi enviado.
- O arquivo de variáveis só é lido se você pedir. Outras opções: `--name`, `--branch` e `--no-wait`. Para um repositório privado fora da conta conectada, use `TB_GIT_TOKEN`.

### 48.8 O que foi testado e para quem desenvolve

**Com Docker real, em 26/12/2026:** um projeto com frontend em Vite, backend em Node e PostgreSQL subiu com um `tb up` em 28 segundos, com teste, migração e backup, e a página leu os dados pelo backend. Também subiram projetos de C#, PHP, Ruby, Rust, C, C++, Deno e Dart, e um programa Linux já compilado, no lugar do que o Delphi gera.

**Ainda não testado de verdade:** pull request em uma conta real do GitHub ou do GitLab, correção com um provedor de IA real, um programa gerado pelo Delphi, PHP e Ruby com PostgreSQL ou MySQL, e o exemplo de Perl.

| Parte | Arquivo |
|---|---|
| Conta Git | `panel/gitaccount.py` |
| Leitura do projeto | `panel/firststeps.py`, `panel/migratedetect.py`, `panel/testdetect.py` |
| Projeto inteiro | `panel/projectsetup.py` |
| Correção pronta | `panel/autofix.py` |
| Linguagens | `panel/stackdetect.py`, `panel/stackmore.py`, `panel/stackrecipes.py` |
| Pull requests | `panel/codechange.py`, `panel/depfix.py`, `panel/aifix.py` |

Testes: `test_gitaccount.py`, `test_projectsetup.py`, `test_autofix.py`, `test_languages.py`, `test_codechange.py` e o `tb up` em `test_cli.py`.

## 49. Telas mais claras

Os 30 pontos de um relatório de uso, mais o que faltava nele: teclado, leitor de tela, contraste, tablet, internet lenta e listas grandes.

### 49.1 Quando algo dá errado

- **Campo com problema:** a mensagem fica embaixo do campo, que recebe o foco.
- **"Você não tem acesso":** o seu perfil não abre aquela tela. **"Aplicação não encontrada"** e **"Página não encontrada":** o endereço não existe mais ou foi copiado pela metade. As três têm um botão para sair dali.
- **"Sem conexão com o painel":** a tela continua com os últimos dados recebidos e tenta de novo a cada 10 segundos, ou na hora em que a internet volta.

### 49.2 O que cada palavra quer dizer

| Na tela | Quer dizer |
|---|---|
| verificando | a aplicação foi publicada e o painel ainda não fez a primeira leitura |
| sucesso com avisos | foi publicada, mas uma etapa trouxe um aviso novo ou uma falha de segurança. Aviso que a versão anterior já tinha não conta. O log da etapa diz quais |
| pulada | a etapa não rodou. Em um rollback é o normal: a versão já estava pronta e não precisa ser construída de novo |
| nunca, em Backups | ainda não existe cópia. "Copiar agora" faz a primeira |
| no ar | está funcionando. Vale para aplicações, bancos, containers e servidores |
| verificação de saúde | o endereço que o painel visita para saber se a aplicação responde. Em inglês, *health check* |
| voltar de versão | pôr no ar uma versão anterior, sem construir de novo. Em inglês, *rollback* |
| sem porta | programa que fica ligado sem ter página, como quem processa uma fila. Em inglês, *worker* |
| conferência | a última visita à aplicação depois da troca. Em inglês, *smoke test* |

### 49.3 Onde cada coisa está

- **Visão geral:** "Pendências" fica no alto. A logo e o nome no menu trazem de volta para cá. Quando falta só um dos primeiros passos, ele ocupa uma linha.
  - Os cartões trazem o número e a situação dele. O do servidor usa a última leitura e os limites de *Configurações, Avisos*; se a leitura tem mais de 5 minutos, ele avisa. Bancos e servidor só aparecem para a equipe da plataforma, e não para as organizações.
  - Os filtros acima da lista mostram quantas aplicações há em cada situação. *No ar* inclui a que está no ar enquanto uma versão nova é publicada. As tarefas agendadas são contadas à parte, porque só ligam na hora marcada.
  - A linha do tempo mostra uma publicação: a que está andando; sem ela, a última que falhou, a que espera aprovação ou a mais nova. As etapas da pipeline aparecem juntas em até seis; a lista completa está em *Ver etapas e log*.
- **Menu:** só o grupo da tela atual abre sozinho. Os que você abrir continuam abertos.
- **Aplicações:** abre em cartões (cap. 53.7). A lista mostra só o nome do repositório. O caminho completo está na dica e no Resumo da aplicação. Em telas de até 1400 px, a organização vai para baixo do nome e a branch fica na página da aplicação.
- **Etapas da pipeline:** passe o mouse, ou toque nas barrinhas, para ver o nome e o resultado de cada uma.
- **Versões:** o motivo só aparece quando não é possível voltar.
- **Testes:** o comando fica em "Ver o comando".
- **Auditoria:** cada registro em palavras. O código, como `login.ok`, está na dica, na busca e no arquivo exportado.
- **Proteção:** "Resolver" abre a tela certa. O que só se muda no servidor vem com o passo a passo.
- **Integrações, Docker Hub e registries:** em "Guardar as versões", o endereço, o login e o teste ficam juntos. O login novo é testado ao salvar.
- **Notificações:** uma por problema, com a lista de aplicações (cap. 23.2). Falhas nunca são agrupadas.

### 49.4 No celular

Cada aplicação mostra nome, situação e ações; "Detalhes" abre o resto. Na página da aplicação, só a ação principal fica à vista, e as outras estão em "Ações". A borda das abas e das etapas some aos poucos no lado em que ainda há o que ver. Na Auditoria, "Filtros" abre os filtros e os registros vêm de 30 em 30.

### 49.5 O que foi conferido e para quem desenvolve

**Conferido no Chrome, em 26/12/2026,** com o painel de demonstração: 40 telas com a ferramenta axe (WCAG 2.1 AA) a 1280 px, 820 px e 390 px, nos temas escuro e claro; Tab, Enter e Esc na página da aplicação, no menu e na janela de promover; e as listas com 800 aplicações, que abrem em menos de 0,2 segundo.

**Ainda não conferido:** um leitor de tela de verdade, como NVDA ou TalkBack, um celular físico e o Safari.

| Parte | Arquivo |
|---|---|
| Erro no campo | `ui/src/core/form.ts` |
| Endereços sem tela e falta de conexão | `ui/src/core/router.ts` |
| Nomes da auditoria | `ui/src/views/audit-names.ts`, `panel/auditlog.py` |
| Botão "Resolver" | `ui/src/core/check-line.ts`, `panel/accounts.py` |
| Linha curta no celular | `ui/src/core/table.ts` |

Ação nova gravada na auditoria precisa de um nome em `audit-names.ts`: `test_auditlog.py` confere. Testes: `test_uxreport.py`, `test_auditlog.py` e `tests/ui/test_smoke.py`.

## 50. Limites, carga e recuperação

### 50.1 Mudanças no banco do painel

Quando uma versão nova muda o formato do banco, ela faz isso em passos numerados, ao abrir. Cada passo roda uma vez só e fica registrado na tabela `schema_migrations`.

- **Tudo ou nada:** se um passo falha, ele é desfeito e o painel não abre com o banco pela metade. A atualização volta sozinha para a versão anterior.
- **Cópia antes:** o banco como estava fica ao lado dele, em `panel.db.antes-da-migracao-...`. São guardadas as duas últimas.
- **Voltar de versão:** a versão anterior abre um banco mais novo, porque os passos só acrescentam.
- **Conferir:** `python -m panel migrations` mostra o que já foi aplicado e não muda nada.

Para quem desenvolve: a mudança entra no fim de `STEPS`, em `panel/migrations.py`, com o próximo número. `SCHEMA` e `MIGRATIONS`, em `panel/db.py`, são o passo 1 e estão congelados; `test_migrations.py` recusa mudança neles e confere que um banco da 2.1.0 e um da 2.4.1 chegam ao mesmo formato.

### 50.2 Quanto o painel aguenta

Medido em 26/12/2026, em uma máquina de 4 núcleos de 2,1 GHz e 16 GB, com o teste rodando na mesma máquina. Cada tela aberta se atualiza a cada 15 segundos. O tempo é o de 95% dos pedidos.

| Aplicações | Com folga | Começa a pesar | Trava |
|---|---|---|---|
| 10 | 1.500 telas (0,06 s) | 2.000 (0,4 s) | 2.600 (8 s) |
| 100 | 300 telas (0,1 s) | 500 (0,5 s) | 800 (7 s) |

Quem visita uma aplicação publicada não passa pelo painel, e sim pelo Caddy. Ali o limite é o trabalho de cada página: com 10 milésimos de segundo de processador por pedido, 1 cópia atendeu 94 pedidos por segundo, 2 atenderam 149 e 3 atenderam 237.

### 50.3 O que cada parte gasta

| Parte | 10 aplicações | 100 aplicações |
|---|---|---|
| Memória do painel ao abrir, com os dois processos (50.4) | 137 MB | 137 MB |
| Todas as rotinas de fundo juntas | menos de 0,1% de um núcleo | 0,5% de um núcleo |
| Banco | 12 MB | 86 MB |

As amostras de cada container ficam por 1 dia, e as da máquina por 7. Antes, as de container também ficavam 7 dias sem que nenhuma tela usasse, e o banco chegava a 335 MB com 100 aplicações. Ao atualizar, o painel apaga as antigas aos poucos e devolve o espaço ao disco; nessa hora as telas podem esperar cerca de 1 segundo.

O Monitoramento faz 35 consultas ao banco e a Visão geral 23, com 10 ou com 100 aplicações. Eram 346 e 122 com 100.

A cada 15 segundos o painel pergunta a até 16 aplicações ao mesmo tempo se estão bem. Uma travada leva 2 segundos para desistir e não atrasa mais as outras.

### 50.4 Dois processos: telas e publicações

O painel roda em dois processos. Um atende as telas e a API. O outro publica, faz os backups, mede as aplicações e cuida de tudo o que leva tempo. Quem liga e vigia o segundo é o primeiro: não há nada a instalar.

- **Atualizar não interrompe uma publicação.** As telas reiniciam com a versão nova, e o outro processo termina o que está fazendo com a versão antiga. Quando não há mais nada em andamento, nem pedido de aprovação aberto, ele sai e o da versão nova entra no lugar.
- **Parar o painel para os dois.** As publicações têm 20 segundos para terminar.
- **Se o segundo não abrir na versão nova,** a atualização é desfeita, como já acontecia com as telas.
- **Quem instalou uma versão antiga** precisa atualizar uma vez pelo terminal (`./scripts/opsteira.sh update`), para o serviço do systemd deixar de encerrar os dois juntos. Até lá, o botão de atualizar espera as publicações, como antes.
- **Custa cerca de 50 MB.** Em uma máquina pequena, `PANEL_ROUTINES_PROCESS=0` volta a um processo só.

A migração da AWS ainda roda junto com as telas: não atualize o painel no meio de uma.

Para quem desenvolve: o que está em andamento vive na memória do segundo processo. Um método que muda isso entra em `THERE`, em `panel/routines.py`, e passa a rodar lá; o que a tela só lê entra em `SEEN`. `tests/panel/test_routines.py` falha se uma tela chegar nessa memória por outro caminho.

### 50.5 Várias publicações ao mesmo tempo

Cada build do teste gasta 5 segundos de processador e 400 MB. Nenhuma publicação falhou, e o painel continuou respondendo em até 0,02 segundo.

| Publicações juntas | Última pronta | Memória a mais |
|---|---|---|
| 1 | 11 s | 0,4 GB |
| 4 | 9 s | 1,6 GB |
| 8 | 16 s | 3,3 GB |
| 12 | 24 s | 5,0 GB |

O risco de publicar muitas juntas é a memória, não o tempo. Por isso há uma **fila pela memória livre:** para testar e construir junto com outras, uma publicação precisa encontrar 1 GB livre, além de uma sobra de 10% da máquina (no mínimo 512 MB) para o que já está no ar.

- Na máquina de 16 GB, nada esperou e os tempos são os da tabela. Forçando a fila a deixar poucas por vez, as 8 terminaram em 21 segundos e usaram 1,4 GB em vez de 3,3 GB.
- A publicação que espera aparece como "na fila", com o motivo, e começa sozinha. A primeira sempre passa, e quem chegou antes sai antes.
- Rollback, escala e promoção não constroem nada e não esperam.
- Se o painel for reiniciado, a que estava na fila recomeça.
- Ajuste em `PANEL_BUILD_MEMORY_MB`; `0` desliga a fila.

O comando de release e as tarefas agendadas também têm limite de memória: 2 GB, ou a memória da aplicação, se for maior. Quem passa é encerrado, e o log diz o motivo. Ajuste em `PANEL_RELEASE_MEMORY`.

### 50.6 Se algo cair

| O que aconteceu | O que a Opsteira faz | Conferido |
|---|---|---|
| Só o processo das telas morreu ou reiniciou | a publicação termina sozinha, e o painel volta mostrando o andamento | `kill -9`, com Docker real |
| Só o processo das publicações morreu | o das telas liga outro em segundos, e a publicação interrompida é recuperada como nas linhas abaixo | `kill -9` |
| O painel morreu durante o build | a publicação vira falha com o motivo; quem estava no ar nem percebe | `kill -9`, com Docker real |
| O painel morreu durante a troca de versão | ao abrir, a versão anterior volta nas réplicas já trocadas | `kill -9`, com Docker real |
| O painel morreu com uma aprovação pendente | o pedido expira; publique de novo | teste com Docker simulado |
| O programa da aplicação morreu | o Docker liga de novo (0,3 s no teste) | Docker real |
| O Docker caiu | o painel continua abrindo, a publicação em andamento falha, e as aplicações voltam com o Docker (2,4 s no teste) | Docker real |
| O disco encheu | o que está no ar continua, o painel abre e explica por que não gravou, e volta ao normal quando há espaço | pasta de dados em um disco cheio |

Só o processo das publicações recupera o que ficou pela metade. Um comando no terminal, como `python -m panel doctor`, não mexe nelas.

### 50.7 Construir em outras máquinas (Redis)

É opcional e vem desligado. Serve para quando as publicações disputam memória com as aplicações: outras máquinas testam e constroem, e devolvem a imagem pronta. Quem publica continua sendo o painel.

**Para ligar:**

1. Suba um Redis que o painel e as máquinas alcancem, com senha e em uma rede privada: `docker run -d --name fila-redis --restart unless-stopped -p IP-PRIVADO:6379:6379 redis:7-alpine redis-server --requirepass SENHA --save ""`.
2. Gere a chave da fila, uma vez só: `python3 -m panel builder --key`.
3. No painel, acrescente ao arquivo de configuração (`scripts/opsteira.sh` mostra onde ele fica) e reinicie: `PANEL_REDIS_URL=redis://:SENHA@IP-PRIVADO:6379` e `PANEL_QUEUE_KEY=a-chave`.
4. Em cada máquina de build, com Docker, Python 3.10 ou mais novo e `python3-cryptography`, baixe este repositório, defina as mesmas duas variáveis e rode `python3 -m panel builder`. `PANEL_BUILDER_NAME` dá um nome a ela. Para ficar sempre ligada, registre como serviço do systemd.
5. Confira em Diagnóstico, ou com `python3 -m panel doctor`: a linha "Máquinas de build ligadas à fila" traz os nomes. O log do build também diz onde ele rodou.

**Como a fila anda:**

- Pega a publicação a primeira máquina com memória livre. Se nenhuma pegar em 3 segundos, o painel constrói na vez dela, com a fila do 50.5.
- Se a máquina cair no meio, em 20 segundos o painel percebe e refaz neste servidor. Se o Redis cair, tudo volta a ser construído aqui. Em nenhum dos casos a publicação falha por isso.
- Ficam sempre no painel: a análise do código, a verificação da imagem, os testes da aba Testes, as aplicações que usam como base uma imagem feita por ele e as que exigem assinatura da imagem base.
- A máquina usa a memória livre dela, pelo mesmo `PANEL_BUILD_MEMORY_MB`.

**Segurança:** o código e a imagem passam pelo Redis cifrados com AES-256-GCM, e cada mensagem é amarrada à publicação e à ordem dela. Quem invadir o Redis não lê nada e não consegue trocar uma imagem. A máquina não conhece o banco nem os segredos das aplicações; ela recebe o código, as variáveis públicas do build e, se a imagem base for privada, o login do registry, apagado no fim do build. Quem tiver a chave da fila pode devolver imagens ao painel, então trate as máquinas de build como parte dele.

**Medido em 26/12/2026,** com dois Dockers separados na mesma máquina: uma imagem com 200 MB que não comprimem voltou em 9 segundos, e o Redis nunca guardou mais de 4 MB. A máquina de build ocupa 31 MB parada. Entre dois computadores, o tempo depende da rede; isso ainda não foi medido.

### 50.8 Medir na sua máquina

Os testes usam uma pasta temporária e não tocam no painel instalado. Rode fora do servidor de produção: eles ocupam o processador.

```bash
python -m tests.load telas --apps 10,100 --pessoas 300,1000   # tempo de resposta com muita gente
python -m tests.load consultas                                # consultas de cada tela no banco
python -m tests.load consumo                                  # memória, rotinas de fundo e tamanho do banco
python -m tests.load publicacoes --juntas 1,4,8               # publicações ao mesmo tempo (usa o Docker)
```

A cada envio, o GitHub abre 200 telas e falha se 95% dos pedidos não couberem em 1 segundo.

| Parte | Arquivo |
|---|---|
| Mudanças do banco | `panel/migrations.py` |
| Recuperação depois de uma queda | `panel/aftercrash.py` |
| Os dois processos e a conversa entre eles | `panel/routines.py` |
| Fila por memória livre | `panel/workqueue.py` |
| Construir em outras máquinas | `panel/farm.py`, `panel/builder.py`, `panel/redislink.py`, `tests/docker/test_farm.py` |
| Testes de carga | `tests/load/` |
| Testes de queda | `tests/panel/test_aftercrash.py`, `tests/docker/test_crash.py` |

## 51. Revisão de segurança

Uma aplicação publicada na Opsteira é código de outra pessoa rodando no seu servidor. Este capítulo diz o que ela não consegue fazer, como isso
foi testado e o que ainda depende de você.

### 51.1 O código do repositório

- Os testes da pipeline rodam em um container sem privilégios. A pasta do código aceita gravação, mas o histórico do Git (`.git`) é só para leitura.
- Antes de reaproveitar um código já baixado, o painel confere a configuração do Git dessa pasta. Se algo foi alterado por fora, apaga e baixa de novo. Ganchos do repositório não rodam no servidor.
- Atalhos (links) que apontam para fora do repositório não são lidos: contexto, `Dockerfile`, `opsteira.toml`, `.env.example` e os arquivos do Compose.

**Ferramentas em containers próprios.** O Git, o Ansible e o OpenTofu também executam ou abrem código de outras pessoas. Cada execução ganha um container descartável, sem privilégios, com 2 GB de memória no máximo (`PANEL_RELEASE_MEMORY`), que não vê o banco do painel nem o Docker.

| Ferramenta | O que vai para o container | O que ele enxerga | Continua na máquina |
|---|---|---|---|
| Git | baixar, atualizar e abrir código de endereços `http(s)` | só a pasta daquele código | repositório local ou por SSH; quando o Git da máquina tem login guardado; a consulta por commits novos; a leitura do histórico |
| Ansible | playbooks e dependências dos seus repositórios | a pasta do repositório, a da execução e a chave SSH dos servidores | os playbooks da própria Opsteira |
| OpenTofu, Terraform | todas as ações | a pasta do código, a do estado e `~/.aws`, só para leitura | nada |

- O OpenTofu usa a mesma versão instalada na máquina, porque o arquivo de estado depende dela. Sem nada instalado, vem a 1.10.6.
- `hosts: localhost` em um playbook seu é o container. Para configurar a própria máquina do painel, cadastre-a na lista de servidores do Ansible.
- A imagem do Ansible é montada na primeira execução: leva de 1 a 3 minutos e ocupa cerca de 1 GB de disco. A do Git ocupa 0,14 GB.
- Cada publicação leva cerca de 1 segundo a mais.
- Se a imagem do Git não puder ser baixada, a publicação segue com o Git da máquina e as proteções acima. O Ansible e o OpenTofu param e dizem o motivo.
- O Ansible e o OpenTofu usam a rede da máquina, porque o servidor a configurar pode estar atrás dela. Eles alcançam o que só atende em `127.0.0.1`.
- `PANEL_TOOLS_ISOLATED=0` desliga tudo isto.

### 51.2 Organizações

- O repositório precisa ter endereço `https://`. O painel confere se o servidor é da internet ao salvar e **a cada vez que baixa o código**, também quando o servidor redireciona.
- O código e o CI usam só o token da própria aplicação, nunca o token de Integrações. Sem token, um repositório público publica normalmente, e a tela de CI pede o token.
- Uma aplicação não usa como base uma imagem construída para outra organização.
- Aplicações cadastradas antes desta versão: as que têm token próprio já seguem estas regras. As que não têm continuam como estavam até alguém trocar o repositório.

### 51.3 Permissões

| Ação | Quem pode |
|---|---|
| Parar, iniciar e reiniciar container de aplicação, banco ou serviço da Opsteira | Desenvolvedor da equipe |
| Fazer o mesmo com qualquer outro container do computador | Administrador |
| Ler `/metrics` | Token de métricas ou alguém da equipe |

### 51.4 Endereços que o painel visita

- O health check segue um redirecionamento só dentro da própria aplicação. Para outro endereço, vale a resposta 302 dela, que conta como saudável.
- Um webhook sem assinatura válida é recusado e aparece na Auditoria uma vez por minuto para cada aplicação.
- **Repositório em uma pasta deste computador** continua permitido para a equipe quando `PANEL_ALLOW_LOCAL_REPOS=1`, e nunca para organizações.

### 51.5 O que foi testado e para quem desenvolve

- `tests/panel/test_isolation.py` percorre todas as rotas com cada perfil, procura segredos plantados em tudo o que quem só acompanha consegue ler e tenta cada abuso descrito acima.
- `tests/docker/test_machine.py` perde a máquina inteira e volta pela folha de recuperação, com PostgreSQL, MySQL, MariaDB, MongoDB, Redis, uma aplicação e o volume dela. Uma das cópias é estragada de propósito: ela é recusada e as outras voltam.
- Um endereço vindo de organização é um `gitops.Public`. Use `panel.repo_of(app)` em todo comando do Git que fala com o servidor.
- Falta uma revisão feita por alguém de fora (capítulo 16).
- Quem acessa o Docker manda no computador: o usuário que roda o painel tem esse poder, então proteja a conta de administrador com verificação em duas etapas.

## 52. Projetos reconhecidos, versão da linguagem e logs

### A versão da linguagem

Sem Dockerfile, a Opsteira monta a imagem com a versão que o projeto pede:

| Linguagem | Onde o painel lê, nesta ordem | Sem pedido |
|---|---|---|
| Node.js | `.nvmrc`, `.node-version`, `engines` do `package.json` | 22 |
| Python | `.python-version`, `runtime.txt`, `Pipfile`, `requires-python` do `pyproject.toml` | 3.12 |
| PHP | `composer.json` e todos os pacotes do `composer.lock` | 8.3 |
| Java | `pom.xml` ou `build.gradle` | 21 (25 para quem pede acima de 21) |

As regras estão em `panel/langversions.py`. O mesmo arquivo guarda até quando cada imagem padrão recebe correções. O teste
`test_no_default_image_is_about_to_stop_receiving_fixes` falha 45 dias antes da primeira data: é a hora de subir a versão.

### Projetos em Node.js

| Projeto | O que a Opsteira publica |
|---|---|
| Vite, Angular, Astro, Docusaurus, Gatsby, Create React App | os arquivos prontos, servidos pelo Nginx. Um endereço interno do site abre direto |
| Next.js, Nuxt, SvelteKit, Angular e Astro com servidor | o servidor de produção do próprio projeto |
| Express, NestJS e outros | o comando `start` do `package.json` |

Com `bun.lock`, o projeto é instalado e ligado com o **Bun**. O **SvelteKit** com `adapter-auto` passa a usar o `adapter-node` só dentro da
imagem; o repositório não muda. As receitas ficam em `panel/stacknode.py`.

### Projetos em Python

Com `uv.lock`, o painel instala com o **uv**; com `poetry.lock`, com o **Poetry**. Nos dois casos valem as versões travadas pelo projeto.

`panel/stackpython.py` reconhece Django, Flask, FastAPI, Streamlit, Gradio e Dash, cada um com o comando que ele precisa. Se nada no código
atende pedidos pela rede, como num robô do Telegram, o guia já marca **Programa em segundo plano**. A pessoa pode trocar.

### Banco em arquivo (SQLite)

Uma imagem nova começa sempre do zero, e um arquivo gravado dentro dela some na publicação seguinte. Para Django e Laravel com SQLite, a
imagem aponta o arquivo para `/data`, e o guia liga **Guardar o banco entre as publicações**, que cria a pasta guardada `dados` nesse
caminho. A versão nova é testada com a mesma pasta, porque precisa das tabelas que a atualização do banco acabou de criar. Para muitas pessoas
gravando ao mesmo tempo, prefira o PostgreSQL.

### Variáveis no guia

O guia lê o `.env.example`. Ficam abertas só as que pedem atenção: chaves (criadas na hora), o modo de execução (`local` vira `production`),
o `DEBUG` (desligado), endereços do computador de quem programa e valores vazios. As outras ficam recolhidas. O valor de um segredo que
estiver no exemplo nunca vai para a tela. As regras estão em `panel/envguide.py`.

### Logs

A aba Logs mostra a hora do computador de quem lê, colore avisos e erros e filtra por tipo ou por palavra. **Pausar** segura a tela para
ler com calma. Quando uma publicação falha, a tela da publicação mostra as últimas linhas da aplicação, sem precisar abrir outra página.

### O servidor web

Desde a versão que trocou o servidor do Python pelo FastAPI, medido na mesma máquina com 10 aplicações:

| | Antes | FastAPI |
|---|---|---|
| Um pedido sozinho | 0,3 a 0,8 ms | 1,2 a 1,6 ms |
| 200 telas abertas, 95% dos pedidos em | 11 ms | 11 a 12 ms |
| 1.000 telas abertas, 95% dos pedidos em | 10 ms | 14 ms |
| Memória com 200 telas | 87 MB | 90 MB |
| Memória com 1.000 telas | 163 MB | 118 MB |
| Processador com 1.000 telas | 39% de um núcleo | 47% de um núcleo |

As bibliotecas ocupam cerca de 25 MB em `PANEL_DATA/bibliotecas` e ficam guardadas para a versão atual e a anterior. Para instalar antes de
reiniciar, use `python3 -m panel libs`. Em um servidor sem saída para `pypi.org`, aponte `PIP_INDEX_URL` para um espelho no arquivo de ambiente.

---

## 53. Fora do ar, manutenção, acessos e publicar a partir de casa

### 53.1 O que o visitante vê quando o site não responde

Se a aplicação parar, o proxy mostra uma página de "voltamos já" com o nome, o logo e a cor de *Configurações, Marca*. Ela se atualiza
sozinha e aparece mesmo com o painel desligado, porque vai pronta para o proxy. Só vale para quem entra pelo domínio.

### 53.2 Modo manutenção

Em *Configurar, Geral* da aplicação, **Entrar em manutenção** troca o site por um recado seu, de até 400 letras. A aplicação continua ligada,
dá para publicar normalmente, e o alerta de "fora do ar" fica quieto. Os buscadores recebem o código 503, que quer dizer "volte depois".

### 53.3 Acessos de cada aplicação

A aba *Métricas* mostra os acessos por hora, os que deram erro, as páginas mais lentas e as que mais falham. A conta vem do registro do
proxy, então só entra quem usou o domínio. O painel guarda totais: nem o endereço de quem acessou, nem o que vem depois do `?`.

### 53.4 Publicar na internet a partir de casa

Serve para quem não tem IP fixo ou não pode abrir portas no roteador. Um programa da Cloudflare, no container `tb-tunel`, abre a conexão de
dentro para fora, e os visitantes chegam por ela.

1. Coloque o seu domínio na Cloudflare. O plano grátis basta.
2. Crie uma chave em *My Profile, API Tokens* com as permissões **Account, Cloudflare Tunnel, Edit**; **Zone, DNS, Edit**; e **Zone, Zone, Read**.
3. Em *Rede, Domínios*, em **Publicar a partir de casa**, clique em *Começar*, cole a chave, escolha o domínio e ligue.

Daí em diante, basta dar a uma aplicação um endereço do seu domínio, como `loja.seudominio.com.br`: o painel cria o registro DNS e o apaga
quando a aplicação deixa de usar o endereço.

- **Se o domínio já aponta para outro lugar,** nada muda sozinho. Ele aparece com um aviso, e a troca está no menu dele: *Apontar para o túnel*.
- **Ao desligar,** o painel apaga da Cloudflare só o que criou lá.
- **Limites:** os acessos passam pela Cloudflare; no plano grátis, cada envio vai até 100 MB, e o certificado cobre só um nome antes do
  domínio (`app.seudominio.com.br`, e não `a.b.seudominio.com.br`).
- **A chave e o segredo do túnel** ficam cifrados. O endereço do painel não vai para a internet: só os domínios das aplicações.
- **Testado:** o caminho inteiro contra uma Cloudflare simulada, e o proxy e o programa do túnel de verdade. **Falta** o teste com uma conta real.

### 53.5 Aplicativos do Catálogo que chamam outro serviço

Alguns aplicativos têm uma tela que fala com outro serviço direto do navegador, em um endereço como `http://localhost:5000`. Na instalação, o
painel abre uma porta para esse serviço e escreve o endereço certo nas variáveis. Os endereços valem no computador da Opsteira: para usar de
outro, dê um domínio e troque os endereços em *Variáveis*. Quem instalou antes da 2.6.0 precisa instalar de novo.

### 53.6 Backups em três abas

*Cópias* mostra o que é copiado e o que falta, com o botão **Copiar o que falta**. *Histórico* tem os arquivos, para baixar ou restaurar.
*Ajustes* guarda a cópia fora deste servidor e o teste de restauração.

### 53.7 Aplicações e bancos em cartões

*Aplicações* e *Bancos de dados* abrem em cartões, cada um com um logo, a situação e os dados principais. Clicar em qualquer ponto do cartão
abre o item. Os dois botões ao lado dos filtros trocam entre cartões e lista, e a escolha fica guardada no navegador, uma para cada tela.

- **De onde vem o logo:** o que foi instalado pelo Catálogo usa o logo do aplicativo. Nas outras aplicações, o painel olha os arquivos do código
  que já baixou, como `package.json` e `requirements.txt`. Nada é executado nem buscado na internet.
- **Apareceu só uma letra?** O painel ainda não baixou o código, ou não reconheceu a tecnologia. Depois da primeira publicação ele olha de novo.
- **Para quem desenvolve:** `panel/apptech.py` e `ui/src/core/tile.ts`; testes em `test_apptech.py`. Os logos são do Devicon, com licença MIT.

### 53.8 A página Sobre

*Configurações, Sobre* diz qual versão do painel está instalada, a data dela, se há atualização, com quais ferramentas o painel é feito e onde
estão o manual e o código. **Copiar informações** leva as versões para a área de transferência, para colar quando pedir ajuda.

- **Atalho:** o número pequeno ao lado da logo, no alto do menu, abre esta página. Só o administrador o vê, e ele some com o menu recolhido.
- **Quem vê:** todos os que entram no painel veem as ferramentas e os links. As versões e o botão de copiar são só do administrador, porque uma
  versão antiga conhecida ajuda quem procura uma falha. Quem decide isso é o servidor, e não a tela.
- **De onde vêm os números:** do próprio servidor, sem internet, relidos no máximo a cada 5 minutos. "Não está rodando" quer dizer que a ferramenta
  está desligada ou não foi encontrada; o *Diagnóstico* explica como resolver.
- **Para quem desenvolve:** `panel/about.py` e `ui/src/views/settings/about.ts`; testes em `test_about.py`.

### 53.9 De onde vêm os acessos

*Monitoramento*, aba *Acessos*, mostra os países de quem abre as aplicações, hoje, em 7 ou em 30 dias. O globo gira uma volta e para. Dá para
arrastar, parar e girar de novo; clicar em um país da lista leva até ele. A aba *Métricas* de cada aplicação tem a mesma lista, sem o globo.

- **O que é contado:** os acessos que chegam pelo domínio, com o proxy ligado, a partir da versão 3.0.0. São acessos, e não pessoas: uma página
  com dez imagens conta onze.
- **Rede local:** acesso de dentro da sua casa ou empresa não tem país, e aparece com esse nome. No Docker Desktop, todos podem aparecer assim,
  porque o Docker esconde o endereço de quem chega.
- **Privacidade:** o proxy já escreve o endereço sem o fim (200.147.3.41 vira 200.147.3.0). O painel usa esse começo para achar o país, soma um e
  esquece. Nada é enviado para fora.
- **Quando erra:** com VPN aparece o país da VPN. Se o domínio passa pela Cloudflare sem o túnel da Opsteira, aparece o país da Cloudflare.
- **Consumo:** a tabela de países ocupa 0,5 MB no disco e uns 7 MB de memória, só enquanto soma, uma vez por minuto e se houve acesso. O globo tem
  4 KB, baixa só nessa aba e não gasta nada parado, fora da vista ou com a aba escondida. Com "Menos movimento", ele não gira sozinho.
- **Para quem desenvolve:** `panel/geoip.py`, `panel/visits.py`, `ui/src/globe.ts` e `ui/src/views/monitoring/visits.ts`. A tabela é da DB-IP, com
  licença CC BY 4.0, e o link para ela na tela é obrigatório. Para trocar por uma mais nova: `scripts/geo/build.py`.

---

## 54. Duas pessoas ao mesmo tempo

**O que é.** Duas pessoas com o painel aberto não desfazem o trabalho uma da outra sem aviso.

- **Aprovação:** cada publicação aceita uma resposta. Quem responde depois vê que outra pessoa já respondeu.
- **Pipeline, Pipeline padrão e playbooks:** se algo mudou depois que você abriu a tela, nada é salvo. A mensagem pergunta se quer recarregar; em
  *Continuar aqui*, o que você digitou fica na tela para copiar.
- **Variáveis:** o painel grava só o que você mudou. Ele recusa apenas quando outra pessoa mudou, criou ou apagou **a mesma** variável.
- **Reinício e publicação:** enquanto a aplicação reinicia, publicar, voltar versão e mudar réplicas são recusados. Uma publicação que esperava
  aprovação e é aprovada nesse meio espera o reinício terminar. Um commit que chega entra na fila e sai quando der.
- **Senhas:** são guardadas com 600 mil repetições de PBKDF2. As antigas (200 mil) continuam valendo e são regravadas no próximo acesso com senha.
  Uma conta já regravada não entra em um painel anterior ao 3.0.2: se precisar voltar de versão, redefina a senha.
- **Ainda sem esse aviso:** configuração e servidores do Ansible, volumes e variáveis comuns. Nas variáveis comuns, só vai o que você mudou, mas na
  mesma variável vale a última gravação.
- **API:** a conferência é opcional. O campo `seen` leva o `pipeline_rev` da aplicação, o `rev` do código ou do playbook, o `updated_at` da Pipeline
  padrão ou, nas variáveis, `{"NOME": at}`. Sem ele, grava direto, como antes.
- **Para quem desenvolve:** `panel/editrev.py`, `ui/src/core/conflict.ts` e `tests/panel/test_concurrency.py`.

---

## 55. Demora na publicação, CPU alta e ambientes

### 55.1 O que é baixado antes

Toda publicação usa o Git isolado (`alpine/git`), o scanner (`aquasec/trivy`) e a lista de vulnerabilidades. São uns 260 MB de download e 2,5 GB no
disco, uma vez. O painel começa a baixar sozinho poucos segundos depois de abrir, inclusive depois de uma atualização, e não segura ninguém.

- **Se você publicar no meio:** a etapa espera o mesmo download e mostra o andamento, como "Baixando o Git: 45% (12 de 37 MB)". Dá para cancelar.
- **Se o download parar:** depois de 2 minutos sem receber nada, o painel tenta mais uma vez e segue com o Git da máquina. A lista de
  vulnerabilidades tem duas origens oficiais (`mirror.gcr.io` e `ghcr.io`): se uma para, ele tenta a outra. Para usar um espelho seu, defina
  `TRIVY_DB_REPOSITORY` no serviço do painel.
- **Lista vencida:** a de até 7 dias serve enquanto a nova baixa, sem segurar a publicação.
- **Sem nenhuma lista:** a publicação espera até 5 minutos e segue sem a varredura. O aviso em *Notificações* diz o motivo, e o painel confere a imagem no
  ar quando a lista chegar. O aviso se encerra sozinho; se a imagem tiver falha crítica, chega outro com ela.
- **Onde ver:** *Diagnóstico*, "Primeira publicação". Se falhar, o painel tenta de novo em 15 minutos.
- **Quando não baixa:** com menos de 6 GB livres. A lista não é renovada depois de 7 dias sem publicação.

### 55.2 Uma etapa demorando mais que o normal

O normal é o tempo do meio (mediana) das últimas 10 vezes em que a etapa deu certo naquela aplicação. O aviso aparece quando ela leva o triplo disso
**e** pelo menos um minuto a mais. Com menos de 3 vezes no histórico, vale um limite folgado: 2 minutos em Código, 5 em Segurança, 15 no build e nos testes.

- O aviso mostra há quanto tempo a etapa roda, quanto costuma levar, o provável motivo e **Cancelar**. A versão no ar não muda ao cancelar.
- O motivo é um palpite: vem do download em andamento, do uso do servidor ou do que costuma atrasar aquela etapa. O log diz o resto.
- Aprovação, CI de fora e troca gradual não contam, porque esperam de propósito.
- **Aviso externo:** "Uma etapa está demorando demais", em *Configurações, Avisos*. Quem já tinha escolhido os avisos um a um precisa marcar este.

### 55.3 CPU alta: quem está usando

Quando a CPU passa do limite, o painel olha quais programas mais usam o processador e escreve no alerta o nome que você conhece, como "varredura de
vulnerabilidades (62%), loja (14%)". A porcentagem é do servidor inteiro. O cartão *Servidor do painel*, na Visão geral, mostra o mesmo. Com a CPU
normal essa leitura não roda. No Docker Desktop, builds e downloads aparecem juntos como "Docker Desktop".

### 55.4 Produção, Teste ou Prévia

A etiqueta ao lado do nome diz o ambiente. Borda cheia é produção; borda tracejada é uma cópia (teste ou prévia de um PR). Ela não tem cor, porque cor
no painel só fala de situação. Em *Aplicações* há um filtro por ambiente quando existe mais de um.

### 55.5 Imagem da aplicação

O cartão mostra o ícone da tecnologia. Para usar a logo da sua aplicação, abra *Trocar imagem* no menu do cartão ou em *Ações*, na página dela. Aceita PNG, JPG e WebP; a imagem inteira aparece, sem corte. *Voltar ao ícone da tecnologia* desfaz. Quem publica a aplicação pode trocar, também nas organizações. O ambiente de teste e as prévias usam a imagem da original. A imagem fica no banco do painel, e por isso entra na cópia dele.

### 55.6 Para quem desenvolve

`panel/prepare.py`, `panel/progress.py`, `panel/slowstage.py`, `panel/busy.py`, `ui/src/views/app/slow.ts` e `ui/src/core/env-tag.ts`; testes em
`test_slowstage.py`, `test_toolbox.py` e `test_imagescan.py`.

---

## 56. Rede local: painel e aplicações no IP da máquina

### 56.1 O que abre e onde

| O quê | Endereço | Quem decide |
|---|---|---|
| Painel | `https://IP-da-máquina:8090` | *Rede, Domínios, Rede local*, ou `./scripts/opsteira.sh lan on` e `lan off` |
| Grafana | `https://IP-da-máquina:3001` | abre e fecha junto com o painel |
| Aplicações com porta | `https://IP-da-máquina:porta`, e também por `http://` | escolha geral na mesma tela, e a de cada uma em *Configurar, Geral, Rede local* |
| Bancos de dados | só na máquina | *Expor*, em cada banco, como antes |
| Prometheus e Alertmanager | só na máquina | não abrem na rede, porque não têm senha |

Uma instalação nova já vem aberta na rede local. Instalar de novo por cima de uma versão antiga também abre, a não ser que alguém tenha fechado. Quem só atualiza continua como estava até ligar. Nesta máquina, `http://127.0.0.1:8090` continua valendo.

O painel usa o IP da placa que sai para a rede. Com mais de uma rede, a mesma tela deixa escolher. Se o IP mudar, o painel acompanha em até 15 segundos e refaz o certificado; o endereço que as pessoas usam muda junto, então vale reservar o IP no roteador.

### 56.2 O aviso do navegador

A conexão é cifrada, mas nenhuma empresa conhecida certifica um IP de rede local. O painel cria a própria autoridade certificadora, que só vale para endereços de rede local, e o navegador avisa até ela ser instalada em cada aparelho. O arquivo e o passo a passo estão em *Rede, Domínios, Tirar o aviso de segurança do navegador*. Confira a impressão digital antes de instalar. A chave da autoridade fica em `tls/`, dentro dos dados do painel, com permissão 0600.

### 56.3 O que não abre

- **IP da internet:** se o IP da máquina é público, nada é aberto. Use um domínio (capítulo 10 e *Rede, Domínios*).
- **Aplicação com senha no domínio:** a senha é pedida pelo proxy, e pela porta ninguém a pediria.
- **Painel com `PANEL_BIND` diferente de `127.0.0.1`:** ele já atende em outro endereço.
- **Aplicação cuja primeira réplica está em outro servidor.**

### 56.4 Se outro aparelho não abre

1. Os dois precisam estar na mesma rede. Redes de visitantes costumam isolar os aparelhos.
2. Com o firewall do Ubuntu ligado, libere só a sua rede: `sudo ufw allow from 192.168.0.0/16 to any port 8090,3001 proto tcp`, e a porta de cada aplicação.
3. No Windows com WSL2, o IP que o painel vê é o do Ubuntu, que os outros aparelhos não alcançam. Use o modo de rede espelhado do WSL ou um domínio.

Quem está na rede local alcança todas as aplicações abertas nela, e os containers desta máquina também. Em uma rede com gente desconhecida, deixe *Só nesta máquina*.

### 56.5 Para quem desenvolve

`panel/lan.py`: um único laço atende todas as portas, olha o primeiro byte para separar HTTPS de HTTP e entrega a conexão do painel ao próprio servidor web, com o endereço real de quem acessa. `PANEL_LAN=1` liga na instalação e `PANEL_LAN_IP` fixa o IP. Testes em `test_lan.py`.
