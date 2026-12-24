/* Diagrama da plataforma: o caminho de quem acessa até os dados, ou o que roda em cada servidor. */
import { api } from '../core/api.js';
import { fill, h } from '../core/dom.js';
import { EXTRA } from '../core/state.js';
import { badge, head, kv } from '../core/ui.js';
import { KIND, flowView, hasProblem, outside, serverView, stateOf } from './diagram/map.js';
import { actionsOf, linksOf, quickConfig } from './diagram/node.js';

// Escolhas da tela. Sobrevivem à atualização automática e são esquecidas ao sair dela
const ui = { mode: 'flow', query: '', problems: false, selected: null, others: false };
addEventListener('hashchange', () => {
  if (!location.hash.startsWith('#/diagram')) Object.assign(ui, { query: '', problems: false, selected: null });
});

const segment = (label, options, current, pick) => {
  const box = h(
    'div',
    { class: 'seg', role: 'group', 'aria-label': label },
    options.map(([v, text]) =>
      h(
        'button',
        {
          type: 'button',
          class: v === current ? 'on' : '',
          'aria-pressed': String(v === current),
          onclick: e => {
            box.querySelectorAll('button').forEach(b => {
              b.classList.toggle('on', b === e.currentTarget);
              b.setAttribute('aria-pressed', String(b === e.currentTarget));
            });
            pick(v);
          },
        },
        text,
      ),
    ),
  );
  return box;
};

