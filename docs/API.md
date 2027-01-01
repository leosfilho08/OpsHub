# API da Opsteira

Tudo o que as telas fazem passa por esta API, então outro programa também pode fazer. Ela fala JSON e fica no mesmo endereço do painel.

Para o dia a dia no terminal, a CLI `tb` já usa a API por você (capítulo 10 do [manual](MANUAL-DA-PLATAFORMA.md)).

A descrição completa, no formato OpenAPI, está em `GET /api/openapi.json` (contas da equipe). Ferramentas como Postman e Insomnia importam esse endereço.

## 1. Entrar

Em *Configurações, Minha conta, Tokens de API*, crie um token. Escolha a validade (de 7 dias a 1 ano) e o que ele faz: **só publicar uma aplicação** (o ideal para o CI), **só ler** ou **tudo o que a sua conta pode**. O limite vale em todas as rotas, e o que ele não alcança responde 403. Ele aparece uma vez só e nunca pode mais do que a conta que o criou. Para encerrar, use Remover na mesma tela.

```bash
export PAINEL=https://painel.empresa.com.br TOKEN=cole-o-token
curl -fsS -H "Authorization: Bearer $TOKEN" "$PAINEL/api/apps"
```

Num programa que roda sozinho, crie uma conta só para ele, com o menor perfil que resolve, e guarde o token como segredo.

## 2. Os pedidos mais usados

| Para… | Pedido | Corpo |
|---|---|---|
| listar as aplicações | `GET /api/apps` | |
| ver uma aplicação | `GET /api/apps/{id}` | |
| publicar a versão mais nova | `POST /api/apps/{id}/deploy` | `{}` |
| publicar fora do horário permitido | `POST /api/apps/{id}/deploy` | `{"now": true}` ou, para esperar na fila, `{"queue": true}` |
| acompanhar uma publicação | `GET /api/deployments/{id}` | |
| ver as versões que dá para voltar | `GET /api/apps/{id}/versions` | |
| conferir uma volta antes de fazer | `GET /api/apps/{id}/rollback-plan?deployment=7` | |
| voltar uma versão | `POST /api/apps/{id}/rollback` | `{"deployment_id": 7, "backup_first": true}`; vazio volta para a anterior |
| mudar variáveis | `PUT /api/apps/{id}/env` | `{"set": [{"key": "COR", "value": "azul", "secret": false}]}` |
| reiniciar | `POST /api/apps/{id}/restart` | `{}` |
| ler os logs | `GET /api/apps/{id}/logs` | |

**Publicar e esperar o fim.** `deploy` responde na hora com `{"deployment": 12}`, ou com `{"queued": true, "opens_at": ...}` quando a versão foi para a fila. Depois, consulte até `status` sair de `queued`, `running` ou `waiting`:

```bash
ID=$(curl -fsS -X POST -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" -d '{}' \
  "$PAINEL/api/apps/3/deploy" | python3 -c 'import json,sys; print(json.load(sys.stdin)["deployment"])')
curl -fsS -H "Authorization: Bearer $TOKEN" "$PAINEL/api/deployments/$ID"
```

| `status` | O que quer dizer |
|---|---|
| `queued` e `running` | na fila e em andamento |
| `waiting` | esperando um administrador aprovar |
| `success` | no ar |
| `failed` | não foi ao ar, foi recusada ou a versão anterior voltou; o motivo está em `note` |
| `checked` e `check_failed` | era só uma validação, sem publicar |

**Pelo GitHub Actions.** Guarde `PANEL_URL`, `PANEL_TOKEN` e `PANEL_APP_ID` nos segredos do repositório. O arquivo `.github/workflows/app-ci-cd.yml` tem um trabalho pronto, que publica, acompanha e falha se o painel voltar a versão. Para publicar a cada commit, porém, o webhook é mais simples: na aplicação, *Configurar, Geral, Criar webhook*.

## 3. Respostas e limites

| Código | Quando |
|---|---|
| 200 | deu certo |
| 400 | faltou ou veio errado algum campo |
| 401 | token ausente, vencido ou encerrado |
| 403 | o perfil não permite |
| 404 | não existe, ou é de outra organização |
| 409 | agora não dá, por exemplo com uma publicação em andamento |
| 429 | pedidos demais; espere os segundos de `Retry-After` |
| 500 | erro do painel, com uma referência para procurar em `panel.log` |

Todo erro traz o motivo em português: `{"error": "já existe uma publicação em andamento"}`.

- São 1500 pedidos por minuto por token e 120 por endereço, sem login. Webhooks têm o próprio limite, de 600.
- Segredos voltam mascarados. Revelar um pede perfil de administrador e fica na *Auditoria*.
- Cada pedido que muda algo fica na *Auditoria*, com o nome da conta.
- Uma rota pode mudar de uma versão para outra. Quando isso quebrar algo, o primeiro número da versão muda e o [CHANGELOG](../CHANGELOG.md) diz o quê.

## 4. Sem login

