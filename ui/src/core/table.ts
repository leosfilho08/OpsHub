/* Tabela completa: busca, filtros, ordenação e páginas. O que a pessoa escolheu continua valendo quando a tela se atualiza sozinha. */
import type { Kid } from './types';
import { fill, h } from './dom';
import { icon } from './icons';
import { decorateTables, empty, sel } from './ui';
import { read, write } from './prefs';

const STATE = new Map();
const SIZES = [10, 25, 50, 100];
// várias peças na mesma célula andam juntas quando a tabela vira lista no celular
const group = c => (Array.isArray(c) ? h('div', {}, c) : c);
const plain = v =>
  String(v ?? '')
    .normalize('NFD')
    .replace(/\p{M}/gu, '')
    .toLowerCase();
const compare = (a, b) =>
  typeof a === 'number' && typeof b === 'number' ? a - b : plain(a).localeCompare(plain(b), 'pt-BR', { numeric: true });

// Busca já preenchida por quem trouxe a pessoa até aqui (a busca rápida). Sai sozinha quando ela muda de tela.
function showOnly(key, q, hash) {
  const old = STATE.get(key);
  STATE.set(key, { size: 0, sort: null, ...old, q, page: 0, f: {}, only: hash });
}
addEventListener('hashchange', () => {
  for (const st of STATE.values()) if (st.only && st.only !== location.hash) Object.assign(st, { q: '', only: '' });
});

/**
 * key: nome único da tabela (guarda busca, filtros, ordem e página)
 * columns: [{ name, cell(linha), sort(linha)?, cls? }]
 * search(linha): texto pesquisável · filters: [{ id, label, options: [[valor, nome]], test(linha, valor) }]
 * quick: um filtro como os de `filters`, sempre à vista, com quantas linhas cada opção tem
 * brief(linha): [chave, nome]. No celular a linha mostra só a 1ª coluna, as marcadas com brief e as ações; o resto abre em "Detalhes"
 * order: [coluna, 'asc' | 'desc'] · none: nó mostrado quando não há nenhuma linha · title, actions: barra de cima
 */
interface Column {
  name?: string;
  cls?: string;
  /** Valor usado para ordenar; sem ele, a coluna não ordena. */
  sort?: (row: any) => any;
  cell: (row: any, index?: number) => Kid;
}

interface TableOptions {
  /** Guarda a busca, a ordem e a página de cada lista enquanto o painel está aberto. */
  key: string;
  rows: any[];
  columns: (Column | null | undefined | false | any)[];
  search?: (row: any) => string;
  placeholder?: string;
  filters?: any[];
  /** Filtro de um toque, acima da lista. */
  quick?: any;
  order?: any[];
  size?: number;
  /** O que aparece quando a lista está vazia. */
  none?: Kid;
  title?: Kid;
  actions?: Kid;
  rowCls?: (row: any) => string | null;
  /** No celular: [id, nome] da linha, que passa a abrir com "Detalhes". */
  brief?: (row: any) => any[];
  /** Com ela, a lista também pode ser vista em cartões; a escolha fica guardada neste navegador. */
  card?: (row: any) => Kid;
}

