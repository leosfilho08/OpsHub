/* Diagnóstico, Atualização do painel: versão instalada, o que vem na próxima e a volta para a anterior. */
import { asError } from '../core/errors';
import { act, api } from '../core/api';
import { fill, h } from '../core/dom';
import { count } from '../core/format';
import { linked } from '../core/places';
import { alertBox, badge, btn, drawer, field, menu, modal, section, sel, toast } from '../core/ui';
import { when } from './inbox';

const CHANNELS = [
  ['versions', 'Só versões numeradas (recomendado)'],
  ['every', 'Cada mudança, sem esperar a versão'],
];

/** O CHANGELOG usa **negrito** e nada mais. */
const rich = text => text.split('**').map((part, i) => (i % 2 ? h('b', {}, part) : part));

const versionNotes = v =>
  h(
    'div',
    { class: 'mb4' },
    h('h3', {}, v.version, h('span', { class: 'faint small' }, ' · ' + v.date)),
    h(
      'ul',
      { class: 'mt1 mb0' },
      v.items.map(x => h('li', {}, rich(x))),
    ),
  );

function whatChanged(u) {
  drawer('O que mudou', `Instalada: Opsteira ${u.version}`, h('div', {}, u.history.map(versionNotes)));
}

function channel(u, paint) {
  const pick = sel(CHANNELS, u.channel);
  modal(
    'O que este painel recebe',
    h(
      'div',
      {},
      field('Receber', pick),
      h(
        'p',
        { class: 'hint' },
        'Uma versão só ganha número depois de passar em todos os testes. Cada mudança chega antes, mas pode não ter passado ainda.',
      ),
    ),
    async () => {
      const r = await act(() => api('PUT', '/api/update/channel', { channel: pick.value }), 'Escolha salva');
      if (!r) return false;
      paint(r);
    },
    'Salvar',
  );
}

/** Espera o painel voltar e recarrega a página. */
function reopening(box) {
  fill(box, h('h3', {}, 'Reiniciando…'), h('p', { class: 'muted' }, 'O painel volta em alguns segundos, e esta página recarrega sozinha.'));
  const timer = setInterval(async () => {
    const up = await fetch('/healthz').then(
      r => r.ok,
      () => false, // ainda reiniciando
    );
    if (!up) return;
    clearInterval(timer);
    location.reload();
  }, 2500);
}

function confirmDo(box, { title, text, path, ok, reload }) {
  const pw = h('input', { type: 'password', autocomplete: 'current-password' }),
    code = h('input', { inputmode: 'numeric', placeholder: 'se estiver ativo', maxlength: 16 });
  modal(
    title,
    h('div', {}, h('p', { class: 'hint' }, text), field('Sua senha', pw), field('Código de 2 etapas', code)),
    async () => {
      const r = await act(() => api('POST', path, { password: pw.value, code: code.value }), null);
      if (!r) return false;
      toast(r.message || 'Pronto');
      if (r.restarting) reopening(box);
      else reload();
    },
    ok,
  );
}

function undone(o) {
  return alertBox(
    'bad',
    `A atualização para ${o.to} foi desfeita`,
    `A versão nova não abriu, e o painel voltou sozinho para ${o.from}, ${when(o.at)}. Motivo: ${o.why}`,
  );
}

/** O que vem na próxima atualização. */
function available(u, box, reload) {
  const every = u.channel === 'every',
    name = every ? `${count(u.behind, 'mudança nova', 'mudanças novas')}` : `Versão ${u.latest}`;
  return h(
    'div',
    { class: 'mt4' },
    h('div', { class: 'row mb3' }, badge('running', every ? name : name + ' disponível')),
    u.news.map(versionNotes),
    u.changes.length > 0 &&
      h(
        'ul',
        { class: 'plain-list' },
        u.changes.map(c => h('li', { class: 'hint wrap' }, c)),
      ),
    btn(
      every ? 'Atualizar o painel' : `Atualizar para ${u.latest}`,
      () =>
        confirmDo(box, {
          title: 'Atualizar o painel',
          text: 'O painel guarda um backup, ensaia a versão nova com uma cópia do banco e só então reinicia. Se ela não abrir, a versão atual continua. Leva cerca de meio minuto.',
          path: '/api/update/apply',
          ok: 'Atualizar',
          reload,
        }),
      'pri',
    ),
  );
}

