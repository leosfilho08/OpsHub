# Como trabalhar neste repositório (grupo de 4)

- **Branch principal:** `main` (protegida: só entra por Pull Request com o CI verde).
- **Branches de trabalho:** `feature/<tema>`, `fix/<tema>`, `docs/<tema>` — uma pessoa por branch.
- **Commits** curtos no imperativo: `Adiciona rollback manual no painel`.
- **Antes de abrir o PR:** `make test` (e `make fmt` se mexeu em `infra/tofu`).
- **Revisão:** pelo menos 1 colega aprova. O pipeline roda sozinho no PR.
- **Tarefas:** abra uma *Issue* com o modelo "Tarefa" e ligue ao quadro Kanban (GitHub Projects).