- `GET /healthz` diz se o painel está de pé, e `GET /readyz`, se ele está pronto (banco, cofre e disco). Servem para um monitor de fora.
- `GET /metrics` é do Prometheus e pede o token de métricas.
- Os webhooks do GitHub, do GitLab e do Alertmanager conferem a assinatura ou o token de cada pedido.

## 5. Todas as rotas

*Perfil mínimo* é quem pode usar. *Contas de organização* diz se quem é de uma organização também pode, e sempre só com o que é dela.

<!-- rotas: gerado por python -m panel.apidoc, não edite daqui até a próxima marca -->

### Login, conta própria, usuários e acesso

| Pedido | Perfil mínimo | Contas de organização |
|---|---|---|
| `GET /api/me` | Só leitura | sim |
| `GET /api/auth/config` | Pública | não se aplica |
| `GET /api/auth/captcha` | Pública | não se aplica |
| `POST /api/login/mfa` | Pública | não se aplica |
| `POST /api/login/otp` | Pública | não se aplica |
| `POST /api/login/otp/resend` | Pública | não se aplica |
| `GET /api/access/invites` | Administrador | não |
| `POST /api/access/invites` | Administrador | não |
| `POST /api/access/invites/remove` | Administrador | não |
| `POST /api/auth/google/start` | Pública | não se aplica |
| `GET /api/auth/google/callback` | Pública | não se aplica |
| `POST /api/auth/google/finish` | Pública | não se aplica |
| `POST /api/auth/forgot` | Pública | não se aplica |
| `POST /api/auth/reset/check` | Pública | não se aplica |
| `POST /api/auth/reset` | Pública | não se aplica |
| `POST /api/auth/verify-email` | Pública | não se aplica |
| `GET /api/auth/settings` | Administrador | não |
| `PUT /api/auth/settings` | Administrador | não |
| `POST /api/users/{name}/reset-link` | Administrador | não |
| `PUT /api/me/prefs` | Só leitura | sim |
| `POST /api/me/screens` | Só leitura | sim |
| `GET /api/me/profile` | Só leitura | sim |
| `PUT /api/me/email` | Só leitura | sim |
| `POST /api/me/google/unlink` | Só leitura | sim |
| `GET /api/me/2fa` | Só leitura | sim |
| `POST /api/me/2fa/setup` | Só leitura | sim |
| `POST /api/me/2fa/enable` | Só leitura | sim |
| `POST /api/me/2fa/disable` | Só leitura | sim |
| `POST /api/me/2fa/recovery` | Só leitura | sim |
| `GET /api/me/sessions` | Só leitura | sim |
| `DELETE /api/me/sessions/{sid}` | Só leitura | sim |
| `POST /api/me/sessions/revoke-others` | Só leitura | sim |
| `POST /api/users/{name}/2fa/reset` | Administrador | não |
| `POST /api/users/{name}/sessions/revoke` | Administrador | não |
| `GET /api/users` | Administrador | não |
| `POST /api/users` | Administrador | não |
| `PATCH /api/users/{name}` | Administrador | não |
| `POST /api/me/password` | Só leitura | sim |
| `POST /api/tokens` | Desenvolvedor | sim |
| `GET /api/tokens` | Desenvolvedor | sim |

### Aplicações: cadastro, deploys, variáveis, versões, jobs, previews e terminal

