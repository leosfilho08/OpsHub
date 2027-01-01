# O que mudou na Opsteira

Cada versão tem um número: o primeiro muda quando algo deixa de ser compatível ou em um marco do projeto, o segundo quando entra função nova e o terceiro quando
é só correção. O painel lê este arquivo para mostrar o que vem na próxima atualização.

Para lançar: escreva a versão aqui, no formato `## 1.2.3 (dia/mês/ano)`, troque o número em `panel/__init__.py` e envie para a `develop`.
Quando todos os testes passam, o GitHub cria a etiqueta e a página da versão sozinho. O que ainda não tem número fica em `## Próxima versão`.

## 4.0.0 (01/01/2027)

- **O projeto agora se chama Opsteira:** o nome e a logo novos estão nas telas, nos avisos, nos comandos e na documentação. Quem já usa atualiza como sempre, e nenhum dado, senha, endereço ou aplicação muda. O comando do terminal passa a ser `./scripts/opsteira.sh`, e o anterior continua funcionando. No GitHub e no GitLab, o status do commit passa a se chamar `opsteira/deploy`: se uma regra da branch exige o antigo, troque nela. Os gráficos prontos do Grafana recomeçam no dia da atualização. O resto está no capítulo 46 do manual.
- **Página que ficava carregando para sempre na rede local:** de vez em quando, uma conexão aberta pelo IP da máquina era descartada no meio, enquanto a aplicação ainda preparava a resposta. Agora ela é mantida até o fim.
- **Mais testes onde havia menos:** a parte que conversa com o Docker para publicar tem agora 95% das linhas conferidas (eram 40%), e a que constrói as imagens em outra máquina, 91% (não tinha nenhum teste). Os comandos do terminal foram de 26% para 91%.
- **Código do painel dividido em áreas:** a classe principal, que juntava 110 partes, virou 18 áreas (aplicações, publicação, bancos, backups…). Cada uma declara de quais outras depende, e um teste confere. Nada muda nas telas nem na API.
- **Tipos conferidos sozinhos:** 2.967 funções do painel dizem o que devolvem (eram 67), e `make types` confere. Nas telas, usar um valor que pode estar vazio sem tratar agora impede a compilação.

## 3.6.0 (30/12/2026)

- **Testes que o código tem e ninguém ligou:** a etapa *Testes* aparecia como "não rodou", sem dizer que nenhum teste estava ligado na Opsteira. Agora a Visão geral, a publicação e a aba *Testes* dizem isso, e o botão *Ligar os testes* cadastra todos de uma vez e já roda. Eles passam a rodar em toda publicação e só avisam se falharem; para barrar, edite o teste.
- **Conectar o GitHub e o GitLab dentro do guia:** em *Nova aplicação*, *Usar o meu repositório*, a conta é conectada ali mesmo. O GitHub abre a página dele e devolve a pessoa ao guia; no GitLab, basta colar o token. O painel testa na hora, mostra os repositórios em uma lista e não guarda um token novo que foi recusado. Continua dando para colar só o endereço.
- **Cada tela explica como funciona na primeira visita:** um quadro no canto diz para que ela serve e por onde começar, sem travar a página. Dá para fechar ou *Pular todas*. A escolha fica na conta, então vale em qualquer computador. Para rever: menu da conta, *Como funciona esta tela*, ou *Mostrar de novo* em Configurações, Acessibilidade.

## 3.5.1 (29/12/2026)

- **Diagnóstico abre na hora:** a página perguntava a versão de cada ferramenta, uma por vez, antes de mostrar qualquer coisa, e levava de 2 a 4 segundos. Agora o painel guarda a resposta enquanto o programa for o mesmo e só pergunta de novo quando ele é atualizado. *Verificar de novo* continua conferindo todas de verdade, agora ao mesmo tempo.
- **Backups, versões e verificações mais rápidos com muitas aplicações:** essas telas consultavam o Docker uma vez por container ou por imagem. Agora é uma consulta só. Com 100 aplicações, Backups passou de 2,7 s para 0,1 s.
- **Aviso no console do Chrome:** a página passa a declarar `mobile-web-app-capable`, que o navegador pedia.
- **A instalação não para mais por causa de um repositório de outro programa:** se o `apt` não conseguir atualizar um deles, por exemplo por falta da chave, o instalador diz qual é e segue com os outros. Só para se um pacote de que a Opsteira precisa não puder ser instalado. Nenhum repositório da máquina é alterado.

## 3.5.0 (29/12/2026)

