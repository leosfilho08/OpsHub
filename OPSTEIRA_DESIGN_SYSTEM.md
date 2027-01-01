# Opsteira Design System

Como a interface da Opsteira é construída. Leia antes de criar ou mudar uma tela. O plano da reestruturação está no [histórico](docs/historico/UX_REDESIGN_PLAN.md).

## 1. Direção

- **Referência:** a linguagem do Linear no tema escuro (hierarquia, densidade, linhas finas). Não é uma réplica: marca, logo, textos, módulos e funções são da Opsteira.
- **Ferramenta de operação, não vitrine.** A informação vem primeiro e a decoração quase não aparece.
- **Linhas e espaço em vez de caixas.** Um cartão só existe quando agrupa algo que precisa ser lido junto. Listas usam tabela; ajustes usam seção.
- **Uma ação principal por tela e no máximo uma ação visível por linha.** O resto vai para o menu de reticências.
- **Azul é interação.** Verde, âmbar e vermelho só dizem estado, e sempre com texto ou ícone junto.
- **Sem emojis nem símbolos de texto como ícone.** Todos os ícones saem de `ui/src/core/icons.ts`.

## 2. Arquivos

As telas são escritas em TypeScript, em `ui/src/`. `make ui` compila para `panel/static/app/`, que também vai no commit; `make ui-watch` recompila a cada arquivo salvo e `make check-ui` confere os tipos.

| Arquivo | O que tem |
|---|---|
| `panel/static/css/tokens.css` | Cores, fontes, tamanhos, raios e sombras. Único lugar com valores |
| `css/base.css` | Elementos HTML, texto e utilitários de espaço |
| `css/layout.css` | Menu lateral, cabeçalho, caminho de volta, login, barra do celular |
| `css/components.css` | Componentes usados em mais de uma tela |
| `css/screens.css`, `catalog.css`, `diagram.css` | Peças que só existem em uma tela |
| `css/a11y.css` | Opções de acessibilidade da pessoa. Carregada por último |
| `ui/src/core/ui.ts` | Componentes simples e janelas |
| `ui/src/core/table.ts` | Tabela com busca, filtros, ordem e páginas |
| `ui/src/core/credential.ts`, `secret.ts` | Credencial cadastrada e campo de chave |
| `ui/src/core/palette.ts`, `views/search.ts` | Busca rápida: a janela e o que ela encontra |
| `ui/src/core/icons.ts`, `charts.ts`, `layout.ts` | Ícones, gráficos e a moldura do painel |

Sem framework, sem etapa de build e sem dependência nova. A única adição é a fonte Inter, servida pelo próprio painel (licença OFL em `fonts/`).

## 3. Valores

O escuro é o padrão. Claro e automático são escolha da pessoa e usam os mesmos nomes, por `light-dark()`.

| Token | Escuro | Uso |
|---|---|---|
| `--bg` | `#0d0e12` | Fundo da página |
| `--surface` | `#111318` | Cartões e campos |
| `--side` | `#14161b` | Menu lateral |
| `--raised` | `#191c23` | O que flutua: menus, janelas, avisos |
| `--hover-solid` | `#20242d` | Passar o mouse |
| `--line`, `--line2` | `#222630`, `#2f343f` | Divisórias; contorno de campos e botões |
| `--text`, `--muted`, `--faint` | `#e6e8ed`, `#9ba1ad`, `#7f8796` | Texto principal, secundário, auxiliar |
| `--acc-c` | `#3f6ae0` (ou a cor da marca) | Fundo do botão principal |
| `--acc-i` | `#5e8bff` (calculado da marca) | Links, foco, seleção, ícone ativo |
| `--acc-soft` | mistura a 17% | Fundo do item ativo |
| `--src-ci` | `#5cc2d6` | Tom da pipeline do GitHub ou do GitLab (`.src-ci`). A da Opsteira usa a marca (`.src-own`). Sempre com ícone e nome |
| `--green`, `--amber`, `--red`, `--blue` | tons suaves | Só estado |

Dois ajustes sobre a paleta de partida, por contraste (WCAG AA, 4,5:1):