| Pedido | Perfil mínimo | Contas de organização |
|---|---|---|
| `GET /api/apps` | Só leitura | sim |
| `POST /api/apps` | Desenvolvedor | não |
| `GET /api/tags` | Só leitura | não |
| `GET /api/apps/{id}/duplicate-plan` | Desenvolvedor | não |
| `POST /api/apps/{id}/duplicate` | Desenvolvedor | não |
| `POST /api/org/apps` | Desenvolvedor | só o Responsável |
| `GET /api/apps/{id}` | Só leitura | sim |
| `GET /api/apps/{id}/logo` | Só leitura | sim |
| `PUT /api/apps/{id}/logo` | Desenvolvedor | sim |
| `DELETE /api/apps/{id}/logo` | Desenvolvedor | sim |
| `PATCH /api/apps/{id}` | Desenvolvedor | sim |
| `DELETE /api/apps/{id}` | Administrador | não |
| `POST /api/apps/{id}/deploy` | Desenvolvedor | sim |
| `POST /api/apps/{id}/base-update` | Desenvolvedor | sim |
| `DELETE /api/apps/{id}/queue` | Desenvolvedor | sim |
| `POST /api/apps/{id}/queue/now` | Desenvolvedor | sim |
| `POST /api/apps/{id}/rollback` | Desenvolvedor | sim |
| `PUT /api/apps/{id}/lan` | Administrador | não |
| `POST /api/apps/{id}/deployments/{did}/cancel` | Desenvolvedor | sim |
| `POST /api/apps/{id}/restart` | Desenvolvedor | sim |
| `POST /api/apps/{id}/stop` | Desenvolvedor | sim |
| `POST /api/apps/{id}/start` | Desenvolvedor | sim |
| `GET /api/apps/{id}/services` | Só leitura | sim |
| `POST /api/apps/{id}/scale` | Desenvolvedor | não |
| `POST /api/deployments/{id}/approve` | Administrador | não |
| `POST /api/deployments/{id}/reject` | Administrador | não |
| `GET /api/apps/{id}/summary` | Só leitura | sim |
| `GET /api/apps/{id}/deployments` | Só leitura | sim |
| `GET /api/deployments/{id}/history` | Só leitura | sim |
| `GET /api/deployments/{id}` | Só leitura | sim |
| `POST /api/deployments/{id}/fix` | Desenvolvedor | sim |
| `POST /api/deployments/{id}/ai-fix` | Desenvolvedor | não |
| `GET /api/apps/{id}/changes` | Só leitura | não |
| `POST /api/apps/{id}/dependencies` | Desenvolvedor | não |
| `PUT /api/apps/{id}/dependencies` | Desenvolvedor | não |
| `GET /api/apps/{id}/env` | Só leitura | sim |
| `PUT /api/apps/{id}/env` | Desenvolvedor | sim |
| `GET /api/apps/{id}/env/history` | Só leitura | sim |
| `GET /api/apps/{id}/logs` | Desenvolvedor | sim |
| `PUT /api/apps/{id}/domains` | Desenvolvedor | não |
| `PUT /api/apps/{id}/maintenance` | Desenvolvedor | sim |
| `GET /api/apps/{id}/visits` | Só leitura | sim |
| `PUT /api/apps/{id}/access` | Desenvolvedor | não |
| `GET /api/apps/{id}/domain-check` | Desenvolvedor | não |
| `GET /api/apps/{id}/versions` | Só leitura | sim |
| `GET /api/apps/{id}/rollback-plan` | Só leitura | sim |
| `POST /api/apps/{id}/commit-deploy` | Desenvolvedor | sim |
| `POST /api/apps/{id}/check` | Desenvolvedor | sim |
| `GET /api/apps/{id}/pipeline-code` | Só leitura | não |
| `POST /api/pipeline-code/check` | Só leitura | não |
| `PUT /api/apps/{id}/pipeline-code` | Desenvolvedor | não |
| `GET /api/pipeline-defaults` | Só leitura | não |
| `PUT /api/pipeline-defaults` | Administrador | não |
| `POST /api/pipeline-defaults/code` | Só leitura | não |
| `POST /api/pipeline-defaults/preview` | Administrador | não |
| `POST /api/pipeline-defaults/follow` | Administrador | não |
| `GET /api/deployments/{id}/diagnosis` | Só leitura | sim |
| `POST /api/deployments/{id}/diagnosis` | Desenvolvedor | não |
| `GET /api/apps/{id}/jobs` | Só leitura | sim |
| `POST /api/apps/{id}/jobs/run` | Desenvolvedor | sim |
| `GET /api/jobs/runs/{id}` | Só leitura | sim |
| `POST /api/cron/preview` | Só leitura | não |
| `GET /api/apps/{id}/tests` | Só leitura | sim |
| `POST /api/apps/{id}/tests` | Desenvolvedor | não |
| `PUT /api/apps/{id}/tests/{tid}` | Desenvolvedor | não |
| `DELETE /api/apps/{id}/tests/{tid}` | Desenvolvedor | não |
| `POST /api/apps/{id}/tests/found` | Desenvolvedor | não |
| `POST /api/apps/{id}/tests/adopt` | Desenvolvedor | não |
| `POST /api/apps/{id}/tests/run` | Desenvolvedor | não |
| `POST /api/apps/{id}/tests/{tid}/run` | Desenvolvedor | não |
| `GET /api/apps/{id}/test-runs/{rid}` | Só leitura | sim |
| `POST /api/apps/{id}/test-runs/{rid}/cancel` | Desenvolvedor | não |
| `GET /api/apps/{id}/environments` | Só leitura | sim |
| `POST /api/apps/{id}/environments/test` | Desenvolvedor | não |
| `PATCH /api/apps/{id}/environments/test` | Desenvolvedor | não |
| `DELETE /api/apps/{id}/environments/test` | Administrador | não |
| `GET /api/apps/{id}/promote-plan` | Só leitura | sim |
| `POST /api/apps/{id}/promote` | Desenvolvedor | sim |
| `GET /api/apps/{id}/previews` | Só leitura | não |
| `PUT /api/apps/{id}/previews` | Desenvolvedor | não |
| `POST /api/apps/{id}/previews/sync` | Desenvolvedor | não |
| `DELETE /api/previews/{id}` | Desenvolvedor | não |
| `GET /api/starters` | Só leitura | não |
| `GET /api/starters/{id}/files` | Só leitura | não |
| `GET /api/starters/{id}/zip` | Só leitura | não |
| `POST /api/starters/{id}/create` | Desenvolvedor | não |
| `GET /api/actions/preview` | Só leitura | não |
| `POST /api/actions/execute` | Só leitura | não |
| `GET /api/deployments/{id}/sbom` | Só leitura | não |
| `POST /api/apps/{id}/net-check` | Desenvolvedor | não |
| `GET /api/templates` | Só leitura | não |
| `GET /api/env-groups` | Só leitura | não |
| `POST /api/env-groups` | Desenvolvedor | não |
| `PUT /api/env-groups/{id}` | Desenvolvedor | não |
| `DELETE /api/env-groups/{id}` | Administrador | não |
| `POST /api/apps/{id}/env-groups/{gid}` | Desenvolvedor | não |
| `DELETE /api/apps/{id}/env-groups/{gid}` | Desenvolvedor | não |
| `GET /api/apps/{id}/env-sources` | Só leitura | não |
| `PUT /api/apps/{id}/volumes` | Desenvolvedor | não |
| `GET /api/apps/{id}/export` | Desenvolvedor | não |
| `POST /api/apps/import` | Desenvolvedor | não |
| `GET /api/export` | Administrador | não |
| `GET /api/terminal` | Administrador | não |
| `PUT /api/terminal` | Administrador | não |
| `POST /api/terminal/sessions/{sid}/kill` | Administrador | não |
| `GET /api/terminal/sessions/{sid}/text` | Administrador | não |
| `GET /api/terminal/sessions/{sid}/cast` | Administrador | não |
| `GET /api/apps/{id}/terminal` | Só leitura | não |
| `PUT /api/apps/{id}/terminal` | Administrador | não |
| `POST /api/apps/{id}/terminal/ticket` | Administrador | não |