- **Instalar as ferramentas que faltam com um botão:** em *Diagnóstico*, *Instalar o que falta* baixa e instala de uma vez Trivy, Gitleaks, Semgrep, Ansible, restic, OpenTofu, kubectl e cosign, com o andamento e o registro na página. Não pede senha de administrador, dá para sair da tela, e uma que falha não impede as outras: o motivo aparece ali e em Notificações. Também dá para instalar uma só.
- **Ferramenta instalada que não era reconhecida:** um programa instalado com `pipx`, `go install` ou Homebrew funcionava no terminal e aparecia como não instalado, porque o serviço do painel não procurava na pasta pessoal. Agora procura.
- **Já vêm na instalação:** quem instala a Opsteira recebe essas ferramentas em segundo plano, depois que o painel abre. São cerca de 490 MB de download e 1,2 GB em disco; para não baixar, instale com `OPSTEIRA_TOOLS=0`. O cliente SSH também passa a vir junto.
- **caddy fora da lista do que falta:** o HTTPS roda em um container, então não ter o programa na máquina não faz falta.

## 3.4.3 (29/12/2026)

- **Imagem da aplicação:** em *Trocar imagem*, no menu do cartão ou em *Ações*, a logo da sua aplicação entra no lugar do ícone da tecnologia. Aceita PNG, JPG e WebP, e o painel reduz a imagem antes de enviar. O ambiente de teste usa a mesma.
- **Todas as telas em um painel:** o conteúdo fica dentro de um cartão grande, com os blocos de dentro mais leves, e uma luz suave nas cores da logo marca o item do menu, o campo em uso, o botão principal e o cartão sob o mouse. Vale no tema escuro, no claro e no celular. Com alto contraste, a luz some e os contornos voltam.
- **Leitor de tela:** com o menu recolhido, o botão de busca volta a dizer o nome.

## 3.4.2 (28/12/2026)

- **tofu e kubectl instalados pelo snap:** funcionavam no terminal e apareciam no Diagnóstico com o erro "snap-confine is packaged without necessary permissions". O serviço do painel não pode ganhar privilégios, e o snap depende disso para abrir. Agora o painel abre direto o programa que está dentro do pacote, sem afrouxar a proteção, em Infraestrutura, Kubernetes e no terminal das aplicações.
- **Quando o pacote do snap não abre de jeito nenhum:** o Diagnóstico e o teste do cluster dizem o motivo e levam à instalação sem o snap, em vez de só mandar reinstalar.

## 3.4.1 (28/12/2026)

- **Tela de entrada:** o botão *Mostrar* virou um olho dentro do campo de senha, também ao criar uma senha nova. Os campos ficaram mais altos, os que o navegador preenche sozinho têm a mesma cor dos outros, a frase da marca quebra em linhas equilibradas e o fundo ganhou um brilho leve na cor da marca.

## 3.4.0 (28/12/2026)

- **Publicação que falhou:** a causa provável e como corrigir vêm logo depois do aviso, com o botão que ajuda a resolver. *Promover para a produção* deixa de ser o botão principal nessa página. Se uma publicação mais nova já deu certo, a página avisa que a falha é antiga e leva até ela.
- **Números que concordam:** a Visão geral, a lista de aplicações e o Monitoramento contam as aplicações no ar do mesmo jeito, com as tarefas agendadas à parte. Em Notificações, a aba *Pedem atenção* mostra o mesmo número do menu.
- **Nova aplicação começa pelo guia:** quatro etapas, com o painel preenchendo o que consegue. O cadastro completo continua lá, em *Preencher tudo à mão*.
- **Uma palavra só:** cada vez que uma versão vai ao ar é uma *publicação*, e a aba *Pipelines* da aplicação passa a se chamar *Publicações*. *Pipeline* fica para as etapas configuradas e para o CI do GitHub e do GitLab. Memória aparece como "512 MB".
- **Aviso que é novidade:** a publicação que só repete avisos da versão anterior sai como sucesso, e o problema continua em Notificações até acabar. Vulnerabilidade, segredo encontrado e varredura que não rodou avisam sempre.
- **Celular:** o Catálogo mostra 12 itens por vez e a Auditoria, duas linhas por registro, com o detalhe em um toque.
- **Cores do menu mais calmas:** cada item continua com a sua cor, em tom mais suave, para o botão principal da tela aparecer mais. Notificações deixa de ser vermelho, que é a cor de erro.
- **Tela de entrada:** no tema escuro, a logo da Opsteira ganha um brilho neon. Quem usa a própria logo não vê diferença.

## 3.3.1 (28/12/2026)

- **Defeito do painel não culpa mais quem usa:** um erro interno respondia "requisição inválida", como se o dado digitado estivesse errado, e não ficava registrado. Agora a tela mostra "erro interno" com uma referência, e o motivo fica em `data/logs/panel.log`.
- **Dado errado diz qual é:** na API, um campo que falta ou um número inválido responde com o nome do campo.

## 3.3.0 (28/12/2026)

