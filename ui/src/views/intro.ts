/* Explicação de cada tela, na primeira visita da pessoa. É um quadro no canto, que não trava a tela: dá para fechar esta ou pular todas.
   O que já foi visto fica na conta (panel/prefs.py). Tela nova no menu: acrescente o texto dela aqui (há um teste que confere). */
import { api } from '../core/api';
import { fill, h, isTyping } from '../core/dom';
import { tile } from '../core/icons';
import { screenName } from '../core/layout';
import { EXTRA, S, staff } from '../core/state';
import { btn, iconBtn } from '../core/ui';

const ALL = '*';
const dev = () => staff('dev');
const admin = () => staff('admin');
const creates = () => dev() || !!S.user!.org?.can_create;

// [para que serve, [o que dá para fazer, quem vê]...]. A chave é o começo do endereço; `app` é a página de uma aplicação
const TEXT: Record<string, [string, ...[string, (() => boolean)?][]]> = {
  '': [
    'O resumo do que está no ar e do que precisa de você.',
    ['O alto da página mostra as pendências, como uma publicação que falhou ou que espera aprovação.'],
    ['A lista mostra cada aplicação, a situação dela e a última publicação. Clique no nome para abrir.'],
    ['A busca, no menu, acha qualquer tela, aplicação ou ajuste pelo nome.'],
  ],
  inbox: [
    'Tudo o que o painel avisou: publicações, falhas, alertas e backups.',
    ['A aba Pedem atenção junta só o que ainda precisa ser resolvido.'],
    ['Avisos parecidos aparecem juntos. Abra um deles para ir direto ao problema.'],
    ['Para receber também por e-mail, Telegram ou Slack, use Integrações, Canais de aviso.', admin],
  ],
  apps: [
    'Cada site, API ou serviço que você publica fica aqui.',
    ['Nova aplicação abre um guia que lê o seu repositório e preenche quase tudo.', creates],
    ['O cartão mostra se ela está no ar, qual é a versão e como foi a última publicação.'],
    ['Clique no nome para ver os detalhes, ou em Abrir para visitar o endereço dela.'],
  ],
  app: [
    'Tudo sobre uma aplicação, separado em abas.',
    ['Publicações mostra cada vez que uma versão foi ao ar, etapa por etapa, com o motivo quando falha.'],
    ['Versões guarda as anteriores, para você voltar se algo der errado.'],
    ['Logs mostra o que a aplicação está escrevendo agora. É o primeiro lugar para olhar quando ela não responde.'],
  ],
  pipeline: [
    'As etapas por onde o código passa até ir ao ar, como testes, segurança e publicação.',
    ['O que você muda aqui vale para todas as aplicações que seguem o padrão.', admin],
    ['Cada aplicação ainda pode ter ajustes próprios, menos no que estiver com o cadeado.'],
    ['Não precisa mexer em nada para começar: o padrão já funciona.'],
  ],
  databases: [
    'Bancos de dados criados e cuidados pelo painel.',
    ['Novo banco cria um PostgreSQL, MariaDB, Redis ou outro, já com senha.', dev],
    ['Vincule o banco a uma aplicação e ela recebe o endereço e a senha em uma variável.', dev],
    ['O cartão mostra se o banco está no ar e quais aplicações usam cada um.'],
  ],
  backups: [
    'As cópias de segurança dos bancos, dos arquivos das aplicações e do próprio painel.',
    ['A lista mostra a agenda e a última cópia de cada item.'],
    ['Copiar o que falta faz agora a cópia de tudo o que ainda não tem nenhuma.', dev],
    ['Em Ajustes, ligue a cópia fora do servidor: ela é o que salva se o disco quebrar.', admin],
  ],
  catalog: [
    'Programas e bancos prontos, instalados com poucos cliques.',
    ['Escolha um programa, confira onde os dados vão ficar e clique em Instalar.'],
    ['A aba Instalados mostra o que já está no ar.'],
    ['A aba Fontes é a lista de lojas de onde vêm os programas.'],
  ],
  groups: [
    'Configurações que várias aplicações usam, guardadas uma vez só.',
    ['Crie um grupo, como o do servidor de e-mail, e escolha quais aplicações o recebem.', dev],
    ['Se a aplicação tiver uma variável com o mesmo nome, vale a dela.'],
  ],
  vaults: [
    'Senhas e chaves guardadas em um cofre, e não no painel.',
    ['A variável da aplicação aponta para o segredo, e o valor é lido na hora de publicar.'],
    ['Conecte um cofre que você já usa ou instale um nesta máquina.'],
  ],
  integrations: [
    'As contas de outros serviços que a Opsteira usa.',
    ['GitHub e GitLab deixam o painel baixar o seu código e mostrar o resultado em cada commit.'],
    ['Canais de aviso define por onde você fica sabendo de uma falha.', admin],
    ['Nenhuma é obrigatória. Conecte só o que for usar.'],
  ],
  monitoring: [
    'O consumo e a saúde do servidor, das aplicações e dos bancos.',
    ['No alto, escolha o período: de uma hora a três dias.'],
    ['A aba Acessos mostra as visitas, e a aba Logs procura um texto nas aplicações.'],
    ['Quando um limite é passado, o painel cria um alerta aqui e em Notificações.'],
  ],
  checks: [
    'Problemas que o painel procura sozinho, a cada poucos minutos.',
    ['Cada achado tem uma gravidade e diz o que fazer. Comece pelos críticos e altos.'],
    ['Se uma porta aberta for esperada, marque como permitida e ela sai da lista.', admin],
  ],
  diagram: [
    'O desenho de como tudo se liga: quem chega, por onde passa e onde os dados ficam.',
    ['Clique em um item para ver os detalhes e as ligações dele.'],
    ['Com problema mostra só o que está falhando.'],
  ],
  security: [
    'O que já está protegido no painel e o que ainda falta.',
    ['Prontidão para produção é uma lista de conferência. Cada item em aberto diz como resolver.'],
    ['Comece pela verificação em duas etapas de quem administra.'],
  ],
  devsecops: [
    'O que é verificado no código e na imagem antes de cada publicação.',
    ['Cada verificação pode só avisar ou impedir a publicação. Você escolhe.'],
    ['Uma exceção libera um achado específico por um tempo, com o motivo registrado.'],
  ],
  servers: [
    'As máquinas onde as aplicações podem rodar.',
    ['Este computador já funciona sem cadastrar nada.'],
    ['Adicionar servidor conecta outra máquina por SSH, e aí você escolhe em qual delas cada aplicação roda.', admin],
  ],
  docker: [
    'Todos os containers desta máquina, criados pelo painel ou não.',
    ['Cada um diz de onde veio: uma aplicação, um banco ou um programa do Catálogo.'],
    ['Os que estão fora do painel foram criados por outro programa. Confira antes de mexer neles.'],
  ],
  storage: [
    'Os discos e as pastas onde bancos e programas guardam os dados.',
    ['Novo local cadastra um disco ou uma pasta, como um SSD só para os bancos.'],
    ['Depois, ao criar um banco ou instalar um programa, você escolhe onde os dados ficam.'],
  ],
  network: [
    'Quem está aberto para fora, quem conversa com quem e em que endereço.',
    ['Portas mostra o que cada programa usa e quem alcança: só este computador ou a rede toda.'],
    ['Domínios liga um endereço, como app.suaempresa.com, a uma aplicação, com HTTPS.'],
  ],
  infra: [
    'Cria servidores e redes a partir de arquivos, com OpenTofu ou Terraform.',
    ['Planejar só mostra o que mudaria. Nada é criado até um administrador aplicar.'],
    ['É uma tela avançada. Para publicar neste computador, você não precisa dela.'],
  ],
  ansible: [
    'Configura vários servidores de uma vez, sempre do mesmo jeito.',
    ['A tela lista as pendências que faltam resolver antes da primeira execução.'],
    ['Simular mostra o que mudaria nos servidores, sem mexer em nada.'],
    ['É uma tela avançada. Para publicar neste computador, você não precisa dela.'],
  ],
  migration: [
    'Ensaia a mudança das suas aplicações para a nuvem da Amazon.',
    ['Mostra o que mudaria, a ordem das etapas e uma estimativa de custo.'],
    ['É só uma simulação: nada é criado na AWS nem alterado aqui.'],
  ],
  clients: [
    'Cada organização tem as próprias pessoas e aplicações, sem ver as das outras.',
    ['Útil para atender mais de uma empresa, escola ou setor no mesmo painel.'],
    ['O Responsável cuida das pessoas da organização dele, sem depender de você.'],
  ],
  org: ['As pessoas e os limites da sua organização.', ['Aqui você vê quem faz parte e quanto a organização pode usar.']],
  users: [
    'Quem entra no painel e o que cada pessoa pode fazer.',
    ['Só leitura vê. Desenvolvedor publica. Administrador muda as configurações e as pessoas.'],
    ['Dê a cada pessoa o próprio usuário: a Auditoria mostra quem fez o quê.'],
  ],
  access: [
    'As regras para entrar no painel.',
    ['Escolha se as duas etapas são obrigatórias e o que uma senha precisa ter.'],
    ['Aqui também ficam a entrada com o Google, os convites e a recuperação de senha.'],
  ],
  audit: [
    'O registro de quem fez o quê, e quando.',
    ['Filtre por pessoa, assunto ou período para achar uma mudança.'],
    ['Exportar baixa todos os registros do filtro.'],
  ],
  doctor: [
    'Confere se o painel tem tudo o que precisa para funcionar.',
    ['O que é obrigatório vem primeiro. Uma ferramenta opcional só faz falta no recurso dela.'],
    ['Instalar o que falta baixa as opcionais, sem senha de administrador da máquina.', admin],
    ['A atualização do painel também fica aqui.', admin],
  ],
  settings: [
    'A sua conta e os ajustes do painel, em abas.',
    ['Em Minha conta, troque a senha e ligue a verificação em duas etapas.'],
    ['Em Acessibilidade, mude o tamanho do texto, o contraste e as dicas. Lá também dá para rever estas explicações.'],
    ['Em Marca, coloque o nome, a logo e a cor da sua empresa.', admin],
  ],
};