- O texto auxiliar `#6F7785` ficava abaixo do mínimo sobre os fundos escuros. Virou `#7f8796`.
- Texto branco sobre `#5E8BFF` também não passa. O botão principal usa um azul um pouco mais fundo e o `#5E8BFF` fica para links, foco e seleção.

**Tipografia:** Inter. 12 px (rótulos e selos), 13 px (tabelas e apoio), 14 px (texto), 20 px (título da tela). Pesos 400, 500 e 600.
**Espaço:** múltiplos de 4, pelas classes `mt1` a `mt6`, `mb1` a `mb6` e `gap`. **Raio:** 5, 6 e 8 px. **Sombra:** só `--shadow-pop`, no que flutua.
**Movimento:** 120 a 180 ms, só para mostrar de onde algo veio. Respeita "reduzir movimento" do sistema e da tela Acessibilidade.

## 4. Componentes

| Precisa de | Use |
|---|---|
| Chave liga e desliga | `toggle(título, explicação, ligado)` |
| Título da tela, explicação e ações | `head(título, texto, ...ações)` |
| Caminho de volta | `crumbs([endereço, nome], [null, nome])` |
| Abas com endereço próprio | `tabsNav(rótulo, itens, atual)` |
| Escolher um modo ou filtro | `segments(rótulo, opções, valor, aoEscolher)` |
| Ajustes | `section(título, texto, ...conteúdo)` |
| Campo | `field(rótulo, campo, classe, ajuda)`: rótulo em cima, ajuda embaixo |
| Lista de itens | `dataTable({ key, rows, columns, search, filters, order, none })` |
| Mais ações de uma linha | `menu(rótulo, item(ícone, texto, ação), divider(), …)`: três pontos |
| Lista com linha curta no celular | `dataTable({ brief: linha => [chave, nome] })` e `brief: true` na coluna da situação: o resto abre em "Detalhes" |
| Coluna que some entre 901 e 1400 px | `cls: 'wide-only'` na coluna, com a informação repetida em um `.narrow-only` |
| Ação só do celular ou só do computador | `phone-only` e `desk-only`: no celular, o cabeçalho tem uma ação principal e o menu "Ações" |
| Faixa que rola para o lado | `edges(el)`, de `core/edges.ts`: a borda some aos poucos onde há mais. `tabsNav` já usa |
| Erro de um campo | `invalid(campo, mensagem)` e `named({ nome: campo })`, de `core/form.ts`: texto embaixo e foco no campo. O servidor manda `extra={"field": ...}` |
| Item de verificação com "Resolver" | `checkLine(c)`, de `core/check-line.ts`: `go` leva à tela, `steps` abre o passo a passo |
| Resultado de uma publicação | `resultBadge(d)`: "sucesso com avisos" em amarelo |
| Etapas em miniatura | `chainMenu(nome, etapas, endereço)`: o toque mostra nome e resultado |
| Mais ações no cabeçalho | `menuBtn(texto, item(…), …)`: botão com nome e seta, nunca só os três pontos |
| Botão | `btn(texto, ação, classe)`: desliga e gira enquanto roda |
| Etapas de uma tarefa | `stepList([{ state, label, note }])` |
| Pipeline em colunas ligadas | `stageFlow(aoClicar)`, em `views/app/stage-flow.ts`: o mesmo para Opsteira, GitHub e GitLab |
| Código que a pessoa edita (TOML da pipeline) | `codeEditor(texto, opções)`, em `views/app/code-editor.ts`: usa o `codeField` e acrescenta a conferência, com a lista de erros acima do editor |
| Código (TOML, YAML, JSON, shell) | `codeField({ value, label, lang, suggest, onChange })`, em `core/editor.ts`. Nunca um `textarea` solto: o editor só é baixado quando aparece, e vira caixa de texto se faltar |
| Ajuste que pode seguir a Pipeline padrão | `inheritance(app, podeEditar)`, em `views/app/inherit.ts`: a linha embaixo do campo diz se segue e oferece voltar. Regra obrigatória: campo desligado (`std.locked(chave)`), ícone `lock` e o link para mudar em todas |
| Uso ou andamento | `meter(percentual, rótulo)` |
| Logo da Opsteira | Símbolo em `img/opsteira.svg`; nome em `img/opsteira-nome.svg`, pintado com a cor do texto (`.bn.word`); ícone da aba em `img/opsteira-64.png`. O degradê é só da logo: botões e links usam `--acc` |
| Logo de um aplicativo do catálogo | `appLogo(nome, endereço)`, em `core/app-logo.ts`: letra enquanto não há imagem e fundo que contrasta com o logo |
| Lista em cartões ou em linhas | `dataTable({ ..., card: linha => tile({...}) })`: o botão de troca aparece sozinho e guarda a escolha. `tile`, em `core/tile.ts`, traz logo, nome, situação, fatos e uma ação |
| Logo de uma tecnologia | `img/tech/`, escolhido pelo servidor em `panel/apptech.py`; tecnologia nova entra em `NAMES` com um SVG de mesmo nome |
| Só ícone | `iconBtn(ícone, rótulo, ação)`: o rótulo é obrigatório |
| Estado | `badge(estado, texto)`, `mark('ok', texto)` |
| Ambiente de uma aplicação | `envTag(aplicação)`, em `core/env-tag.ts`: contorno sem cor, tracejado nas cópias |
| Etapa que passou do tempo | `slowBox()` (atualiza no lugar) ou `slowAlert()`, em `views/app/slow.ts` |
| Aviso na página | `alertBox('ok' ou 'warn' ou 'bad' ou 'info', título, texto, ...ações)` |
| Resultado de uma ação | `toast(texto, éErro)` |
| Janela e painel lateral | `modal(...)`, `drawer(...)` |
| Confirmar algo sem volta | `await ask(pergunta)`: o botão repete o verbo e fica vermelho |
| Indicadores | `kpis(rótulo, itens)`. Na Visão geral, os cartões de `views/overview/cards.ts` (número, barra e situação com ícone e texto) e `minor` (os outros, em uma linha) |
| Filtro de um toque em uma lista | `quick` em `dataTable()`: até cinco opções, cada uma com a quantidade |
| Uma publicação etapa por etapa | `timeline()` em `views/overview/timeline.ts`; em pé no celular |
| Nada para mostrar | `empty(título, explicação, ...próximo passo)` |
| Chave ou token | `credential({...})` cadastrada, `secret({...})` nova |