- **MongoDB em processador sem AVX:** o MongoDB 7, que é o padrão, não liga nesses servidores e ficava reiniciando sem explicação. Agora o painel instala a versão 4.4 neles, e um banco que já ficou assim ganha o botão *Usar a versão 4.4*, que mantém nome, senha e aplicações vinculadas.
- **Aplicação que precisa de um banco:** o painel lê no código qual banco o projeto procura e em que variável. O guia já oferece criar o banco antes da primeira publicação. Se ele faltar, estiver vinculado em outra variável ou fora do ar, a publicação que falhou, o resumo da aplicação e a notificação dizem isso, com o botão que cria ou vincula e publica de novo.
- **Banco que não inicia diz por quê:** o cartão, a página do banco, o alerta e a instalação pelo Catálogo mostram a causa e o que fazer, em vez de só "restarting".
- **Projeto com testes em mais de uma pasta:** um repositório com, por exemplo, `client/` e `server/` não é mais recusado com "já existe um teste com esse nome nesta aplicação" quando se marca rodar os testes a cada publicação. O nome de cada teste passa a levar a pasta.
- **Varredura de vulnerabilidades em internet lenta:** o scanner desistia da lista de vulnerabilidades em 5 minutos e recomeçava do zero, então abaixo de uns 4 Mbit/s ela nunca chegava. Agora o download só para se ficar 2 minutos sem receber nada, e aí tenta a segunda origem oficial.
- **Renovar a lista não segura mais a publicação:** a lista de até 7 dias serve enquanto a nova baixa. Sem nenhuma lista, a publicação espera até 5 minutos e segue.
- **Imagem publicada sem varredura é conferida depois:** assim que a lista chega, o painel confere a imagem que está no ar.
- **Aviso claro:** quando a varredura não roda, as Notificações dizem o motivo e o que acontece a seguir, e o aviso se encerra quando a imagem é conferida. Antes, ele saía com o título "O Dockerfile pode ficar mais seguro".

## 3.2.1 (28/12/2026)

- **Instalador com o IP da máquina:** rodar a instalação por cima de uma anterior, ou depois de desinstalar guardando os dados, também abre o painel, o Grafana e as aplicações no IP da máquina. Antes, só a primeira instalação abria, e o fim ainda mostrava `127.0.0.1`. Quem fechou de propósito continua fechado.
- **O motivo aparece:** quando o painel não pode abrir no IP da máquina, o fim da instalação diz por quê.

## 3.2.0 (28/12/2026)

- **No IP da máquina, com HTTPS:** em uma instalação nova, o painel e o Grafana abrem no IP da máquina, para o celular e os outros computadores da mesma rede. Quem digita `http://` vai para `https://`. O certificado é criado aqui, por isso o navegador avisa na primeira vez; em Rede, Domínios está como tirar o aviso. Em quem já tem o painel instalado, nada abre sozinho: ligue em Rede, Domínios ou com `./scripts/opsteira.sh lan on`. Prometheus e Alertmanager não têm senha e continuam só na máquina.
- **Aplicações no IP da máquina:** sem domínio, a aplicação publicada também abre no IP da máquina. Há uma escolha geral em Rede, Domínios, e cada aplicação pode ter a sua em Configurar, Geral. Bancos de dados continuam fechados, e a aplicação que pede senha no domínio não abre pela porta.
- **Publicação sem espera escondida:** o painel baixa antes, em segundo plano, o que toda publicação usa (o Git isolado, o scanner e a lista de vulnerabilidades). Se uma publicação começar no meio, a etapa mostra o download andando, em MB e em %. O Diagnóstico diz se já está tudo pronto.
- **Publicação mais rápida:** programas em Python e Node que não tratam o pedido para encerrar faziam cada publicação esperar 10 segundos na versão de teste e mais 10 em cada réplica. A espera acabou. Projetos sem Dockerfile só reinstalam as dependências quando elas mudam, e os testes aproveitam os pacotes já baixados.
- **Desinstalar:** `./scripts/opsteira.sh uninstall` tira o painel e o monitoramento e deixa aplicações, bancos e dados. Com `--tudo`, apaga também o resto. Os dois mostram a lista e perguntam antes.
- **Etapa demorando:** quando uma etapa passa muito do tempo que costuma levar naquela aplicação, a tela mostra quanto seria o normal, o provável motivo e o botão de cancelar. Quem está fora da tela recebe um aviso novo, uma vez por etapa.
- **CPU alta explicada:** o alerta e a Visão geral dizem quem mais usa o processador: a aplicação, o banco ou uma varredura.
- **Ambiente à vista:** cada aplicação leva a etiqueta Produção, Teste ou Prévia do PR, na lista, nos cartões e na Visão geral, com filtro em Aplicações.
- **Celular e Safari:** os campos não fazem mais o iPhone aproximar a tela, os botões e as opções têm área de toque de 44 px e as janelas não ficam atrás da barra do navegador.
- **Leitor de tela e teclado:** o Safari volta a anunciar listas e quantos itens elas têm, o aviso de demora é lido uma vez, e fechar uma janela aberta por um menu devolve o foco ao botão do menu.

## 3.1.0 (27/12/2026)