const titleOf = key => (key === 'app' ? 'Página da aplicação' : screenName('#/' + key));

/** A explicação do endereço, ou nada: cadastro, página de um item (menos a da aplicação) e guia já se explicam. */
function keyOf(parts, node?) {
  if (parts[0] === 'apps' && parts.length === 2) return parts[1] === 'new' ? null : 'app';
  if (!Object.hasOwn(TEXT, parts[0]) || (node && node.querySelector('.crumbs'))) return null;
  return parts[0];
}

const here = () => location.hash.replace(/^#\/?/, '').split('?')[0].split('/');
const idOf = key => key || 'inicio'; // a Visão geral tem o endereço vazio
const seen = key => S.user!.screens.includes(ALL) || S.user!.screens.includes(idOf(key));

let open: { key: string; box: HTMLElement; asked: boolean } | null = null;

const place = () => document.getElementById('intro');

/** Guarda na conta. Sem rede, vale até recarregar a página. */
function remember(key) {
  if (seen(key)) return;
  S.user!.screens.push(idOf(key));
  api('POST', '/api/me/screens', key === ALL ? { all: true } : { seen: idOf(key) }).catch(() => {});
}

function close(skip = false) {
  if (!open) return;
  const { key, box } = open;
  const inside = box.contains(document.activeElement);
  open = null;
  box.remove();
  remember(skip ? ALL : key);
  if (inside) document.querySelector<HTMLElement>('#main h1')?.focus({ preventScroll: true });
}

/** asked: a pessoa pediu pelo menu; aí não há o que pular. */
function show(key, asked = false) {
  const [what, ...points] = TEXT[key];
  const list = points.filter(([, who]) => !who || who()).map(([text]) => h('li', {}, text));
  const box = h(
    'section',
    { class: 'intro', 'aria-labelledby': 'intro-t' },
    h(
      'div',
      { class: 'intro-h' },
      key === 'app' ? tile('#/apps') : tile('#/' + key),
      h('h2', { id: 'intro-t' }, titleOf(key)),
      iconBtn('x', 'Fechar a explicação', () => close(), 'sm'),
    ),
    h('p', {}, what),
    h('ul', {}, list),
    h(
      'div',
      { class: 'intro-f' },
      !asked &&
        !S.user!.screens.includes(ALL) &&
        btn('Pular todas', () => close(true), 'ghost', { title: 'Não mostrar a explicação das outras telas' }),
      btn('Entendi', () => close()),
    ),
  );
  open = { key, box, asked };
  fill(place()!, box);
  if (asked) box.querySelector<HTMLElement>('.intro-f .btn:last-child')!.focus();
}

/** O roteador chama a cada tela montada. ok: a tela abriu de verdade, e não uma página de erro ou sem acesso. */
EXTRA.arrived = (parts, node, ok) => {
  const key = ok ? keyOf(parts, node) : null;
  if (open && open.key === key) return;
  close(); // foi para outra tela: esta explicação já foi vista
  if (key === null || !place() || !Array.isArray(S.user!.screens) || seen(key) || document.querySelector('.modal')) return;
  show(key);
};

/** Menu da conta, "Como funciona esta tela". */
EXTRA.explain = () => {
  const key = keyOf(here());
  if (key === null) return false;
  close();
  show(key, true);
  return true;
};

/** Configurações, Acessibilidade: volta a mostrar em todas as telas. */
EXTRA.explainAgain = async () => {
  await api('POST', '/api/me/screens', { reset: true });
  S.user!.screens = [];
};

document.addEventListener('keydown', e => {
  if (e.key !== 'Escape' || !open || e.defaultPrevented || document.querySelector('.modal, details.menu[open]')) return;
  if (isTyping(e.target) && !open.box.contains(e.target as Node)) return;
  close();
});