/** Mudanças que já estão no repositório, mas ainda sem número de versão: dá para passar a recebê-las daqui mesmo. */
function unnumbered(u, paint) {
  return h(
    'div',
    { class: 'mt3' },
    h(
      'p',
      { class: 'hint' },
      `${count(u.unnumbered, 'mudança já está', 'mudanças já estão')} no repositório, sem número de versão. ` +
        'Elas podem não ter passado em todos os testes ainda. O painel faz um backup antes e volta sozinho se a versão nova não abrir.',
    ),
    btn(
      'Receber sem esperar a versão',
      async () => {
        const r = await act(() => api('PUT', '/api/update/channel', { channel: 'every' }), 'Este painel agora recebe cada mudança');
        if (r) paint(r);
      },
      'sm',
    ),
  );
}

function nothingNew(u) {
  if (!u.checked_at) return 'Ainda não foi verificado se há versão nova.';
  const at = ` Verificado ${when(u.checked_at)}.`;
  if (u.channel === 'versions' && !u.latest) return `O repositório ainda não tem versão numerada na branch ${u.branch}.` + at;
  return (u.unnumbered ? 'Não há versão nova.' : 'Não há nada novo para instalar.') + at;
}

function rollback(u, box, reload) {
  confirmDo(box, {
    title: 'Voltar à versão anterior',
    text: `O código volta para ${u.previous_name} e o painel reinicia. O banco não é revertido. Se precisar, restaure o backup do painel.`,
    path: '/api/update/rollback',
    ok: 'Voltar',
    reload,
  });
}

function card(u, box, paint) {
  const reload = () => paint();
  const about = u.exact ? `código ${u.sha.slice(0, 7)}` : `código ${u.sha.slice(0, 7)}, com mudanças depois desta versão`;
  return [
    u.undone && h('div', { class: 'mb3' }, undone(u.undone)),
    h(
      'div',
      { class: 'row between' },
      h('div', {}, h('b', {}, `Opsteira ${u.version}`), h('div', { class: 'hint' }, about)),
      h(
        'div',
        { class: 'row' },
        btn(
          'Verificar agora',
          async () => {
            const r = await act(() => api('POST', '/api/update/check'), null);
            if (r) paint(r);
          },
          'sm',
          { icon: 'refresh' },
        ),
        menu(
          'Mais opções da atualização',
          btn('O que mudou em cada versão', () => whatChanged(u)),
          btn('Escolher o que receber', () => channel(u, paint)),
          u.previous && btn(`Voltar para ${u.previous_name}`, () => rollback(u, box, reload), 'dan'),
        ),
      ),
    ),
    u.dirty &&
      h(
        'p',
        { class: 'hint mt3' },
        badge('failed', 'alterações locais'),
        ' Há arquivos modificados à mão. Guarde-os (git stash) antes de atualizar.',
      ),
    u.behind > 0 ? available(u, box, reload) : h('p', { class: 'hint mt3' }, nothingNew(u)),
    u.unnumbered > 0 && unnumbered(u, paint),
    u.running > 0 &&
      h(
        'p',
        { class: 'hint' },
        count(u.running, 'publicação em andamento', 'publicações em andamento') + '. Dá para atualizar quando terminar.',
      ),
  ];
}

/** Aparece na hora e se completa sozinha: o resto da página não espera o git. */
export function updateSection() {
  const box = h('div', {}, h('p', { class: 'muted m0' }, 'Conferindo a versão…'));
  const paint = async (fresh?) => {
    let u = fresh;
    try {
      u ||= await api('GET', '/api/update');
    } catch (e) {
      return fill(box, h('p', { class: 'muted' }, asError(e).message));
    }
    if (!u.supported)
      return fill(box, h('p', { class: 'muted m0' }, linked(u.reason || 'Atualização pela interface indisponível nesta instalação.')));
    fill(box, ...card(u, box, paint));
  };
  paint();
  return section('Atualização do painel', 'Instala a versão nova com backup antes, e volta sozinha se ela não abrir.', box);
}
