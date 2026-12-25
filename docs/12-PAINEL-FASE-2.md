# Terabits Panel — Fase 2

A fase 2 acrescenta ao painel três capacidades: **pipeline como código com aprovação e notificações**, **vários servidores e réplicas** e **domínios com HTTPS automático**.
Tudo continua usando só a biblioteca padrão do Python e o Docker CLI.

> **Estado de verificação.** Os 50 testes automatizados do painel passam usando o motor Docker *simulado*.
> Nada da fase 2 foi executado ainda contra um Docker real, um servidor remoto por SSH ou o Caddy real. A seção "O que ainda não foi testado" lista o que conferir.

## 1. Pipeline como código — `terabits.toml`

Um arquivo na raiz do repositório define o pipeline. Ele é lido a cada deploy, logo depois do estágio *Código*, e **sobrescreve** o que está cadastrado na tela (os valores ficam gravados no app e aparecem no log do estágio).

```toml
[app]
port = 3000
health_path = "/health"

[test]
image = "node:22-alpine"
command = "npm ci && npm test"

[build]
context = "."
dockerfile = "Dockerfile"

[security]
trivy = true

[deploy]
approval = true            # exige aprovação de um administrador

[[stage]]                  # até 10 estágios extras, rodam depois dos testes e antes do build
name = "lint"
image = "node:22-alpine"
command = "npm ci && npm run lint"
allow_failure = true       # falhou? vira alerta e o pipeline continua
```

Ordem final: Código → Testes → *estágios extras* → Build → Segurança → *Aprovação* → Candidato → Deploy → Smoke.

Validações (qualquer erro falha o estágio *Código* com a lista de problemas): seções e chaves desconhecidas, porta 1–65535, `health_path` começando com `/`, caminhos relativos sem `..`, nome de estágio simples e não reservado, imagem sem espaços nem `;`, no máximo 10 estágios.

**Aprovação manual.** Com `approval = true` (ou a caixa na tela *Configuração*), o pipeline para depois de testes e segurança, com a produção intacta, e avisa por notificação. Só um **administrador** aprova ou rejeita (tela do pipeline). Rejeitar ou deixar passar 24 h faz o deploy falhar sem tocar na produção. Rollbacks e mudanças de escala não pedem aprovação (a versão já foi aprovada antes).

## 2. Vários servidores e réplicas

* **Servidores** (menu *Servidores*, só admin cadastra): o painel fala com o Docker de cada um por `DOCKER_HOST=ssh://usuario@servidor:porta`.
  Pré-requisitos: Docker no servidor, usuário no grupo `docker`, e acesso por chave SSH sem senha a partir do computador do painel. A identidade do servidor é guardada no primeiro contato e aparece na auditoria. O painel **não guarda chaves nem senhas SSH**.
* **Réplicas** (1 a 10, em *Configuração → Réplicas e servidores*): distribuídas em rodízio entre os servidores marcados; nenhum marcado = este computador.
* **Imagem sem registry**: o build acontece no computador do painel e a imagem vai para cada servidor com `docker save | docker load`.
* **Atualização em sequência (rolling)**: uma réplica por vez, cada uma só conta como pronta depois do health check. Se **qualquer** réplica falhar, todas as já alteradas voltam para a versão anterior (rollback automático).
* **Escala sem rebuild**: "Aplicar agora" muda réplicas e servidores reaproveitando a imagem atual; fica registrado como um pipeline do tipo *escala*.
* Réplicas em servidores remotos publicam a porta em `0.0.0.0`; **feche essa faixa de portas no firewall** para a rede interna.

## 3. Domínios e HTTPS automático

Um proxy **Caddy** (`tb-proxy`, imagem `caddy:2-alpine`) é gerenciado pelo painel em *Infraestrutura → Rede → Domínios*.

* Cada aplicação pode ter um domínio; o painel gera o Caddyfile e recarrega o proxy depois de cada deploy ou mudança de domínio.
* Domínios públicos recebem certificado **Let's Encrypt** automático (precisam apontar para o servidor e ter as portas 80/443 abertas). Domínios `.localhost`, `.local`, `.test` etc. usam certificado local (`tls internal`) para teste.
* As réplicas são balanceadas em rodízio, com health check ativo e cabeçalhos de segurança (HSTS em domínios públicos).
* O Caddyfile só recebe domínio, endereço e caminho **validados**; valores com quebra de linha ou caracteres especiais são descartados.
* Em máquinas onde 80/443 estão ocupadas (WSL, por exemplo) use outras portas (ex.: 8080/8443) e acesse `https://app.localhost:8443`.

## 4. Notificações

Em *Configurações → Notificações* (admin): **webhook** (Slack, Teams, Discord — corpo JSON com campo `text`) e/ou **e-mail SMTP**. Eventos: `deploy.success`, `deploy.failed`, `rollback`, `approval`, `health.down`, `health.up`. `health.down` só dispara depois de 2 amostras seguidas sem resposta e não repete. A senha SMTP e o webhook nunca voltam completos pela API.

## 5. Banco de dados

Bancos criados na versão 1 são migrados sozinhos na primeira abertura (colunas novas, sem perder dados).

## O que ainda não foi testado

1. `docker save | docker load` e `DOCKER_HOST=ssh://…` em um servidor real.
2. Caddy real: subir `tb-proxy`, emitir certificado, recarregar com `caddy reload` e balancear.
3. Envio real de SMTP e de webhook para Slack/Teams.
4. Tudo da versão 1 contra Docker real (build, run, stats, backup).

Teste sugerido em sequência: `make panel` → criar app → deploy → ativar proxy com um domínio `.localhost` → subir para 3 réplicas → quebrar um commit para ver o rollback. Cole aqui qualquer erro.

## Próximas ideias
Segredos criptografados e 2FA, registry próprio para evitar `docker save`, ambientes (staging/produção) com promoção.