function dataTable({
  key,
  rows,
  columns,
  search,
  placeholder = 'Buscar',
  filters = [],
  quick,
  order,
  size = 25,
  none,
  title,
  actions,
  rowCls,
  brief,
  card,
}: TableOptions) {
  const picked = filters.filter(Boolean);
  filters = quick ? [...picked, quick] : picked;
  if (!rows.length)
    return h(
      'div',
      { class: 'dt' },
      title && h('div', { class: 'dt-bar' }, h('h2', {}, title)),
      h('div', { class: 'dt-w' }, none || empty('Nada por aqui ainda.')),
    );
  if (!STATE.has(key)) STATE.set(key, { q: '', page: 0, size, sort: order || null, f: {} });
  const st = STATE.get(key);
  if (!st.size) Object.assign(st, { size, sort: order || null });
  st.open ||= new Set();
  const viewKey = 'tb_view_' + key,
    inCards = () => !!card && read(viewKey) !== 'list';
  const wrap = h('div', { class: 'dt-w' }),
    foot = h('div', { class: 'dt-f' });

  // só aparece no celular; o que a pessoa abriu continua aberto quando a lista se atualiza
  const detailsBtn = (tr, id, label, open) => {
    const b = h(
      'button',
      {
        type: 'button',
        'aria-expanded': String(!!open),
        onclick: () => {
          const now = tr.classList.toggle('open');
          st.open[now ? 'add' : 'delete'](id);
          b.setAttribute('aria-expanded', String(now));
        },
      },
      'Detalhes',
      h('span', { class: 'sr-only' }, ' de ' + label),
      icon('down'),
    );
    return b;
  };

  function draw() {
    const words = plain(st.q).split(/\s+/).filter(Boolean);
    let list = rows.filter(
      r =>
        filters.every(f => !st.f[f.id] || f.test(r, st.f[f.id])) &&
        (!words.length || (t => words.every(w => t.includes(w)))(plain(search!(r)))),
    );
    if (st.sort && columns[st.sort[0]]?.sort) {
      // uma coluna que só aparece às vezes muda a posição das outras
      const [i, dir] = st.sort;
      list = [...list].sort((a, b) => compare(columns[i].sort(a), columns[i].sort(b)) * (dir === 'asc' ? 1 : -1));
    }
    const pages = Math.max(1, Math.ceil(list.length / st.size));
    st.page = Math.min(st.page, pages - 1);
    const from = st.page * st.size,
      shown = list.slice(from, from + st.size);
    const headCell = (c, i) => {
      const on = st.sort && st.sort[0] === i;
      return h(
        'th',
        {
          class: c.cls === 'mono' ? null : c.cls,
          'aria-sort': c.sort ? (on ? (st.sort[1] === 'asc' ? 'ascending' : 'descending') : 'none') : null,
        },
        c.sort
          ? h(
              'button',
              {
                type: 'button',
                onclick: () => {
                  st.sort = [i, on && st.sort[1] === 'asc' ? 'desc' : 'asc'];
                  draw();
                  (wrap.querySelectorAll('th')[i].firstElementChild as HTMLElement).focus();
                },
              },
              c.name,
              icon('down'),
            )
          : c.name || h('span', { class: 'sr-only' }, 'Ações'),
      );
    };
    const asTable = () =>
      h(
        'table',
        {},
        h('thead', {}, h('tr', {}, columns.map(headCell))),
        h(
          'tbody',
          {},
          shown.map(r => {
            const [id, label] = brief ? brief(r) : [],
              open = brief && st.open.has(id);
            const tr = h(
              'tr',
              { class: [rowCls && rowCls(r), brief && 'brief', open && 'open'].filter(Boolean).join(' ') || null },
              columns.map((c, i) =>
                h(
                  'td',
                  { class: [c.cls, brief && i && c.cls !== 'act' && (c.brief ? 'now' : 'extra')].filter(Boolean).join(' ') || null },
                  group(c.cell(r)),
                ),
              ),
            );
            if (brief) tr.append(h('td', { class: 'brief-t' }, detailsBtn(tr, id, label, open)));
            return tr;
          }),
        ),
      );
    const clear = h(
      'button',
      {
        type: 'button',
        class: 'btn sm',
        onclick: () => {
          Object.assign(st, { q: '', f: {}, page: 0 });
          markQuick();
          bar && bar.querySelectorAll<HTMLInputElement>('.search input,select').forEach(i => (i.value = ''));
          draw();
        },
      },
      'Limpar busca e filtros',
    );
    const body = () =>
      inCards()
        ? h(
            'ul',
            { class: 'tiles' },
            shown.map(r => h('li', {}, card!(r))),
          )
        : asTable();
    fill(wrap, shown.length ? body() : empty('Nada encontrado', 'Nenhum item combina com a busca e os filtros.', clear));
    decorateTables(wrap);
    const move = (d, label, name, off) =>
      h(
        'button',
        { type: 'button', class: 'btn icon sm ghost', 'aria-label': label, disabled: off, onclick: () => ((st.page += d), draw()) },
        icon(name),
      );
    const pick = sel(
      SIZES.map(n => [n, n + ' por página']),
      st.size,
      false,
      'Itens por página',
    );
    pick.onchange = () => (Object.assign(st, { size: Number(pick.value), page: 0 }), draw());
    const paged = rows.length > Math.min(st.size, size); // cabe tudo em uma página: não há o que paginar
    foot.hidden = !paged && list.length === rows.length;
    fill(
      foot,
      h('span', { role: 'status' }, list.length ? `${from + 1} a ${from + shown.length} de ${list.length}` : '0 itens'),
      paged &&
        h(
          'div',
          { class: 'row' },
          pick,
          pages > 1 && [
            move(-1, 'Página anterior', 'back', !st.page),
            `${st.page + 1} de ${pages}`,
            move(1, 'Próxima página', 'next', st.page >= pages - 1),
          ],
        ),
    );
  }

  const viewPick = () => {
    const box = h(
      'div',
      { class: 'seg views', role: 'group', 'aria-label': 'Como mostrar' },
      [
        ['cards', 'Cartões', 'grid'],
        ['list', 'Lista', 'rows'],
      ].map(([v, name, pic]) =>
        h(
          'button',
          {
            type: 'button',
            'data-v': v,
            title: 'Ver em ' + name.toLowerCase(),
            'aria-label': name,
            onclick: () => (write(viewKey, v), mark(), draw()),
          },
          icon(pic),
        ),
      ),
    );
    const mark = () =>
      box.querySelectorAll('button').forEach(b => {
        const on = (b.dataset.v === 'cards') === inCards();
        b.classList.toggle('on', on);
        b.setAttribute('aria-pressed', String(on));
      });
    mark();
    return box;
  };

  const quickBar =
    quick &&
    h(
      'div',
      { class: 'quick', role: 'group', 'aria-label': quick.label },
      [['', 'Todas'], ...quick.options].map(([v, name]) =>
        h(
          'button',
          { type: 'button', 'data-v': v, onclick: () => ((st.f[quick.id] = v), (st.page = 0), markQuick(), draw()) },
          name,
          h('span', { class: 'n' }, v ? rows.filter(r => quick.test(r, v)).length : rows.length),
        ),
      ),
    );
  const markQuick = () =>
    quickBar &&
    quickBar.querySelectorAll('button').forEach(b => {
      const on = b.dataset.v === (st.f[quick.id] || '');
      b.classList.toggle('on', on);
      b.setAttribute('aria-pressed', String(on));
    });
  markQuick();

  const q = h('input', { type: 'search', placeholder, 'aria-label': placeholder, value: st.q, autocomplete: 'off' });
  q.oninput = () => (Object.assign(st, { q: q.value, page: 0, only: '' }), draw());
  const picks = picked.map(f => {
    const s = sel([['', f.label], ...f.options], st.f[f.id] || '', false, f.label);
    s.onchange = () => ((st.f[f.id] = s.value), (st.page = 0), draw());
    return s;
  });
  const tools = search && (rows.length > 5 || picked.length > 0 || st.q);
  const bar: HTMLElement | null | false | undefined =
    (title || tools || actions || card || quick) &&
    h(
      'div',
      { class: 'dt-bar' },
      title && h('h2', {}, title),
      quickBar,
      tools && h('div', { class: 'search' }, icon('search'), q),
      tools && picks,
      (actions || card) && h('div', { class: 'row right' }, actions, card && viewPick()),
    );
  draw();
  return h('div', { class: 'dt' }, bar, wrap, foot);
}

export { dataTable, showOnly };