### Botões

| Tipo | Classe | Quando |
|---|---|---|
| Principal | `pri` | A ação da tela. Um por área |
| Secundário | (nenhuma) | Ações de apoio |
| Terciário | `ghost` | Ações discretas e botões de ícone |
| Destrutivo | `dan` | Neutro em repouso, vermelho ao passar o mouse |
| Confirmação destrutiva | `dan solid` | Só dentro da janela de confirmação |

### Credenciais

A mesma lógica vale para toda integração:

1. Cadastrar, testar, substituir, trocar a configuração e remover são ações separadas.
2. O servidor devolve só os últimos caracteres. A tela mostra `••••••••••••A7xQ`, a data da última troca e o último teste.
3. Falha de conexão ou de limite nunca apaga nem invalida a chave. Só a pessoa remove.
4. O campo de chave nova é `secret()`, nunca `type="password"`: o navegador preenchia com a senha do painel.

### Textos

Português direto. Botão começa com verbo ("Salvar alterações"). Erro diz o que houve e o que fazer. Estado vazio diz o próximo passo.
- Números com `num()`, `pct()` e `bytes()`: vírgula nos decimais. Quantidades com `count(n, 'erro', 'erros')`, nunca "erro(s)".
- Texto do servidor que aparece sozinho numa linha passa por `sentence()` (primeira letra maiúscula). O que o Docker escreve em inglês passa por `dockerStatus()`.
- Para citar outra tela, escreva o nome como está no menu ou na aba: "Configurações, Avisos". `linked()` transforma em link, e `tests/panel/test_places.py` confere se o lugar existe.
- Cada ajuste fica em um lugar só, perto do que ele muda. Conta ou serviço de fora da Opsteira entra em Integrações, com a situação na lista da aba Todas. Tela que muda de endereço ganha uma linha em `MOVED`, em `core/router.ts`, para os links antigos continuarem abrindo.
- No menu, cada item tem um ícone branco em um quadradinho colorido (`tile()` em `core/icons.ts`, tons `--t-*` em `tokens.css`), e cada seção é um bloco de cantos arredondados, com espaço entre eles, também no menu recolhido. Os tons são só do menu e calmos de propósito (4:1 com o ícone branco): a cor forte é do botão principal, e vermelho, de erro. Não querem dizer estado. Nenhum item repete o nome da seção. Todo item tem uma frase que diz para que serve (em `NAV`, `core/layout.ts`): ela vira a dica e também é encontrada pela busca rápida.
- O menu tem no máximo 19 itens, para caber sem rolar. Tela nova parecida com outra entra como aba de um item (`hub()` em `core/layout.ts`): as abas aparecem sozinhas no alto da página, e cada tela mantém o próprio endereço e continua na busca rápida. `tests/panel/test_menu.py` confere que nenhuma tela ficou de fora. Configurações fica embaixo, fora da lista que rola.
- Na Visão geral, cada número vem com a frase que o explica, cada problema aparece uma vez só, com o motivo e um botão para o próximo passo. "Publicação" é cada vez que uma versão vai ao ar; "pipeline" é só o conjunto de etapas configurado e o CI do GitHub ou do GitLab.
- Na publicação que falhou, a causa e o conserto (`diagnosisBox()`, em `views/app/diagnosis.ts`) vêm logo depois do aviso, e o botão azul da página é o que ajuda a consertar.
- Só aviso novo ou de segurança deixa a publicação "com avisos" (`seen_before()`, em `panel/problems.py`).
- Painel da página: o próprio `.main` (`layout.css`), em toda tela, sobre `--page`. Ele redefine `--bg`, `--surface`, `--surface-2` e `--inp`, então o componente continua usando os mesmos valores. Bloco solto no painel fica sem contorno (`--edge`); dentro de outro bloco, o contorno volta. Nunca três bordas uma dentro da outra.
- Luz com as cores da logo (`--glow-a` e `--glow-b`): só no item ativo do menu, no campo em foco, no botão principal e no cartão sob o mouse. Some no alto contraste.
- O brilho neon da logo (`.brand.neon`) existe só na tela de entrada, no tema escuro, e nunca na logo enviada pela pessoa.
- Campo de horário leva ao lado o `clockLine()` de `core/clock.ts`, com a hora do painel e o fuso. Toda publicação passa por `send()` ou `publish()` de `views/app/publish.ts`, que perguntam o que fazer fora do horário.
- Aba nova ou ajuste novo entra também em `SPOTS`, em `views/search.ts`, com as palavras que uma pessoa leiga usaria. `tests/panel/test_search.py` confere o endereço.
- "Publicar" passa sempre por `publish()`, em `views/app/publish.ts`: ele sabe se a versão vai primeiro para o ambiente de teste. Nenhuma tela chama `/deploy` direto, a não ser no primeiro deploy.
- Ação que apaga algo fica por último no menu, depois de uma linha e em vermelho. A confirmação diz o que some e o que continua guardado.
- Aplicação e serviço do catálogo nunca entram na mesma conta. Os nomes são sempre "Aplicações no ar" e "Serviços do catálogo no ar", no painel e no Grafana, e os números dos serviços saem de `catalog/on-air.js`.
- Tela vazia: só a mensagem e o próximo passo. O botão principal do cabeçalho não aparece repetido.

