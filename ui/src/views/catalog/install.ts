/* Catálogo: lista de aplicativos e a janela de instalação. */
import { act, api } from '../../core/api';
import { appLogo } from '../../core/app-logo';
import { fill, h } from '../../core/dom';
import { bytes, count } from '../../core/format';
import { icon } from '../../core/icons';
import { can } from '../../core/state';
import { secret } from '../../core/secret';
import { alertBox, empty, field, mark, modal, toast } from '../../core/ui';
import { addPlace } from '../storage';
import { activeFor, bar, follow, openInstall, watch } from './live';

export const slug = s =>
  String(s)
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, '-')
    .replace(/^-+|-+$/g, '')
    .slice(0, 30);

// Variáveis que quase todo aplicativo pede e ninguém é obrigado a conhecer. Ficam em "Avançado", com o valor que costuma funcionar.
const zone = () => Intl.DateTimeFormat().resolvedOptions().timeZone || 'UTC';
const COMMON = {
  PUID: ['Usuário do Linux dono dos arquivos (PUID)', 'Deixe 1000 se você não sabe: é o primeiro usuário criado no Ubuntu.'],
  PGID: ['Grupo do Linux dono dos arquivos (PGID)', 'Deixe 1000 se você não sabe.'],
  UMASK: ['Permissão dos arquivos novos (UMASK)', 'Deixe como está se você não sabe.'],
  UMASK_SET: ['Permissão dos arquivos novos (UMASK_SET)', 'Deixe como está se você não sabe.'],
  TZ: ['Fuso horário (TZ)', 'Preenchido com o fuso deste computador.'],
};

let hintId = 0;
// Rótulo, campo e explicação, com a explicação ligada ao campo para o leitor de tela.
function row(label, input, hint) {
  const id = 'ih' + ++hintId;
  if (hint) (input.matches('input,select') ? input : input.querySelector('input') || input).setAttribute('aria-describedby', id);
  return h('div', { class: 'frow' }, field(label, input), hint && h('div', { class: 'hint', id }, hint));
}

// Melhor lugar primeiro: disponível, que não seja pasta temporária, com mais espaço.
async function storagePicker() {
  const locs = (await api('GET', '/api/storage')).sort((a, b) => b.ok - a.ok || a.temporary - b.temporary || b.free - a.free);
  const sel = h(
    'select',
    {},
    locs.map(l =>
      h('option', { value: l.id, disabled: !l.ok }, `${l.name}: ${l.path} (${l.ok ? bytes(l.free) + ' livres' : 'indisponível'})`),
    ),
  );
  const info = h('div', { 'aria-live': 'polite' });
  const upd = () => {
    const l = locs.find(x => String(x.id) === sel.value);
    if (!l) return fill(info);
    if (l.temporary)
      return fill(
        info,
        h(
          'div',
          { class: 'note warn' },
          h('b', {}, 'Esta é uma pasta temporária'),
          h('p', {}, 'O sistema pode apagar arquivos antigos dali sozinho. Prefira outro local, como uma pasta em /srv ou outro disco.'),
          h('a', { href: '#/storage', onclick: () => document.querySelector('.modal')?.remove() }, 'Cadastrar outro local'),
        ),
      );
    fill(
      info,
      h(
        'div',
        { class: 'hint' },
        l.ok ? l.warning.charAt(0).toUpperCase() + l.warning.slice(1) || `Disco ${l.device || '?'} (${l.fstype}).` : l.problem,
      ),
    );
  };
  sel.onchange = upd;
  upd();
  return { locs, sel, info };
}

const choice = (name, value, on, title, text) =>
  h(
    'label',
    { class: 'pick' },
    h('input', { type: 'radio', name, value, checked: on }),
    h('span', {}, h('b', {}, title), h('span', { class: 'hint' }, text)),
  );