async function viewDiagram() {
  const g = await api('GET', '/api/diagram');
  const byId = Object.fromEntries(g.nodes.map(n => [n.id, n]));
  const map = h('div', {}),
    side = h('aside', { class: 'card mp-side', 'aria-label': 'Detalhes' });

  // Buscar mostra o item e quem está ligado a ele: sozinho, ele não explicaria nada
  const visible = () => {
    const q = ui.query.trim().toLowerCase();
    if (!q && !ui.problems) return g.nodes;
    const hit = g.nodes.filter(
      n =>
        (!ui.problems || hasProblem(n)) && (!q || [n.label, n.sub, n.domain, n.repo].filter(Boolean).join(' ').toLowerCase().includes(q)),
    );
    const keep = new Set(hit.flatMap(n => [n.id, ...n.links.map(l => l.id)]));
    return g.nodes.filter(n => keep.has(n.id));
  };

  const mark = () => {
    const n = byId[ui.selected],
      near = new Set(n ? n.links.map(l => l.id) : []);
    map.classList.toggle('has-sel', !!n);
    map.querySelectorAll('.mp-n').forEach(el => {
      const on = el.dataset.id === ui.selected;
      el.classList.toggle('sel', on);
      el.classList.toggle('near', near.has(el.dataset.id));
      el.setAttribute('aria-pressed', String(on));
    });
    map.querySelectorAll('.mp-line').forEach(l => l.classList.toggle('on', !!n && [l.dataset.from, l.dataset.to].includes(n.id)));
  };
  const pick = n => {
    ui.selected = n && n.id !== ui.selected ? n.id : null;
    mark();
    paintSide();
  };
  const close = () => {
    const back = map.querySelector('.mp-n.sel');
    pick(null);
    if (back) back.focus();
  };

  const summary = () => {
    const apps = g.nodes.filter(n => n.kind === 'app'),
      bad = g.nodes.filter(hasProblem),
      up = apps.filter(n => stateOf(n)[0] === 'success').length;
    return [
      h('h2', {}, 'Resumo'),
      h('p', { class: 'muted' }, `${up} de ${apps.length} aplicações funcionando. Clique em um item para ver detalhes e ações.`),
      h(
        'div',
        { class: 'mp-sec' },
        h('h3', {}, 'Precisa de atenção'),
        bad.length
          ? h(
              'ul',
              { class: 'mp-list' },
              bad.map(n =>
                h(
                  'li',
                  {},
                  h(
                    'span',
                    {},
                    h('button', { type: 'button', class: 'linkish', style: 'text-decoration:underline', onclick: () => pick(n) }, n.label),
                  ),
                  badge(...stateOf(n)),
                ),
              ),
            )
          : h('p', { class: 'muted', style: 'margin:0' }, 'Nada com problema agora.'),
      ),
      h(
        'div',
        { class: 'mp-sec' },
        h('h3', {}, 'Integrações'),
        h(
          'ul',
          { class: 'mp-list' },
          g.integrations.map(i =>
            h(
              'li',
              {},
              h('span', {}, h('a', { href: i.link }, i.label), h('span', { class: 'hint', style: 'display:block' }, i.detail)),
              badge(i.ok ? 'success' : 'skipped', i.ok ? 'ligada' : 'desligada'),
            ),
          ),
        ),
      ),
    ];
  };

  const details = n => {
    const facts = { ...(n.repo && { Repositório: `${n.repo} (${n.branch})` }), ...n.detail };
    return [
      h(
        'div',
        { class: 'mp-ih' },
        h('div', {}, h('span', { class: 'hint' }, KIND[n.kind]), h('h2', {}, n.label)),
        h('button', { type: 'button', class: 'btn sm', onclick: close }, 'Fechar'),
      ),
      h('div', { class: 'row', style: 'margin-top:6px' }, badge(...stateOf(n)), h('span', { class: 'muted' }, n.sub)),
      h('div', { class: 'row', style: 'margin-top:12px' }, actionsOf(n)),
      linksOf(n, g.nodes, pick),
      Object.keys(facts).length > 0 &&
        h('details', { class: 'adv', style: 'margin-top:12px' }, h('summary', {}, 'Mais informações'), kv(facts)),
      n.kind === 'app' && !n.parent && h('details', { class: 'adv' }, h('summary', {}, 'Configuração rápida'), quickConfig(n)),
    ];
  };

  function paintSide() {
    const n = byId[ui.selected];
    side.classList.toggle('open', !!n);
    side.scrollTop = 0;
    fill(side, n ? details(n) : summary());
  }
  const paintMap = () => {
    const nodes = visible();
    const others = outside(nodes, pick, ui.others || !!ui.query || ui.problems);
    if (others) others.ontoggle = () => (ui.others = others.open);
    fill(
      map,
      nodes.length
        ? [ui.mode === 'flow' ? flowView(nodes, g.edges, pick) : serverView(nodes, pick), others]
        : h('div', { class: 'card empty' }, ui.query ? 'Nada encontrado com esse nome.' : 'Nada com problema agora.'),
    );
    mark();
  };

  const search = h('input', { type: 'search', placeholder: 'Buscar por nome', 'aria-label': 'Buscar no diagrama', value: ui.query });
  search.oninput = () => {
    ui.query = search.value;
    paintMap();
  };
  paintMap();
  paintSide();
  const node = h(
    'div',
    {
      onkeydown: e => {
        if (e.key === 'Escape' && ui.selected) close();
      },
    },
    head('Diagrama', 'O que está rodando e como tudo se liga'),
    h(
      'div',
      { class: 'mp-tools' },
      segment(
        'Organizar por',
        [
          ['flow', 'Caminho do acesso'],
          ['server', 'Por servidor'],
        ],
        ui.mode,
        v => {
          ui.mode = v;
          paintMap();
        },
      ),
      segment(
        'Mostrar',
        [
          [false, 'Tudo'],
          [true, 'Com problema'],
        ],
        ui.problems,
        v => {
          ui.problems = v;
          paintMap();
        },
      ),
      search,
    ),
    h('div', { class: 'mp-lay' }, map, side),
  );
  new ResizeObserver(() => {
    const w = node.offsetWidth;
    node.dataset.w = w > 980 ? 'wide' : w > 660 ? 'mid' : 'small';
  }).observe(node);
  return { node, poll: true, every: 15000 };
}

EXTRA.views.diagram = viewDiagram;