### Bancos de dados, backups e locais de armazenamento

| Pedido | Perfil mínimo | Contas de organização |
|---|---|---|
| `GET /api/apps/{id}/databases` | Só leitura | não |
| `POST /api/apps/{id}/databases` | Desenvolvedor | não |
| `POST /api/apps/{id}/databases/needed` | Desenvolvedor | não |
| `DELETE /api/apps/{id}/databases/{dbid}` | Desenvolvedor | não |
| `GET /api/databases` | Só leitura | não |
| `POST /api/databases` | Desenvolvedor | não |
| `GET /api/databases/versions` | Só leitura | não |
| `GET /api/databases/{id}/page` | Só leitura | não |
| `POST /api/databases/{id}/rows` | Administrador | não |
| `POST /api/databases/{id}/query` | Administrador | não |
| `POST /api/databases/{id}/password` | Administrador | não |
| `POST /api/databases/{id}/import` | Administrador | não |
| `POST /api/databases/{id}/backup` | Desenvolvedor | não |
| `GET /api/databases/{id}` | Só leitura | não |
| `PUT /api/databases/{id}` | Administrador | não |
| `POST /api/databases/{id}/action` | Desenvolvedor | não |
| `POST /api/databases/{id}/version` | Administrador | não |
| `GET /api/databases/{id}/minute` | Desenvolvedor | não |
| `PUT /api/databases/{id}/minute` | Administrador | não |
| `POST /api/databases/{id}/minute` | Administrador | não |
| `GET /api/databases/{id}/logs` | Desenvolvedor | não |
| `POST /api/databases/{id}/reveal` | Administrador | não |
| `DELETE /api/databases/{id}` | Administrador | não |
| `GET /api/storage` | Só leitura | não |
| `GET /api/storage/discover` | Administrador | não |
| `POST /api/storage` | Administrador | não |
| `POST /api/storage/check` | Administrador | não |
| `POST /api/storage/{id}/folder` | Administrador | não |
| `DELETE /api/storage/{id}` | Administrador | não |
| `GET /api/backups` | Só leitura | não |
| `POST /api/backups/panel` | Administrador | não |
| `PUT /api/backups/panel/policy` | Administrador | não |
| `PUT /api/backups/volumes/policy` | Administrador | não |
| `POST /api/backups/test` | Administrador | não |
| `PUT /api/backups/test/policy` | Administrador | não |
| `GET /api/services/{id}/backup` | Administrador | não |
| `PUT /api/services/{id}/backup` | Administrador | não |
| `POST /api/services/{id}/backup` | Administrador | não |
| `GET /api/offsite` | Administrador | não |
| `PUT /api/offsite` | Administrador | não |
| `DELETE /api/offsite` | Administrador | não |
| `POST /api/offsite/send` | Administrador | não |
| `POST /api/offsite/kit` | Administrador | não |
| `GET /api/offsite/files` | Administrador | não |
| `POST /api/offsite/fetch` | Administrador | não |
| `GET /api/rebuild` | Administrador | não |
| `POST /api/rebuild` | Administrador | não |
| `PUT /api/databases/{id}/backup-policy` | Desenvolvedor | não |
| `POST /api/apps/{id}/backup-volumes` | Desenvolvedor | não |
| `GET /api/backups/{id}/download` | Administrador | não |
| `POST /api/backups/{id}/restore` | Administrador | não |
| `DELETE /api/backups/{id}` | Administrador | não |

