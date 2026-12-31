# Como trabalhar neste repositório (grupo de 4)

- **Branch principal:** `main`, com o que já foi conferido na `develop`. Não apague nem force o envio (`--force`) em nenhuma das duas.
- **Onde o trabalho fica hoje:** na `develop`. A `main` só recebe quando o grupo decidir.
- **Branches de trabalho:** `feature/<tema>`, `fix/<tema>`, `docs/<tema>` — uma pessoa por branch.
- **Commits** curtos no imperativo: `Adiciona rollback manual no painel`.
- **Antes de abrir o PR:** `make test` (e `make fmt` se mexeu em `infra/tofu`).
- **Regra de negócio nova:** vai na área certa de `panel/areas.py`. Precisa de outra área? Chame por `self.p.<área>` e declare em `needs` (manual, capítulo 3).
- **Tipos:** toda função nova do painel diz o que devolve (`-> dict[str, Any]`), e código novo das telas escreve o tipo. `make types` e `make check-ui` conferem.
- **Revisão:** pelo menos 1 colega aprova. O pipeline roda sozinho no PR.
- **Tarefas:** abra uma *Issue* com o modelo "Tarefa" e ligue ao quadro Kanban (GitHub Projects).
- **Documentação:** o que muda para quem usa entra no [manual](docs/MANUAL-DA-PLATAFORMA.md) e no [CHANGELOG](CHANGELOG.md). Se criar ou mudar uma rota, rode `python -m panel.apidoc`.
- **Mudança no banco do painel:** entra no fim de `STEPS`, em `panel/migrations.py`, com o próximo número. O que já saiu em uma versão não se edita (manual, capítulo 50).