## 5. Celular e acessibilidade

- Até 900 px o menu vira uma barra fixa embaixo (Início, Aplicações, Containers, Notificações e Menu), em que o item ativo não muda de largura. "Menu" abre a tela cheia com o botão da busca rápida, dois recentes e as mesmas seções do computador, só a atual aberta; o "voltar" do celular fecha. Está em `core/mobile-menu.ts`. Tabelas viram listas (`rt`), e janelas sobem da parte de baixo.
- Barra de rolagem fina e sem setas em toda a interface (`--scroll`), já aplicada em `base.css`. No menu lateral ela só aparece com o mouse em cima ou enquanto ele rola; parado, a borda esmaecida mostra que há mais itens. No alto contraste fica sempre à vista.
- Alvos de toque de 44 px ou mais em tela de toque.
- Tudo funciona por teclado: foco sempre visível, Esc fecha janelas e menus, `Ctrl+K` (`⌘K` no Mac) ou `/` abre a busca rápida.
- Toda imagem de estado tem texto para leitor de tela. Contraste mínimo 4,5:1 para texto nos dois temas.

## 6. O que não fazer

- Cor, raio ou sombra escritos fora de `tokens.css`. `style:` só para valor calculado, como a largura de uma barra.
- Estilo de botão, tabela ou campo próprio de uma tela.
- Cartão dentro de cartão. Gradiente, vidro, brilho ou sombra decorativa.
- Mais de um botão principal na mesma área. Quando algo pede uma decisão, o azul fica com ela, e a ação do cabeçalho fica neutra. Em linha de tabela, nunca.
- Botão sem ação ou dado inventado.