- **Visão geral, cartões com situação:** cada número diz se está tudo bem ou o que precisa de atenção. Publicações com avisos são contadas à parte, o cartão dos bancos mostra os parados e os backups atrasados, e há um cartão novo com CPU, memória e disco do servidor do painel.
- **Visão geral, filtros de um toque:** Todas, Em execução, Com falhas, Aguardando aprovação e Paradas, cada um com a quantidade.
- **Visão geral, linha do tempo:** no lugar dos quadradinhos, a publicação que mais importa agora aparece etapa por etapa, com o tempo de cada uma, onde parou, o motivo e o atalho para o log.

## 3.0.3 (27/12/2026)

- **O mesmo commit não publica duas vezes:** um webhook reenviado, ou o webhook e a leitura da branch no mesmo instante, geram uma publicação só. Para publicar de novo o mesmo commit, use o botão de publicar.
- **Backups:** dois pedidos no mesmo instante não recebem mais o mesmo nome de arquivo.
- **Pipeline de exemplo:** disparar à mão fora da `main` constrói e verifica a imagem, sem publicá-la no registro.

## 3.0.2 (27/12/2026)

- **Aprovação com uma resposta só:** se um administrador aprova e outro rejeita no mesmo instante, vale a primeira resposta e a segunda pessoa é avisada.
- **Duas pessoas editando:** nas telas Pipeline, Pipeline padrão, Variáveis e nos playbooks, o painel não grava por cima do que outra pessoa mudou depois que você abriu a tela. Ele avisa e você escolhe quando recarregar.
- **Variáveis:** ao salvar, só vai o que você mudou. Duas pessoas podem editar variáveis diferentes ao mesmo tempo.
- **Reinício e publicação não se cruzam:** durante um reinício a publicação é recusada, e uma aprovação dada nesse meio espera o reinício terminar.
- **Fila:** um commit que chega durante um reinício, ou no mesmo instante de outra publicação, continua na fila em vez de se perder. “Publicar agora” tira da fila só o que publicou.
- **Senhas:** passam a usar 600 mil repetições de PBKDF2. As atuais continuam valendo e mudam de formato no próximo acesso. Depois disso, essa conta não entra em uma versão anterior do painel sem redefinir a senha.

## 3.0.1 (27/12/2026)

- **Menu lateral em blocos:** cada categoria voltou a ter o fundo arredondado e um espaço até a próxima, também com o menu recolhido. As letras estão maiores.
- **Projetos em Go:** a versão do Go é comparada como número. Um projeto que pede a 1.9 não é mais confundido com um mais novo que a 1.21.

## 3.0.0 (27/12/2026)

- **Nada deixa de funcionar:** a mudança para 3 marca o menu novo e o globo. A atualização é igual às outras.

- **Menu lateral novo:** ícones coloridos, letra maior e mais espaço. Em telas altas todos os grupos começam abertos, e o que você abre ou fecha fica guardado. As cores também aparecem no menu do celular.
- **Versão ao lado da logo:** o número do painel aparece pequeno no alto do menu e abre a página Sobre. Só para administradores.
- **De onde vêm os acessos:** a aba Acessos, no Monitoramento, mostra em um globo que gira e em uma lista os países de quem abre as suas aplicações. Clique em um país para ir até ele, ou arraste o globo.
- **Sem serviço externo:** o país é descoberto no próprio servidor, e o endereço de quem acessou não é guardado. Conta a partir desta versão, para acessos pelo domínio da aplicação.

## 2.8.0 (27/12/2026)

- **Página Sobre:** em Configurações, mostra a versão do painel, se há atualização, com quais tecnologias ele é feito e os links do manual e do GitHub. As versões aparecem só para administradores.
- **Copiar informações:** na mesma página, um botão copia as versões para colar quando pedir ajuda, sem endereço, nomes ou senhas.

## 2.7.0 (27/12/2026)

- **Aplicações e Bancos de dados em cartões:** cada item aparece com o logo da tecnologia (Node.js, Python, PHP e outras), do banco ou do aplicativo do Catálogo. O botão ao lado dos filtros volta para a lista, e a escolha fica guardada no navegador.
- **Visão geral mais direta:** três números em destaque, e os outros em uma linha menor. "Pendências" aparece só na lista do alto.
- **Quadradinhos das publicações:** a legenda das cores foi para cima da tabela, e a dica do mouse diz o resultado e quando foi. "Espera aprovação" agora é um quadrado vazado.
- **Mais espaço para a versão:** a mensagem do commit aparece mais na Visão geral, e inteira na dica do mouse.
- **Monitoramento:** gráficos da máquina mais baixos, para as aplicações aparecerem antes.

## 2.6.2 (27/12/2026)

- **Logo que leva ao início:** clicar na logo ou no nome, no alto do menu, abre a Visão geral.
- **"Pendências" na Visão geral:** é o novo nome de "Precisa de você", na lista e nos números.

## 2.6.1 (27/12/2026)

- **Um só botão azul por vez:** na Visão geral, "Nova aplicação" fica neutro quando algo espera a sua aprovação. O mesmo vale para as abas de cada aplicação, os Backups e os modelos do Ansible.
- **Atualizar sem esperar a versão:** quando há mudanças no repositório ainda sem número, a tela de atualização avisa e mostra o botão "Receber sem esperar a versão".

