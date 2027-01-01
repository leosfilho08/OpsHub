# Fase 5 — Versões, rollback seguro e código da pipeline

## Aba "Versões e rollback" (por aplicação)
- **Versões disponíveis**: só aparecem versões que já rodaram em produção. Cada linha mostra commit, se os **testes** e a **segurança** passaram naquele pipeline, se a **imagem Docker** ainda existe e se o rollback é **seguro / com avisos / bloqueado**.
- **Ver verificações** (antes de voltar), com ✔ / ⚠ / ✘:
  - imagem existe (✘ se foi removida);
  - testes e segurança do pipeline original;
  - **porta do container mudou** desde aquela versão → ✘ bloqueia;
  - health check mudou → ⚠;
  - variáveis de ambiente removidas desde então → ⚠;
  - **migração de banco** rodou depois daquela versão → ⚠ (opção "fazer backup dos bancos antes de voltar");
  - último backup de cada banco vinculado; servidores das réplicas offline → ✘.
- O servidor **recusa** o rollback se houver ✘ (HTTP 409), mesmo que a interface seja ignorada.
- Durante o rollback: container candidato → health check → troca réplica a réplica → smoke test → volta sozinho se falhar.
- Cada pipeline passa a guardar um **retrato da configuração** (porta, health check, variáveis, etapas), usado nessas comparações.

## Commits
- Lista os commits da branch com a situação: *em produção*, *já publicado*, *validado, não publicado*, *deploy falhou*, *nunca publicado*.
- **Voltar (imagem pronta)**: rollback instantâneo de um commit já publicado.
- **Deploy deste commit**: roda o pipeline **completo** (testes, build, segurança, CI, aprovação, backup, release, health check) para o commit escolhido — o caminho seguro para voltar a uma versão sem imagem.
- **Validar**: roda código, testes, etapas extras, build e segurança de um commit **sem publicar**.

## Código da pipeline e dos testes
Em *Configurar pipeline*, o cartão **Código da pipeline e dos testes (opsteira.toml)**:
- editor com validação enquanto digita (erros por seção/chave, lista de etapas resultante);
- cada erro diz a linha, e clicar leva até ela; **Inserir exemplo** traz etapas prontas;
- **Gerar a partir do formulário** cria o TOML com as escolhas da tela (o que segue a Pipeline padrão sai como comentário);
- depois de salvo, o que o código define aparece travado nos campos do formulário;
- **Salvar código** guarda no painel; vale quando o repositório **não** tem `opsteira.toml` (o arquivo do repositório sempre tem prioridade);
- **Testar agora (sem deploy)**: pipeline de validação (status "validado" / "validação falhou"), não altera a produção nem notifica o GitHub.

Exemplo:
```toml
[app]
port = 3000
health_path = "/health"

[test]
image = "node:22"
command = "npm test"

[[stage]]
name = "lint"
image = "node:22"
command = "npm run lint"
```

## API
`GET /api/apps/{id}/versions` · `GET /api/apps/{id}/rollback-plan?deployment=N` · `POST /api/apps/{id}/rollback {deployment_id, backup_first}` · `POST /api/apps/{id}/commit-deploy {sha, validate_only}` · `POST /api/apps/{id}/check` · `GET|PUT /api/apps/{id}/pipeline-code` · `POST /api/pipeline-code/check`.

## Limites
Testado só com Docker/GitHub simulados. O painel não desfaz migrações de banco: o aviso e o backup prévio existem para isso.