function envFields(d) {
  const inputs = {},
    main: Node[] = [],
    more: Node[] = [];
  for (const e of d.env.filter(x => !x.preset)) {
    const known = COMMON[e.name];
    const input = e.secret
      ? secret({ placeholder: 'em branco: o painel cria uma senha forte', label: e.label || e.name })
      : h('input', { autocomplete: 'off', placeholder: e.example ? 'exemplo da loja: ' + e.example : '' });
    input.value = e.name === 'TZ' && /^$|utc|^\$/i.test(e.default || '') ? zone() : e.default || '';
    inputs[e.name] = [input, e.secret];
    const named = e.label && e.label !== e.name ? `${e.label} (${e.name})` : e.name;
    const label = (known ? known[0] : named) + (e.required && !e.secret ? ' (obrigatório)' : '');
    const hint = known ? known[1] : e.example ? 'Opcional. O valor da loja era só um exemplo da rede de quem a escreveu.' : '';
    // à vista fica só o que pede uma decisão: senhas e o que está vazio e é obrigatório
    (e.secret || (e.required && !input.value) ? main : more).push(row(label, input, hint));
  }
  return { inputs, main, more };
}

export async function installDialog(it) {
  const d = await act(() => api('GET', '/api/catalog/items/' + it.id));
  if (!d) return;
  if (d.unsupported) return toast('Não instalável: ' + d.unsupported, true);
  const needDisk = d.volumes.length > 0;
  const sp = needDisk ? await storagePicker() : null;
  if (needDisk && !sp!.locs.some(l => l.ok)) {
    return modal(
      'Escolha onde guardar os dados',
      h(
        'div',
        {},
        h('p', {}, `${d.title} grava dados em disco. Escolha um disco ou uma pasta deste computador; se ela não existir, a Opsteira cria.`),
      ),
      () => void addPlace(() => installDialog(it)), // cadastra ali mesmo e volta para a instalação
      'Escolher a pasta',
    );
  }
  const clean = slug(d.title.replace(/\(.*?\)/g, ''));
  const free = clean.length > 2 ? clean : slug(d.key),
    used = d.installed.map(x => x.name);
  let nth = 2;
  while (used.includes(free + '-' + nth)) nth++;
  const name = h('input', { value: used.includes(free) ? free + '-' + nth : free, autocomplete: 'off', spellcheck: false });
  const env = envFields(d);
  const discard = h('input', { type: 'checkbox' });
  const access = !d.stack && !d.engine && !d.is_db && d.ports.length > 0;
  const text = d.summary || d.description || 'A loja não descreve este aplicativo.';
  const about = h('p', { class: 'about' }, text);
  const long = text.length > 170;
  const original = d.description && d.description !== d.summary; // o texto da loja, quase sempre em inglês
  const technical = d.stack
    ? [
        [
          'Serviços',
          d.stack.services.map(s => h('span', { class: 'ln' }, `${s.name}: ${s.image}${s.name === d.stack.main ? ' (tela)' : ''}`)),
        ],
        ['Porta da tela', d.stack.port],
        [
          'Dados',
          d.stack.volumes.length
            ? count(d.stack.volumes.length, 'volume', 'volumes') + ' do Docker, só deste aplicativo'
            : 'não guarda dados',
        ],
      ]
    : [
        ['Imagem', d.image],
        ['Portas', d.ports.length ? d.ports.map(p => p.container + '/' + p.proto).join(', ') : 'nenhuma'],
        ['Pastas de dados', needDisk ? d.volumes.map(v => v.container).join(', ') : 'nenhuma'],
      ];
  const body = h(
    'div',
    { class: 'inst-form' },
    h(
      'div',
      { class: 'inst-top' },
      appLogo(d.title, d.logo),
      h(
        'div',
        { class: 'grow' },
        about,
        long &&
          h(
            'button',
            {
              class: 'linkish',
              'aria-expanded': 'false',
              onclick: e => {
                const open = about.classList.toggle('open');
                e.currentTarget.textContent = open ? 'Mostrar menos' : 'Ler tudo';
                e.currentTarget.setAttribute('aria-expanded', String(open));
              },
            },
            'Ler tudo',
          ),
      ),
    ),
    d.engine && h('div', { class: 'note' }, 'Banco integrado: terá backup agendado, URL de conexão e vínculo com aplicações.'),
    row(
      d.stack ? 'Nome da aplicação' : 'Nome',
      name,
      d.stack ? 'Vira uma aplicação do painel, com registro, versões e variáveis próprias.' : 'Só letras minúsculas, números e hífen.',
    ),
    needDisk && h('div', { class: 'frow' }, field('Onde guardar os dados', sp!.sel), sp!.info),
    access &&
      h(
        'fieldset',
        { class: 'frow' },
        h('legend', {}, 'Quem pode abrir'),
        choice('acesso', 'local', true, 'Só este servidor', 'Mais seguro. Dá para liberar depois, em Instalados.'),
        choice('acesso', 'rede', false, 'Toda a rede', 'Outros computadores e celulares abrem pelo endereço do servidor.'),
      ),
    env.main,
    d.stack && h('label', { class: 'opt' }, discard, h('span', {}, 'Apagar os dados de uma instalação anterior com este nome, se houver.')),
    env.more.length > 0 &&
      h(
        'details',
        { class: 'more' },
        h('summary', {}, `Avançado (${env.more.length} ${env.more.length === 1 ? 'opção já preenchida' : 'opções já preenchidas'})`),
        env.more,
      ),
    h(
      'details',
      { class: 'more' },
      h('summary', {}, 'O que será instalado'),
      h(
        'div',
        { class: 'kv' },
        technical.flatMap(([k, v]) => [h('div', {}, k), h('div', { class: 'mono' }, v)]),
        original && [h('div', {}, 'Texto da loja'), h('div', {}, d.description)],
      ),
    ),
    d.warnings.length > 0 &&
      h(
        'div',
        { class: 'note warn' },
        h('b', {}, 'Bom saber'),
        h(
          'ul',
          {},
          d.warnings.map(w => h('li', {}, w.charAt(0).toUpperCase() + w.slice(1))),
        ),
      ),
  );
  modal(
    'Instalar ' + d.title,
    body,
    async () => {
      const values = {};
      Object.entries(env.inputs).forEach(([k, [i, isSecret]]: [string, any]) => {
        if (i.value !== '' || !isSecret) values[k] = i.value; // campo comum apagado vai vazio: o painel não cria a variável
      });
      const r = await act(() =>
        api('POST', '/api/catalog/installs', {
          item_id: it.id,
          name: name.value,
          storage_id: sp ? +sp.sel.value : null,
          env: values,
          expose: !!body.querySelector('input[value=rede]:checked'),
          discard: discard.checked,
        }),
      );
      if (!r) return false;
      follow(r.id);
    },
    'Instalar',
    'install',
  );
}