### Arquivos das pastas guardadas

| Pedido | Perfil mínimo | Contas de organização |
|---|---|---|
| `GET /api/files/{kind}/{id}` | Administrador | não |
| `GET /api/files/{kind}/{id}/list` | Administrador | não |
| `GET /api/files/{kind}/{id}/text` | Administrador | não |
| `GET /api/files/{kind}/{id}/download` | Administrador | não |
| `POST /api/files/{kind}/{id}/upload` | Administrador | não |

### Catálogo de aplicações prontas e serviços instalados

| Pedido | Perfil mínimo | Contas de organização |
|---|---|---|
| `GET /api/catalog` | Só leitura | não |
| `GET /api/catalog/page` | Só leitura | não |
| `GET /api/catalog/installed` | Só leitura | não |
| `GET /api/catalog/settings` | Administrador | não |
| `PUT /api/catalog/settings` | Administrador | não |
| `GET /api/catalog/sources` | Administrador | não |
| `POST /api/catalog/sources` | Administrador | não |
| `DELETE /api/catalog/sources/{id}` | Administrador | não |
| `POST /api/catalog/sources/{id}/refresh` | Administrador | não |
| `GET /api/catalog/items/{id}` | Só leitura | não |
| `GET /api/catalog/logo/{id}` | Só leitura | não |
| `POST /api/catalog/items/{id}/install` | Administrador | não |
| `GET /api/catalog/installs` | Administrador | não |
| `POST /api/catalog/installs` | Administrador | não |
| `GET /api/catalog/installs/{id}` | Administrador | não |
| `POST /api/catalog/installs/{id}/cancel` | Administrador | não |
| `POST /api/catalog/installs/{id}/retry` | Administrador | não |
| `DELETE /api/catalog/installs/{id}` | Administrador | não |
| `GET /api/services` | Só leitura | não |
| `GET /api/services/on-air` | Só leitura | não |
| `POST /api/services/{id}/action` | Administrador | não |
| `POST /api/services/{id}/expose` | Administrador | não |
| `POST /api/services/{id}/port` | Administrador | não |
| `POST /api/services/{id}/domain` | Administrador | não |
| `GET /api/services/{id}/domain-check` | Administrador | não |
| `POST /api/services/{id}/move` | Administrador | não |
| `POST /api/services/updates` | Administrador | não |
| `POST /api/services/{id}/update` | Administrador | não |
| `GET /api/services/{id}/logs` | Administrador | não |
| `POST /api/services/{id}/reveal` | Administrador | não |
| `DELETE /api/services/{id}` | Administrador | não |

### Servidores, clusters, proxy, Docker e diagrama

| Pedido | Perfil mínimo | Contas de organização |
|---|---|---|
| `GET /api/servers` | Só leitura | não |
| `POST /api/servers` | Administrador | não |
| `POST /api/servers/{id}/check` | Desenvolvedor | não |
| `GET /api/servers/{id}/page` | Desenvolvedor | não |
| `PUT /api/servers/{id}` | Administrador | não |
| `DELETE /api/servers/{id}` | Administrador | não |
| `GET /api/proxy` | Só leitura | não |
| `PUT /api/proxy` | Administrador | não |
| `POST /api/tunnel/zones` | Administrador | não |
| `POST /api/tunnel` | Administrador | não |
| `DELETE /api/tunnel` | Administrador | não |
| `POST /api/tunnel/take` | Administrador | não |
| `GET /api/network/ports` | Só leitura | não |
| `PUT /api/network/expected` | Administrador | não |
| `GET /api/network/settings` | Só leitura | não |
| `PUT /api/network/settings` | Administrador | não |
| `PUT /api/network/lan` | Administrador | não |
| `GET /api/network/domains` | Só leitura | não |
| `GET /api/network/networks` | Só leitura | não |
| `POST /api/network/networks` | Administrador | não |
| `GET /api/network/networks/{name}` | Só leitura | não |
| `DELETE /api/network/networks/{name}` | Administrador | não |
| `POST /api/network/networks/{name}/connect` | Administrador | não |
| `POST /api/network/networks/{name}/disconnect` | Administrador | não |
| `GET /api/build-cache` | Desenvolvedor | não |
| `POST /api/build-cache` | Administrador | não |
| `GET /api/image-publish` | Desenvolvedor | não |
| `POST /api/image-publish` | Administrador | não |
| `GET /api/diagram` | Só leitura | não |
| `GET /api/docker` | Só leitura | não |
| `POST /api/docker/{name}/action` | Desenvolvedor | não |
| `GET /api/docker/{name}/logs` | Desenvolvedor | não |
| `GET /api/docker/{name}/limits` | Só leitura | não |
| `PUT /api/docker/{name}/limits` | Administrador | não |
| `POST /api/clusters` | Administrador | não |
| `GET /api/dockerhub` | Administrador | não |
| `PUT /api/dockerhub` | Administrador | não |
| `DELETE /api/dockerhub/login` | Administrador | não |
| `POST /api/dockerhub/test` | Administrador | não |

