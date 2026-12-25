# Reestruturação de UX/UI do OpsHub

Documento vivo: diagnóstico, regras do Design System, plano por módulo e o que já foi concluído.
Uma tela só é marcada como concluída depois de funcionar de verdade (backend, console sem erros, computador e celular).

## 1. Como a aplicação é feita

| Camada | O que é |
|---|---|
| Backend | Python, só biblioteca padrão. `panel/service.py` junta os módulos; `panel/routes/` expõe a API; SQLite com segredos cifrados (`panel/vault.py`). |
| Frontend | Módulos ES nativos, sem build e sem framework. `static/js/core/` tem a infraestrutura; `static/js/views/` tem uma tela por arquivo. |
| Sessão | Cookie HttpOnly e token anti-CSRF. Nenhuma credencial fica no `localStorage`. |
| Testes | `tests/panel` (backend e contratos) e `tests/ui` (navegador real com Playwright). |

A arquitetura é boa e será mantida. O problema está na camada visual e em alguns fluxos.

## 2. Diagnóstico

### Inconsistências visuais
1. **Cinco temas empilhados.** `style.css` (vidro), `theme.css`, `opshub.css`, `dio.css` e `ui.css` se sobrescrevem, com 81 `!important` nesses arquivos. Botões, abas e cartões são redefinidos em até cinco lugares, e restos dos temas antigos vazam (exemplo: cartões cinza-claro em Nova aplicação e em Verificações).
2. **Três visuais para abas** (sublinhado, cápsula e caixa) e **dois para indicadores** (cartões soltos e faixa única).
3. **550 estilos escritos direto no JavaScript**, quase todos de margem, cada tela com o seu número.
4. **Símbolos de texto no lugar de ícones** (✓ ✕ ⚠ ⛔ ▶ ⏸ ⬇), que mudam de forma em cada sistema.
5. **Fonte diferente em cada computador**, porque nenhuma é entregue com o painel.

### Navegação
6. Conteúdo limitado a 1320 px e colado à esquerda: em telas largas sobra um vazio à direita.
7. O menu não recolhe; são 25 itens sempre abertos. "Diagnóstico" fica sozinho em um grupo "Outros".
8. Páginas internas (aplicação, pipeline, nova aplicação) não têm caminho de volta.
9. Sair, acessibilidade e perfil disputam o rodapé do menu; o tema fica escondido em Configurações.
10. Ansible mostra dois títulos de página na mesma tela.

### UX funcional
11. **Assistente de IA:** existe uma só chave para todos os provedores, então trocar de provedor apaga a anterior. Provedor, chave, modelo e teste ficam no mesmo formulário. O erro 503 aparece em vermelho, como se a chave estivesse errada.
12. **Credenciais em geral** (GitHub, GitLab, Docker Hub, registries, e-mail, WhatsApp): o campo da chave fica sempre aberto, sem data de atualização, sem resultado do último teste, e em alguns casos sem opção de remover.
13. **Usuários:** cinco botões por linha, perfil trocado direto na tabela e sem confirmação, desativar sem confirmação, sem busca nem filtro.
14. **Containers e bancos:** de quatro a dez botões por item, todos com o mesmo peso.
15. Tabelas sem busca, ordenação ou paginação (exceto Auditoria, que filtra).
16. O botão em andamento vira "…", sem dizer o que está acontecendo, e muda de largura.
17. Estados vazios são só uma frase, sem ação. O carregamento é a palavra "Carregando…".

### Acessibilidade e responsividade
18. A base é boa (foco, leitor de tela, teclado, preferências) e será preservada.
19. As ações por linha, no celular, viram blocos altos de botões.

### Funções que parecem existir, mas estão incompletas
20. Alternar o provedor de IA parece preservar a chave, mas o backend a apaga.
21. O histórico de testes de conexão não existe: só o último resultado é guardado.
22. GitHub e GitLab têm "Testar", mas o resultado some junto com o aviso na tela.

## 3. O que preservar e o que reconstruir

**Preservar:** arquitetura, rotas, API existente, preferências de acessibilidade, dicas, roteador e atualização automática, campo de chave protegido contra preenchimento do navegador, catálogo com andamento da instalação, diagrama, filtros da Auditoria.

**Reconstruir:** folhas de estilo, menu lateral, cabeçalho, abas, tabelas, menus de ação, janelas, estados vazios e de carregamento, gerenciamento de credenciais, Usuários.

**Melhorias de arquitetura:**
- CSS em camadas com papéis claros: `tokens`, `base`, `layout`, `components`, `screens`.
- Componentes com comportamento em `core/ui.js`, `core/table.js` e `core/credential.js`.
- Credencial de IA por provedor, com situação, datas e histórico no backend.

## 4. Design System

- **Princípio:** clareza, consistência e uso acima de efeito. Sem degradês, sem brilho, sem sombra em cartão.
- **Cor:** neutros quase pretos (ou brancos) e um destaque, o da marca. Verde, âmbar, vermelho e azul só comunicam estado.
- **Tipografia:** Inter, entregue com o painel. Escala 12, 13, 14, 16, 20, 24.
- **Espaço:** múltiplos de 4. **Raio:** 6 (selo), 8 (controle), 12 (superfície).
- **Botões:** um primário por contexto; os demais são secundários ou discretos. Destrutivo só dentro de menu ou de confirmação.
- **Linha de tabela:** no máximo uma ação visível e um menu "Mais ações".
- **Estado:** sempre cor **e** texto.
- **Ícones:** um único conjunto de traço em `core/icons.js`. Símbolos de texto não substituem ícones.

## 5. Plano por módulo

| Ordem | Módulo | Prioridade | Situação |
|---|---|---|---|
| 1 | Design System global | Crítica | em andamento |
| 2 | Layout, menu e navegação | Crítica | pendente |
| 3 | Configurações e Assistente de IA | Crítica | pendente |
| 4 | Usuários e permissões | Alta | pendente |
| 5 | Aplicações e containers | Alta | pendente |
| 6 | Infraestrutura e servidores | Alta | pendente |
| 7 | Monitoramento e segurança | Média | pendente |
| 8 | Integrações e administração | Média | pendente |
| 9 | Revisão geral e testes | Final | pendente |

## 6. Inventário de telas

Operação: Visão geral, Notificações, Aplicações (lista, nova, detalhe com até 14 abas), Containers, Bancos de dados, Backups, Catálogo (4 abas).
Infraestrutura: Servidores, Diagrama, Infraestrutura, Variáveis comuns, Ansible (6 abas), Migração AWS.
Qualidade e segurança: Monitoramento (2 abas), Verificações, Segurança, Cofres de segredos, DevSecOps (6 abas).
Integrações: GitHub e GitLab, Clientes.
Administração: Auditoria, Usuários, Acesso e login, Configurações (7 abas), Diagnóstico.
Fora do menu: login, recuperação de senha, confirmação de ação por link.

## 7. Registro do que foi feito

- 25/12/2026: auditoria concluída (33 endereços abertos no navegador, código das telas e fluxos de credenciais lidos).