const pageSize = () => (matchMedia('(max-width: 900px)').matches ? 12 : 60); // no celular a vitrine vem aos poucos

const PLACE = { app: id => '#/apps/' + id, database: id => '#/databases/' + id, service: () => '#/catalog/installed' };

const card = i => {
  const foot = h('div', { class: 'cat-f' }),
    again = h('div', { class: 'row hint mt2' });
  let shown, busy;
  const refresh = async () => {
    const d = await api('GET', '/api/catalog/items/' + i.id).catch(() => null);
    if (!d) return;
    i.installed = d.installed;
    shown = null;
    paint();
  };
  function paint() {
    const job = activeFor(i.id);
    if (busy && !job) void refresh(); // terminou agora: confere se ficou instalado
    busy = !!job;
    const mine = i.installed || [];
    const key = job ? job.percent + job.status : 'parado';
    if (key === shown) return;
    const held = foot.contains(document.activeElement);
    shown = key;
    const install = (cls, text) =>
      h('button', { type: 'button', class: cls, 'aria-label': `${text} ${i.title}`, onclick: () => installDialog(i) }, text);
    fill(
      foot,
      job
        ? [h('button', { type: 'button', class: 'btn sm', onclick: () => openInstall(job.id) }, job.percent + '%'), bar(job)]
        : mine.length
          ? h('a', { class: 'btn sm', href: PLACE[mine[0].kind](mine[0].id), 'aria-label': 'Ver ' + i.title }, 'Ver')
          : can('admin') && install('btn sm', 'Instalar'),
    );
    again.hidden = !mine.length;
    fill(
      again,
      mine.length > 0 && [
        mine.map(x => (x.ok ? mark('ok', 'Instalado: ' + x.name) : mark('warn', 'A instalação não terminou: ' + x.name))),
        can('admin') && !job && install('linkish a', 'Instalar outra cópia'),
      ],
    );
    if (held) foot.querySelector<HTMLElement>('button,a')?.focus();
  }
  if (!i.unsupported || (i.installed || []).length) watch(foot, paint);
  const kind = [i.source, i.is_db && 'banco', i.stack && 'vários serviços'].filter(Boolean).join(' · ');
  return h(
    'article',
    { class: 'card cat-card' + (i.unsupported ? ' dim' : '') },
    h(
      'div',
      { class: 'cat-h' },
      appLogo(i.title, i.logo),
      h('div', { class: 'grow' }, h('h2', {}, i.title), h('div', { class: 'muted' }, kind)),
      foot,
    ),
    h('p', { class: 'cat-desc' }, i.description || 'A loja não descreve este aplicativo.'),
    again,
    i.unsupported && h('p', { class: 'hint mt2 mb0' }, mark('warn', 'Não dá para instalar: ' + i.unsupported)),
  );
};