## 2.6.0 (27/12/2026)

- **Cancelar uma publicação:** o botão "Cancelar" encerra na hora o build, os testes ou a espera por aprovação, e a versão no ar continua. No terminal, `tb cancel <app>`. Backup, release e troca de réplica terminam antes; se a troca já tinha começado, a versão anterior volta.
- **Angular, Astro, Docusaurus, Gatsby, SvelteKit e Nuxt sem Dockerfile:** o painel monta os arquivos prontos ou o servidor de produção. Antes rodava o servidor de desenvolvimento, e a página não abria.
- **Projetos com Bun, uv e Poetry** são instalados com a própria ferramenta, nas versões travadas do projeto.
- **Página de "voltamos já":** quando a aplicação não responde, o visitante vê um aviso com a sua marca, e não uma tela em branco.
- **Modo manutenção:** em Configurar, Geral, você troca o site por um recado seu, e a aplicação continua rodando por trás.
- **Acessos de cada aplicação** na aba Métricas: por hora, com os erros, as páginas mais lentas e as que mais falham. O painel não guarda quem acessou.
- **Aplicativos do Catálogo com o endereço certo:** a tela recebe a porta de verdade, e o serviço que ela chama pelo navegador, como o do Checkmate, também fica acessível. Vale para as próximas instalações: o que já existe precisa ser instalado de novo.
- **Causa certa da falha:** disco cheio, certificado da rede, programa que não existe na imagem, projeto Python com várias pastas e servidor que só atende em localhost têm agora a sua explicação.
- **Menos alarme falso:** valores de exemplo (`.env.example`) não contam mais como senha vazada, e a falha de uma imagem pronta do Compose não aparece como sendo do seu projeto.
- **Backups em três abas:** Cópias, Histórico e Ajustes. O botão "Copiar o que falta" copia de uma vez tudo o que nunca foi copiado.
- **Disco cheio contado do jeito certo:** o espaço reservado ao sistema não aparece mais como livre, na tela do servidor e no alerta.
- **Uma palavra só para cada coisa:** o que funciona está "no ar" em todas as telas, e termos como rollback, worker, health check e smoke test ganharam nome em português.
- No celular, o título em "Últimas publicações" aparece inteiro, e os quadrados dos testes ficaram fáceis de tocar.
- **Publicar na internet a partir de casa:** em Rede, Domínios, um passo a passo liga um túnel da Cloudflare. Não precisa de IP fixo nem de abrir portas no roteador, e o painel cuida do DNS de cada aplicação.
- **Preparado para ficar público:** o arquivo `SECURITY.md` diz como avisar de uma falha em particular.

## 2.5.1 (26/12/2026)

- **Instalados mostra tudo o que veio do Catálogo:** aplicativos com vários serviços, como o Checkmate, e bancos integrados não apareciam na aba. O que já estava instalado aparece ao atualizar.
- **O Catálogo mostra o que você já tem:** no lugar de "Instalar" fica "Ver", com o nome dado na instalação. Para ter mais de um, use "Instalar outra cópia".

## 2.5.0 (26/12/2026)

- **Página de cada banco,** com o tamanho, a memória, as conexões, as tabelas e as aplicações que o usam. O administrador vê as primeiras linhas de uma tabela e faz consultas em uma conta que só lê. Cada leitura fica na Auditoria.
- **Trocar a senha de um banco** pela tela: o painel cria outra, troca no banco e reinicia as aplicações vinculadas.
- **Trazer um banco de fora:** escolha a versão ao criar e importe um arquivo do `pg_dump`, `mysqldump`, `mongodump` ou do Redis, de até 10 GB. Antes, o painel guarda o que havia; se o arquivo não servir, os dados voltam.
- **Atualizar os aplicativos do Catálogo:** um selo mostra quando há versão nova. O painel copia os dados, troca e confere; se a nova não ligar, a anterior volta com os dados de antes.
- **Página de cada servidor:** processador, memória, disco e containers na hora, também deste computador. O cadastro agora pode ser corrigido, e um endereço novo só é salvo se responder e for da mesma máquina.
- **Arquivos das pastas guardadas:** o administrador abre a pasta de uma aplicação ou de um aplicativo do Catálogo, vê textos, baixa um arquivo ou a pasta toda e envia outros. Tudo fica na Auditoria.
- **Mais de um endereço por aplicação:** cada um abre o mesmo site ou leva ao principal, como o `www`.
- **Senha para abrir o site,** pedida pelo proxy antes de o acesso chegar à aplicação. Boa para o ambiente de teste.
- **Conectar o GitHub por um botão,** em Integrações: você confirma no GitHub e escolhe os repositórios lá. O acesso vale 1 hora por vez e só para o que você escolheu. O token continua como opção.
- PostgreSQL 14 a 18, MySQL 8.0 e 8.4, MariaDB 10.11 a 11, MongoDB 6 a 8 e Redis 7 e 8 na lista de versões.