### Ansible, infraestrutura como código e migração para a AWS

| Pedido | Perfil mínimo | Contas de organização |
|---|---|---|
| `GET /api/infra` | Desenvolvedor | não |
| `POST /api/infra` | Administrador | não |
| `GET /api/infra/{id}` | Desenvolvedor | não |
| `DELETE /api/infra/{id}` | Administrador | não |
| `PUT /api/infra/{id}/vars` | Administrador | não |
| `POST /api/infra/{id}/action` | Desenvolvedor | não |
| `GET /api/infra/{id}/runs` | Desenvolvedor | não |
| `GET /api/infra/runs/{id}` | Desenvolvedor | não |
| `GET /api/infra/{id}/file` | Desenvolvedor | não |
| `GET /api/infra/{id}/resources` | Desenvolvedor | não |
| `GET /api/ansible` | Só leitura | não |
| `POST /api/ansible/runs` | Desenvolvedor | não |
| `GET /api/ansible/config` | Só leitura | não |
| `PUT /api/ansible/config` | Administrador | não |
| `POST /api/ansible/config/validate` | Só leitura | não |
| `POST /api/ansible/config/preset` | Administrador | não |
| `GET /api/ansible/preview` | Só leitura | não |
| `GET /api/ansible/versions` | Só leitura | não |
| `POST /api/ansible/versions/{id}/restore` | Administrador | não |
| `POST /api/ansible/import-servers` | Administrador | não |
| `PUT /api/ansible/secrets` | Administrador | não |
| `POST /api/ansible/secrets/generate` | Administrador | não |
| `GET /api/ansible/secrets/{key}` | Administrador | não |
| `POST /api/ansible/start` | Desenvolvedor | não |
| `GET /api/ansible/jobs` | Só leitura | não |
| `GET /api/ansible/jobs/{id}` | Só leitura | não |
| `POST /api/ansible/jobs/{id}/cancel` | Desenvolvedor | não |
| `GET /api/ansible/repos` | Só leitura | não |
| `POST /api/ansible/repos` | Administrador | não |
| `PUT /api/ansible/repos/{id}` | Administrador | não |
| `DELETE /api/ansible/repos/{id}` | Administrador | não |
| `GET /api/ansible/repos/{id}/news` | Administrador | não |
| `POST /api/ansible/repos/{id}/sync` | Administrador | não |
| `GET /api/ansible/repos/{id}/file` | Desenvolvedor | não |
| `PUT /api/ansible/repos/{id}/file` | Administrador | não |
| `DELETE /api/ansible/repos/{id}/file` | Administrador | não |
| `POST /api/ansible/check` | Desenvolvedor | não |
| `GET /api/ansible/tasks` | Só leitura | não |
| `POST /api/ansible/tasks` | Administrador | não |
| `PUT /api/ansible/tasks/{id}` | Administrador | não |
| `DELETE /api/ansible/tasks/{id}` | Administrador | não |
| `POST /api/ansible/tasks/{id}/run` | Desenvolvedor | não |
| `POST /api/ansible/tasks/{id}/schedule` | Administrador | não |
| `GET /api/migration` | Administrador | não |
| `PUT /api/migration/settings` | Administrador | não |
| `POST /api/migration/probe` | Administrador | não |
| `GET /api/migration/inventory` | Administrador | não |
| `GET /api/migration/estimate` | Administrador | não |
| `POST /api/migration/plans` | Administrador | não |
| `GET /api/migration/runs/{id}` | Administrador | não |
| `POST /api/migration/runs/{id}/execute` | Administrador | não |
| `POST /api/migration/runs/{id}/verify` | Administrador | não |
| `POST /api/migration/runs/{id}/cutover` | Administrador | não |
| `POST /api/migration/runs/{id}/rollback` | Administrador | não |
| `DELETE /api/migration/runs/{id}` | Administrador | não |
| `GET /api/migration/runs/{id}/report` | Administrador | não |

### Política de segurança, verificações e auditoria