export async function tabCatalog() {
  const q = h('input', {
    type: 'search',
    placeholder: 'Buscar aplicativo ou banco',
    'aria-label': 'Buscar no catálogo',
  });
  const onlyDb = h('input', { type: 'checkbox' }),
    showBlocked = h('input', { type: 'checkbox' }),
    source = h('select', { 'aria-label': 'Loja', class: 'w-auto' }, h('option', { value: '' }, 'Todas as lojas'));
  const grid = h('div', { class: 'grid g3 cat-grid' }),
    count = h('div', { class: 'hint mb3', 'aria-live': 'polite' }),
    more = h('div', { class: 'tc mt4 mb4' });
  let t, asked;
  const load = async (offset = 0) => {
    const params = new URLSearchParams({ q: q.value, source: source.value, offset: String(offset), limit: String(pageSize()) });
    if (onlyDb.checked) params.set('db', '1');
    if (showBlocked.checked) params.set('blocked', '1');
    const mine = (asked = params.toString());
    const r = await act(() => api('GET', '/api/catalog/page?' + mine));
    if (!r || mine !== asked) return; // já existe uma busca mais nova
    if (source.options.length === 1) source.append(...r.sources.map(s => h('option', { value: s }, s)));
    fill(
      count,
      `${r.total} ${r.total === 1 ? 'item' : 'itens'}` +
        (r.hidden && !showBlocked.checked ? ` (${r.hidden} ocultos por não serem instaláveis)` : ''),
    );
    if (!offset) fill(grid);
    grid.append(...r.items.map(card));
    if (!r.total)
      grid.append(
        empty('Nada encontrado', 'Mude a busca ou baixe mais lojas.', h('a', { class: 'btn', href: '#/catalog/sources' }, 'Ver fontes')),
      );
    const next = offset + r.items.length;
    fill(more, next < r.total && h('button', { class: 'btn', onclick: () => load(next) }, `Mostrar mais (${r.total - next} restantes)`));
  };
  q.oninput = () => {
    clearTimeout(t);
    t = setTimeout(load, 250);
  };
  onlyDb.onchange = showBlocked.onchange = source.onchange = () => load();
  await load();
  return h(
    'div',
    {},
    !can('admin') && h('div', { class: 'mb4' }, alertBox('info', 'Só administradores instalam', 'Você pode procurar e ver o que existe.')),
    h(
      'div',
      { class: 'dt-bar' },
      h('div', { class: 'search' }, icon('search'), q),
      source,
      h('label', { class: 'opt' }, onlyDb, 'Só bancos'),
      h('label', { class: 'opt' }, showBlocked, 'Mostrar os não instaláveis'),
    ),
    count,
    grid,
    more,
    h(
      'details',
      { class: 'more' },
      h('summary', {}, 'Como o painel trata os aplicativos das lojas'),
      h(
        'p',
        {},
        'O painel não executa o arquivo da loja: lê só imagem, portas, variáveis e pastas, recusa o que pede poder de root (privileged, devices, docker.sock, rede do host…) e grava os dados no disco que você escolher. Aplicativos com vários serviços viram uma aplicação Docker Compose e guardam os dados em volumes do Docker.',
      ),
    ),
  );
}