## 7. Checklist das páginas

Nenhuma página carrega mais as folhas antigas (`style`, `theme`, `opsteira`, `dio` e `ui`): elas saíram do repositório. Este quadro acompanha a reconstrução de cada tela com os componentes acima, conferida em 1440 e 390 px.

| Página | Endereço | Situação |
|---|---|---|
| Moldura (menu, cabeçalho, celular) | todas | feita |
| Busca rápida (`Ctrl+K`) | todas | feita |
| Visão geral e primeiros passos | `#/` | feita |
| Primeiro acesso guiado: 4 etapas | `#/start/…` | feita |
| Notificações | `#/inbox` | feita |
| Diagnóstico e atualização | `#/doctor` | feita |
| Aplicações: lista e cadastro | `#/apps`, `#/apps/new` | feita |
| Aplicação: resumo, pipelines, versões e commits, testes (lista, cadastro e resultado), logs, métricas, variáveis e bancos, ambientes, terminal, CI e configurar | `#/apps/<id>/…` | feita |
| Pipeline padrão: configuração e aplicações | `#/pipeline`, `#/pipeline/codigo`, `#/pipeline/aplicacoes` | feita |
| Containers | `#/docker` | feita |
| Rede: portas, redes (e a página de cada uma), domínios e ajustes | `#/network/…` | feita |
| Bancos de dados | `#/databases` | feita |
| Backups e reconstrução | `#/backups` | feita |
| Catálogo: catálogo, instalados, fontes | `#/catalog/…` | feita |
| Armazenamento | `#/storage` | feita |
| Servidores | `#/servers` | feita |
| Diagrama | `#/diagram` | feita |
| Infraestrutura como código: lista e workspace | `#/infra`, `#/infra/<id>` | feita |
| Variáveis comuns | `#/groups` | feita |
| Ansible: 8 abas | `#/ansible/…` | feita |
| Migração AWS: início e execução | `#/migration`, `#/migration/<id>` | feita |
| Monitoramento: visão central, busca nos logs, Grafana e Prometheus | `#/monitoring/…` | feita |
| Verificações automáticas | `#/checks` | feita |
| Situação da segurança | `#/security` | feita |
| Cofres de segredos | `#/vaults` | feita |
| Regras de segurança (DevSecOps): 5 abas | `#/devsecops/…` | feita |
| Integrações: 7 abas | `#/integrations/…` | feita |
| Organizações: lista e 5 abas | `#/clients`, `#/clients/<id>/…` | feita |
| Minha organização (quem é de uma empresa) | `#/org` | feita |
| Auditoria | `#/audit` | feita |
| Usuários | `#/users` | feita |
| Acesso e login | `#/access` | feita |
| Configurações: 5 abas | `#/settings/…` | feita |
| Ação por link (Slack, Teams, WhatsApp) | `#/action/<código>` | feita |
| Entrar, código por e-mail, duas etapas, recuperar senha | sem sessão | feita |
| Página pública de status do cliente | `/status/<código>` | feita |