| Pedido | Perfil mínimo | Contas de organização |
|---|---|---|
| `GET /api/security/policy` | Administrador | não |
| `PUT /api/security/policy` | Administrador | não |
| `GET /api/security/password-policy` | Só leitura | sim |
| `POST /api/security/password-policy` | Administrador | não |
| `GET /api/secops/overview` | Só leitura | não |
| `GET /api/secops/policy` | Só leitura | não |
| `PUT /api/secops/policy` | Administrador | não |
| `GET /api/apps/{id}/security-policy` | Só leitura | não |
| `PUT /api/apps/{id}/security-policy` | Administrador | não |
| `GET /api/secops/waivers` | Só leitura | não |
| `POST /api/secops/waivers` | Administrador | não |
| `DELETE /api/secops/waivers/{id}` | Administrador | não |
| `GET /api/secops/registries` | Administrador | não |
| `POST /api/secops/registries` | Administrador | não |
| `PATCH /api/secops/registries/{id}` | Administrador | não |
| `POST /api/secops/registries/{id}/test` | Administrador | não |
| `DELETE /api/secops/registries/{id}` | Administrador | não |
| `GET /api/secops/seccomp` | Administrador | não |
| `PUT /api/secops/seccomp/{name}` | Administrador | não |
| `DELETE /api/secops/seccomp/{name}` | Administrador | não |
| `GET /api/apps/{id}/artifacts` | Só leitura | não |
| `POST /api/apps/{id}/artifacts/verify` | Desenvolvedor | não |
| `GET /api/secops/host` | Administrador | não |
| `GET /api/secops/runtime` | Administrador | não |
| `POST /api/secops/rotate-master-key` | Administrador | não |
| `GET /api/security` | Só leitura | não |
| `GET /api/audit` | Administrador | não |
| `GET /api/audit/info` | Administrador | não |
| `GET /api/audit/export` | Administrador | não |
| `GET /api/audit/retention` | Administrador | não |
| `PUT /api/audit/retention` | Administrador | não |
| `GET /api/checks` | Só leitura | não |
| `POST /api/checks/run` | Desenvolvedor | não |
| `POST /api/checks/rescan` | Desenvolvedor | não |
| `PUT /api/checks/allowed-ports` | Administrador | não |

### GitHub, GitLab, webhooks, histórico de commits e CI

| Pedido | Perfil mínimo | Contas de organização |
|---|---|---|
| `GET /api/apps/{id}/history` | Só leitura | sim |
| `GET /api/apps/{id}/history/{sha}` | Só leitura | sim |
| `POST /api/apps/{id}/history-sync` | Desenvolvedor | sim |
| `GET /api/apps/{id}/commits` | Só leitura | sim |
| `GET /api/apps/{id}/webhook` | Desenvolvedor | não |
| `POST /api/apps/{id}/webhook` | Administrador | não |
| `POST /api/apps/{id}/webhook/remove` | Administrador | não |
| `GET /api/apps/{id}/ci` | Só leitura | sim |
| `GET /api/apps/{id}/ci/{run}` | Só leitura | sim |
| `GET /api/apps/{id}/ci-log/{job}` | Só leitura | sim |
| `GET /api/github` | Só leitura | não |
| `PUT /api/github` | Administrador | não |
| `GET /api/languages` | Desenvolvedor | não |
| `POST /api/languages` | Administrador | não |
| `PUT /api/languages/{id}` | Administrador | não |
| `DELETE /api/languages/{id}` | Administrador | não |
| `GET /api/git/repos` | Desenvolvedor | não |
| `PUT /api/git/account` | Administrador | não |
| `GET /api/github/app` | Administrador | não |
| `POST /api/github/app` | Administrador | não |
| `DELETE /api/github/app` | Administrador | não |
| `GET /api/github/app/created` | Pública | não se aplica |
| `GET /api/github/app/installed` | Pública | não se aplica |
| `POST /api/github/test` | Administrador | não |
| `POST /api/webhooks/github/{id}` | Pública | não se aplica |
| `POST /api/webhooks/gitlab/{id}` | Pública | não se aplica |

### Visão geral, métricas, alertas, saúde e notificações

| Pedido | Perfil mínimo | Contas de organização |
|---|---|---|
| `GET /api/overview` | Só leitura | sim |
| `GET /api/notifications` | Administrador | não |
| `PUT /api/notifications` | Administrador | não |
| `POST /api/notifications/test` | Administrador | não |
| `POST /api/notifications/telegram/chats` | Administrador | não |
| `GET /api/apps/{id}/usage` | Só leitura | sim |
| `PUT /api/apps/{id}/alert-limits` | Desenvolvedor | não |
| `GET /api/usage` | Só leitura | não |
| `GET /api/apps/{id}/metrics` | Só leitura | sim |
| `GET /healthz` | Pública | não se aplica |
| `GET /readyz` | Pública | não se aplica |
| `GET /metrics` | Pública | não se aplica |
| `GET /api/monitoring` | Só leitura | não |
| `GET /api/monitoring/visits` | Só leitura | não |
| `GET /api/monitoring/stack` | Só leitura | não |
| `GET /api/monitoring/versions` | Administrador | não |
| `POST /api/monitoring/versions` | Administrador | não |
| `GET /api/monitoring/power` | Desenvolvedor | não |
| `POST /api/monitoring/power` | Administrador | não |
| `DELETE /api/monitoring/power` | Administrador | não |
| `GET /api/monitoring/grafana-password` | Administrador | não |
| `GET /api/logs/search` | Desenvolvedor | não |
| `GET /api/logs/around` | Desenvolvedor | não |
| `GET /api/heartbeat` | Administrador | não |
| `PUT /api/heartbeat` | Administrador | não |
| `DELETE /api/heartbeat` | Administrador | não |
| `GET /api/alerts` | Só leitura | não |
| `PUT /api/alerts/thresholds` | Administrador | não |
| `POST /api/alertmanager/webhook` | Pública | não se aplica |
| `GET /api/inbox` | Só leitura | sim |
| `GET /api/inbox/count` | Só leitura | sim |
| `POST /api/inbox/read` | Só leitura | sim |
| `DELETE /api/inbox` | Administrador | não |

