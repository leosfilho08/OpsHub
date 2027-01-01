# GitHub e CI/CD

## Subir o projeto
```bash
git init -b main && git add . && git commit -m "Opsteira"
git remote add origin <endereço do repositório>
git push -u origin main
```
Trabalho em grupo: branch por tarefa, Pull Request com revisão de outro integrante, CI verde antes do merge (veja [CONTRIBUTING.md](../../CONTRIBUTING.md)).

## Workflows
- **panel-tests.yml**: testes do painel, da interface e com Docker de verdade, segurança do código e a versão numerada.
- **platform-ci.yml**: validação do OpenTofu, regras do Prometheus e do Grafana e scripts.
- **ansible-ci.yml**: sintaxe, lint e idempotência do Ansible.
- **app-ci-cd.yml** (aplicação de exemplo): testes → build → scan Trivy → imagem no GHCR → **deploy pelo painel** → verificação do resultado.

## Deploy pelo painel a partir do GitHub

Duas formas (use uma):

1. **Webhook** (instantâneo): em *Configurações do repositório → Webhooks* use a URL, o tipo `application/json` e o segredo mostrados em *Aplicação → Configuração → Deploy a cada commit*. O painel precisa estar acessível pela internet (ou por um túnel).
2. **Consulta** (padrão): o painel verifica o repositório a cada 60 s. Não precisa abrir nada.

Para o GitHub Actions acionar o deploy, crie um token de API (`POST /api/tokens` com um usuário dev ou admin, autenticado com o login) e cadastre nos *Secrets* do repositório: `PANEL_URL`, `PANEL_TOKEN` e `PANEL_APP_ID`. O job de deploy chama `POST /api/apps/{id}/deploy` e acompanha `/api/deployments/{id}` até terminar; se o painel fizer rollback, o job falha.

Repositório privado: informe o token do Git na aplicação (fica mascarado na interface e só é revelado a administradores, com registro na auditoria).