## 2.4.3 (26/12/2026)

- **Número da versão certo:** a 2.4.2 foi publicada com o código mais novo da develop, que ainda se chamava 2.4.1, e por isso o painel não a mostrava como nova. Quem está nela recebe esta normalmente.
- **A página não fica mais em branco** quando a rede cai no meio da abertura: ela tenta de novo sozinha.
- As verificações no GitHub deixaram o Node.js 20, que está sendo aposentado, e usam o Node.js 24. O modelo de pipeline que o painel oferece também.

## 2.4.2 (26/12/2026)

- **Servidor web em FastAPI,** no lugar do que vinha com o Python. Telas, endereços e a CLI continuam iguais. As bibliotecas novas são instaladas sozinhas na primeira partida, na pasta de dados e sem sudo. O servidor precisa alcançar `pypi.org`; sem isso, a atualização para e a versão atual continua no ar.
- **Telas em TypeScript,** com os tipos conferidos a cada envio. O painel vem com as telas já compiladas: a primeira visita baixa a metade do que baixava (227 KB no lugar de 418) em 2 pedidos no lugar de 173. Nada novo para instalar.
- **Descrição da API** no formato OpenAPI, em `/api/openapi.json`, para ferramentas como o Postman.
- **A versão da linguagem é a que o projeto pede:** o painel lê `.nvmrc`, `engines`, `.python-version`, `requires-python`, `composer.json` e `composer.lock`. Antes, era sempre Node 22, Python 3.12 e PHP 8.3, e um Laravel novo não subia.
- **Streamlit, Gradio e Dash** sobem sozinhos, sem Dockerfile.
- **Robôs e programas sem página** são reconhecidos, e o guia oferece "Programa em segundo plano".
- **Django e Laravel com o banco em arquivo (SQLite):** o guia guarda o arquivo fora da imagem, então os dados continuam depois de cada publicação. O CSS do admin do Django também aparece.
- **Variáveis no guia:** as que pedem atenção ficam abertas e as que já servem ficam recolhidas. As chaves são criadas na hora, e o modo de teste do projeto troca para produção.
- **Quando a publicação falha,** a tela mostra as últimas linhas que a aplicação escreveu, com o erro em destaque, e diz o nome da variável que falta. O diagnóstico conhece mais cinco causas.
- **Aba Logs nova:** hora local, cor para avisos e erros, filtro por tipo e por palavra, e botão de pausar. Cabe no celular.
- **Variável que ainda não vale:** depois de mudar uma variável, um grupo ou um banco, a aplicação mostra quais ainda não chegaram ao container, com o botão Reiniciar. Dá para colar um arquivo `.env` inteiro e ver quem mudou o quê, sem os valores.
- **Parar e Ligar** no menu Ações da aplicação. Parada de propósito não conta como queda, não gera aviso e não religa com um commit novo.
- **"Publicar" em todas as telas,** no lugar de "deploy". Os comandos da CLI e o `opsteira.toml` continuam iguais.
- **Uma notificação por problema,** com a lista de aplicações em que ele aparece, no lugar de uma por publicação. O que vem da imagem base fica separado, com o botão "Atualizar imagem base". Quem já leu não lê de novo a cada publicação, e o aviso se resolve sozinho quando o problema some.
- **Ansible com 4 abas,** no lugar de 8: Situação, Executar, Playbooks e Configuração. As pendências ficam só em Situação, cada uma com o botão Resolver, que abre o ponto exato.
- **Regras de login em um lugar só:** tudo em Pessoas e acesso, Acesso e login. O login com o Google saiu de Integrações, e a exigência de duas etapas saiu de Configurações. Os endereços antigos continuam abrindo.
- **Ligar o monitoramento pela tela:** um botão Ligar em Monitoramento sobe o Grafana e o Prometheus com os painéis prontos, e outro desliga sem perder o histórico. A senha do Grafana é criada pelo painel.
- **Tokens de API com limite:** cada token só lê, só publica uma aplicação ou faz tudo o que a conta pode, por 7, 30, 90 ou 365 dias. A lista mostra o último uso e avisa quando está perto de vencer.
- **Aviso na página de status:** escreva sobre uma manutenção marcada ou um problema, com início e fim. Ele sai sozinho no fim e pode aparecer na página de uma organização ou de todas.
- Acabou o alarme falso de "capacidades extras" com o Docker 29.
- Sites estáticos usam uma imagem do Nginx que ainda recebe correções, e um teste avisa antes de uma imagem ficar velha.
- Contas de organização não veem mais links para telas que não podem abrir.
- **AES-256-GCM obrigatório** para todo segredo guardado. O que versões antigas gravaram com outra cifra, em computador sem a biblioteca `python3-cryptography`, é convertido sozinho na primeira partida. O `opsteira.sh` instala a biblioteca se ela faltar; pelo botão de atualizar, o painel confere antes e diz o comando, sem sair do ar.
- A troca da chave mestra não perde nada se a máquina desligar no meio. Quem guarda a chave em `PANEL_MASTER_KEY` troca com `python3 -m panel master-key --rotate`.
- **Se o painel cair no meio de uma publicação,** ela vira falha com o motivo e a versão anterior volta sozinha. Antes, ficava "em andamento" para sempre, e a aplicação podia continuar fora do ar.
- **O banco do painel se atualiza em passos numerados:** cada mudança roda uma vez, inteira ou nada, com uma cópia guardada antes. `python -m panel migrations` mostra o que já foi aplicado.
- **Disco cheio:** o painel explica o que aconteceu, em vez de mostrar "erro interno".
- **Publicações juntas não esgotam mais a memória.** A que não cabe na memória livre espera na fila, a tela diz por quê, e ela começa sozinha. O ajuste é `PANEL_BUILD_MEMORY_MB`.
- **Banco do painel até 4 vezes menor** e telas com menos consultas: o Monitoramento com 100 aplicações passou de 346 para 35. Na primeira hora depois de atualizar, o painel compacta o histórico, e as telas podem esperar cerca de 1 segundo.
- **Atualizar o painel não interrompe mais uma publicação.** As publicações e as rotinas de fundo rodam em um processo próprio, que termina o trabalho enquanto as telas reiniciam. Usa cerca de 50 MB a mais; `PANEL_ROUTINES_PROCESS=0` desliga. Atualize esta vez pelo terminal, com `./scripts/opsteira.sh update`, para o serviço passar a permitir isso.
- **Outras máquinas podem construir (opcional).** Com um Redis e `python3 -m panel builder` em cada máquina, os testes e o build saem do servidor do painel, e a imagem volta pronta. Se a máquina ou o Redis cair, o painel termina sozinho. Passo a passo no manual, capítulo 50.7.
- **Um comando no terminal não dá mais por interrompido** um playbook, um teste ou uma instalação em andamento.
- **Uma aplicação travada não atrasa mais a leitura das outras** no Monitoramento.
- **Mudou:** o comando de release e as tarefas agendadas têm limite de 2 GB de memória, ou o da aplicação, se for maior. O ajuste é `PANEL_RELEASE_MEMORY`.
- **Git, playbooks de fora e OpenTofu rodam em containers próprios,** sem acesso ao painel nem ao Docker (MANUAL, 51.1). Não é mais preciso instalar o Ansible ou o OpenTofu para usar os seus repositórios. Na primeira vez, o painel baixa as imagens.
- **Mudou:** um playbook de fora com `hosts: localhost` age dentro do container, e não mais na máquina do painel. Para configurar a própria máquina, ponha-a na lista de servidores do Ansible. `PANEL_TOOLS_ISOLATED=0` volta ao modo anterior.
- **Testes de carga** no repositório: `python -m tests.load`. O manual traz os limites medidos (capítulo 50).
- **Revisão de segurança** da execução de comandos, das organizações, das permissões e dos endereços que o painel visita (MANUAL, capítulo 51). Atualize se você usa organizações ou publica código de outras pessoas.
- **Mudou para organizações:** um repositório novo entra só por `https://`, e um privado precisa do token próprio da aplicação, também para mostrar o CI. As aplicações que já estavam cadastradas continuam publicando.
- **Mudou para o perfil Desenvolvedor:** parar e reiniciar um container que não foi criado pela Opsteira agora é só para administrador.
- `/metrics` responde ao token de métricas e à equipe. Contas de organização não veem mais.