### Configurações da plataforma, marca, atualização, IA, diagnóstico e clientes

| Pedido | Perfil mínimo | Contas de organização |
|---|---|---|
| `GET /api/update` | Administrador | não |
| `PUT /api/update/channel` | Administrador | não |
| `POST /api/update/check` | Administrador | não |
| `POST /api/update/apply` | Administrador | não |
| `POST /api/update/rollback` | Administrador | não |
| `GET /api/search` | Só leitura | sim |
| `GET /api/search/containers` | Só leitura | não |
| `GET /api/search/catalog` | Administrador | não |
| `GET /api/doctor` | Desenvolvedor | não |
| `GET /api/doctor/tools` | Administrador | não |
| `POST /api/doctor/tools` | Administrador | não |
| `GET /api/about` | Só leitura | sim |
| `GET /api/onboarding` | Só leitura | sim |
| `POST /api/onboarding/seen` | Só leitura | sim |
| `POST /api/repo/inspect` | Desenvolvedor | só o Responsável |
| `POST /api/projects` | Desenvolvedor | não |
| `POST /api/onboarding/dismiss` | Administrador | não |
| `GET /api/readiness` | Só leitura | não |
| `GET /api/clients` | Desenvolvedor | não |
| `POST /api/clients` | Administrador | não |
| `PUT /api/clients/{id}` | Administrador | não |
| `DELETE /api/clients/{id}` | Administrador | não |
| `POST /api/clients/{id}/rotate` | Administrador | não |
| `GET /api/clients/{id}/network` | Administrador | não |
| `PUT /api/clients/{id}/network` | Administrador | não |
| `POST /api/clients/{id}/members` | Administrador | não |
| `PATCH /api/clients/{id}/members/{name}` | Administrador | não |
| `POST /api/clients/{id}/members/{name}/link` | Administrador | não |
| `GET /api/org` | Só leitura | sim |
| `POST /api/org/members` | Desenvolvedor | só o Responsável |
| `PATCH /api/org/members/{name}` | Desenvolvedor | só o Responsável |
| `POST /api/org/members/{name}/link` | Desenvolvedor | só o Responsável |
| `GET /api/clients/{id}/usage` | Desenvolvedor | não |
| `GET /api/clients/{id}/usage.csv` | Desenvolvedor | não |
| `GET /api/clients/{id}/notices` | Só leitura | não |
| `POST /api/clients/{id}/notices` | Administrador | não |
| `PUT /api/clients/{id}/notices/{nid}` | Administrador | não |
| `DELETE /api/clients/{id}/notices/{nid}` | Administrador | não |
| `GET /api/public/status/{key}` | Pública | não se aplica |
| `GET /api/ai` | Administrador | não |
| `PUT /api/ai` | Administrador | não |
| `POST /api/ai/test` | Administrador | não |
| `PUT /api/ai/use` | Administrador | não |
| `PUT /api/ai/providers/{id}` | Administrador | não |
| `DELETE /api/ai/providers/{id}/key` | Administrador | não |
| `POST /api/ai/providers/{id}/test` | Administrador | não |
| `GET /api/settings` | Só leitura | não |
| `PUT /api/settings` | Administrador | não |
| `GET /api/clock` | Só leitura | não |
| `PUT /api/clock` | Administrador | não |
| `GET /api/brand` | Pública | não se aplica |
| `PUT /api/brand` | Administrador | não |
| `PUT /api/brand/logo` | Administrador | não |
| `DELETE /api/brand/logo` | Administrador | não |
| `POST /api/brand/reset` | Administrador | não |

### Cofres externos de segredos: conexões, busca de itens e o cofre hospedado pelo painel

| Pedido | Perfil mínimo | Contas de organização |
|---|---|---|
| `GET /api/vaults` | Só leitura | não |
| `POST /api/vaults` | Administrador | não |
| `POST /api/vaults/install` | Administrador | não |
| `PUT /api/vaults/{id}` | Administrador | não |
| `DELETE /api/vaults/{id}` | Administrador | não |
| `POST /api/vaults/{id}/check` | Administrador | não |
| `GET /api/vaults/{id}/items` | Desenvolvedor | não |
| `GET /api/vaults/{id}/fields` | Desenvolvedor | não |
| `POST /api/vaults/{id}/hosted/{action}` | Administrador | não |
| `POST /api/apps/{id}/vault/move` | Desenvolvedor | não |
| `GET /api/apps/{id}/vault/check` | Desenvolvedor | não |

<!-- fim das rotas -->
