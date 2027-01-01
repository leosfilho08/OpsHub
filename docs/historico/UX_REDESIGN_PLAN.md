# Reestruturação de UX/UI da Opsteira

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

Retrato de antes da reestruturação. O que mudou está na seção 7.

### Inconsistências visuais
1. **Cinco temas empilhados.** `style.css` (vidro), `theme.css`, `opsteira.css`, `dio.css` e `ui.css` se sobrescrevem, com 81 `!important` nesses arquivos. Botões, abas e cartões são redefinidos em até cinco lugares, e restos dos temas antigos vazam (exemplo: cartões cinza-claro em Nova aplicação e em Verificações).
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

Referência visual: a linguagem do Linear no tema escuro, com a identidade da Opsteira. Valores, componentes, regras e o checklist de todas as páginas estão em [OPSTEIRA_DESIGN_SYSTEM.md](../../OPSTEIRA_DESIGN_SYSTEM.md).

## 5. Plano por módulo

| Ordem | Módulo | Prioridade | Situação |
|---|---|---|---|
| 1 | Design System global | Crítica | concluído |
| 2 | Layout, menu e navegação | Crítica | concluído |
| 3 | Configurações e Assistente de IA | Crítica | concluído |
| 4 | Usuários e permissões | Alta | concluído |
| 5 | Aplicações e containers | Alta | concluído |
| 6 | Infraestrutura e servidores | Alta | concluído |
| 7 | Monitoramento e segurança | Média | concluído |
| 8 | Integrações e administração | Média | concluído |
| 9 | Revisão geral e testes | Final | concluído |

## 6. Inventário de telas

Operação: Visão geral, Notificações, Aplicações (lista, nova, detalhe com até 14 abas), Containers, Bancos de dados, Backups, Catálogo (4 abas).
Infraestrutura: Servidores, Diagrama, Infraestrutura, Variáveis comuns, Ansible (6 abas), Migração AWS.
Qualidade e segurança: Monitoramento (2 abas), Verificações, Segurança, Cofres de segredos, DevSecOps (6 abas).
Integrações: GitHub e GitLab, Clientes.
Administração: Auditoria, Usuários, Acesso e login, Configurações (7 abas), Diagnóstico.
Fora do menu: login, recuperação de senha, confirmação de ação por link.

## 7. Registro do que foi feito

- 25/12/2026: auditoria concluída (33 endereços abertos no navegador, código das telas e fluxos de credenciais lidos).
- Design System: cinco folhas antigas removidas, seis em camadas no lugar; Inter servida pelo painel; um só conjunto de ícones.
- Navegação: menu lateral que recolhe, com busca (`/`) e menu da conta; caminho de volta nas telas internas; barra inferior no celular.
- Configurações e Assistente de IA: credencial por provedor, mascarada, com teste, troca, remoção, modelo e histórico; 503 não invalida a chave. Mesma peça (`core/credential.js`) nas outras integrações.
- Usuários: tabela com busca e filtros, edição em painel lateral, confirmação ao desativar ou trocar perfil.
- Aplicações, containers, bancos, backups e catálogo: tabelas com menu por linha, limites, vínculos e instalação em painel lateral.
- Infraestrutura: servidores, código, variáveis comuns, Ansible (um título só) e migração refeitos.
- Segurança: DevSecOps, verificações, cofres e monitoramento refeitos.
- Administração: clientes, auditoria, telas de entrada e página pública de status.

### Problemas de funcionamento corrigidos no caminho

- Trocar o provedor de IA apagava a chave do anterior.
- Verificações escondia os achados de containers, servidor e código; agora todos aparecem.
- Na política de segurança, trocar o nível mantinha as opções do nível antigo como exceções, sem avisar.
- A tela Acesso e login podia travar ao se redesenhar.
- Pessoas que não administram recebiam detalhes do token do GitHub que não precisavam ver.
- A opção "Efeitos de vidro e brilho" saiu: não há mais efeito para desligar.

### Pente fino de 25/12/2026

Tela por tela, nos dois temas, com o menu recolhido, no celular e também com o painel vazio:

- Barras de rolagem finas e sem setas. Com uma janela aberta, a página atrás não rola.
- Menus de cabeçalho com nome ("Ações", "Exportar") no lugar dos três pontos.
- Textos que citam outra tela viram link. Vários apontavam para abas que não existem mais, como "Configurações, Git".
- Situação dos containers em português, números com vírgula, singular e plural certos.
- Gráficos com poucos dados desenhavam uma queda até o fim do período que não existiu. Agora a área para na última medida.
- Listas sublinhadas por engano, menus e bolinhas fora de alinhamento e cartões do catálogo com alturas diferentes.
- No celular, a aba atual aparece à vista e a barra de salvar do pipeline não fica mais espremida.

### Visão geral e menu, 25/12/2026

- Menu em seis blocos: Início, Projetos, Acompanhamento, Segurança, Infraestrutura e Administração. Nomes trocados: Verificações virou Verificações automáticas, Segurança virou Situação da segurança, DevSecOps virou Regras de segurança e Infraestrutura virou Infraestrutura como código. Os endereços não mudaram.
- Visão geral em quatro partes: resumo, "Precisa de você" (com o motivo de cada falha), aplicações e atividade recente.

## 8. Validação final

| O que | Resultado |
|---|---|
| `tests/panel` | 1.037 passaram, 2 pulados |
| `tests/ui` (navegador real, com Docker) | 12 passaram |
| Acessibilidade automática (axe, WCAG 2.1 AA) em 47 endereços internos | sem problemas em claro, escuro e alto contraste |
| Rolagem lateral e erros no console | nenhum nos 47 endereços em 390, 768 e 1440 px, nem na amostra de telas em 820 e 1840 px |

### O que ainda pode melhorar

- Testar com serviços reais: chave de IA, GitHub com webhook, e-mail, WhatsApp e domínio com HTTPS.
- Teste com leitor de tela feito por uma pessoa; a conferência automática não cobre tudo.
- As descrições dos aplicativos da comunidade no catálogo continuam em inglês.