## 2.4.1 (26/12/2026)

- **Logo nova,** uma nuvem em um traço só, do roxo ao azul, com o nome em letra própria. Fica legível na aba do navegador e no tema claro.
- **README novo,** com imagens das telas e o passo a passo para instalar no Ubuntu, no Debian, no Fedora e no Windows.
- O instalador aceita o Debian. Antes, parava com "Pensado para Ubuntu/Debian" no próprio Debian.
- Logo depois de instalar, o diagnóstico não diz mais que falta o Docker quando ele já funciona.
- Ligar o monitoramento antes do painel não esconde mais a senha do primeiro acesso.
- **Restaurar um banco dentro de um Docker Compose** agora para o banco antes de trocar os arquivos. Antes, a tela dizia "Restaurado", os dados não voltavam e o banco podia não ligar mais.
- **MongoDB, MySQL e MariaDB:** as aplicações vinculadas param durante a restauração e voltam sozinhas. Uma gravação no meio deixava a restauração incompleta.
- **Backup de um banco removido** pode ser restaurado em outro do mesmo tipo.
- Um banco novo não herda mais os backups de um removido.
- Se a restauração de um volume falha, os dados de antes voltam. Se o banco ou a aplicação não liga depois, a tela avisa.

## 2.4.0 (26/12/2026)

- **Telas mais fáceis de usar,** a partir de um relatório com 30 pontos (MANUAL, capítulo 49).
- **O erro aparece no campo que precisa de correção,** e não só em um aviso no canto.
- Sem acesso, aplicação que não existe e endereço errado têm cada um a sua explicação, com um caminho para sair dali.
- **"Precisa de você" vem primeiro** na Visão geral. Uma aplicação sem a primeira leitura aparece como "verificando", e não como "sem resposta".
- **"Sucesso com avisos" em amarelo** quando uma etapa passou com ressalvas. Rollback mostra "pulada" nas etapas que não precisou refazer.
- **Auditoria em palavras,** com o nome da aplicação. O código continua na busca e no arquivo exportado.
- **Botão "Resolver"** em cada item da segurança: abre a tela certa ou o passo a passo do servidor.
- Backups mostram o que nunca foi copiado, com "Copiar agora" na linha.
- Promover diz o destino e mostra a versão que vai e a que está no ar.
- Notificações do mesmo dia com a mesma ressalva ficam juntas. Falhas continuam uma a uma.
- **Celular:** aplicações em linhas curtas, uma ação principal por tela e filtros recolhidos.
- **Internet lenta ou fora do ar:** a tela continua com os últimos dados e volta a se atualizar sozinha.
- A página da pipeline avisa quando a imagem **não foi para o registry**. Antes, só aparecia "sucesso" e a falha ficava escondida no log.

## 2.3.1 (26/12/2026)

- O quadro do GitHub e do GitLab diz **por que não abriu**: token recusado, sem permissão, repositório não encontrado, limite de consultas ou site fora do ar.
- Um GitLab próprio que não foi cadastrado agora recebe a explicação de como cadastrar.
- O tempo da pipeline do GitLab conta só enquanto havia job rodando. Antes, somava os dias de espera.

## 2.3.0 (26/12/2026)

- **Conta Git conectada uma vez:** escolha o repositório em uma lista, sem colar um token por aplicação.
- **Projeto inteiro de uma vez:** frontend, backend e banco saem de uma tela só, já com o endereço de um no outro.
- O guia liga sozinho os testes, a migração e o backup que o código já indica.
- **Corrigir e publicar de novo:** quando a falha tem uma correção certa, um clique resolve.
- **Mais linguagens sem Dockerfile:** C#, PHP, Ruby, Rust, C, C++ e programas prontos para Linux, como os do Delphi. Uma linguagem nova é cadastrada pela tela.
- Projetos que só rodam no Windows recebem uma explicação e o caminho.
- **Dependências com falha de segurança** atualizadas por pull request, a pedido ou toda semana.
- **Correção escrita pela IA** em um pull request, para uma pessoa conferir. Vem desligada.
- **`tb up`:** publica o projeto da pasta atual pelo terminal.
- Variáveis públicas do frontend, como `VITE_`, agora chegam ao build do site.

## 2.2.0 (26/12/2026)

- **Voltar o PostgreSQL a um minuto exato,** dentro de um prazo de 3 a 30 dias.
- Restaurar um PostgreSQL não deixa mais o banco pela metade quando o backup tem defeito, nem sobras de depois do backup.
- A lista de aplicações mostra a organização de cada uma e filtra por ela.
- As pessoas de uma organização acompanham os resultados dos testes das aplicações dela.
- Publicar uma versão nova não recarrega mais o proxy sem necessidade. A recarga podia derrubar uma conexão, e a publicação com domínio termina 3 segundos antes.
- Cada versão da Opsteira passa também por testes com Docker de verdade antes de sair.
- O Grafana gasta menos da metade da memória, porque só liga as fontes de dados que a Opsteira usa. O manual (cap. 8) mostra como ligar as outras.
- **Documentação em um lugar só:** guia rápido, instalação, manual e uma página nova da API, com todas as rotas.

## 2.1.0 (26/12/2026)

- **Versões numeradas:** a atualização instala só versões que passaram em todos os testes e mostra antes o que muda.
- **Atualização que volta sozinha:** a versão nova é ensaiada com uma cópia do banco. Se ela não abrir, o painel volta para a de antes.
- **Telegram** como canal de aviso, ao lado de WhatsApp, e-mail e Slack.
- **Cópia fora do servidor:** bancos, volumes e o painel vão cifrados para um armazenamento compatível com S3 ou para outro servidor.
- **Backup dos serviços do Catálogo** e um teste mensal que restaura cada backup num container separado.
- **Avisos por aplicação** de memória, CPU e resposta lenta, e aviso de certificado HTTPS perto de vencer.
- **Aviso quando a própria Opsteira cai,** por um serviço de fora.
- Aviso antes de sair de uma tela com mudanças não salvas.
- O Diagrama cabe inteiro em telas de notebook.
- O número ao lado de Notificações não conta mais o que já foi decidido.
- Grafana e Prometheus atualizados para versões com suporte.

## 2.0.0 (13/12/2026)

- Painel com aplicações, bancos de dados, Catálogo, pipelines, monitoramento, backups e organizações.
