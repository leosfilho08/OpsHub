/* Diagrama da plataforma: o caminho de quem acessa até os dados, ou o que roda em cada servidor. */
import { api } from '../core/api';
import { fill, h } from '../core/dom';
import { EXTRA } from '../core/state';
import { icon } from '../core/icons';
import { badge, head, iconBtn, kv, segments } from '../core/ui';
import { KIND, flowView, hasProblem, outside, serverView, stateOf } from './diagram/map';
import { actionsOf, linksOf, quickConfig } from './diagram/node';

// Escolhas da tela. Sobrevivem à atualização automática e são esquecidas ao sair dela
const ui: { mode: string; query: string; problems: boolean; selected: string | null; others: boolean } = {
  mode: 'flow',
  query: '',
  problems: false,
  selected: null,
  others: false,
};
addEventListener('hashchange', () => {
  if (!location.hash.startsWith('#/diagram')) Object.assign(ui, { query: '', problems: false, selected: null });
});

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
    const n = byId[ui.selected!],
      near = new Set(n ? n.links.map(l => l.id) : []);
    map.classList.toggle('has-sel', !!n);
    map.querySelectorAll<HTMLElement>('.mp-n').forEach(el => {
      const on = el.dataset.id === ui.selected;
      el.classList.toggle('sel', on);
      el.classList.toggle('near', near.has(el.dataset.id));
      el.setAttribute('aria-pressed', String(on));
    });
    map
      .querySelectorAll<HTMLElement>('.mp-line')
      .forEach(l => l.classList.toggle('on', !!n && [l.dataset.from, l.dataset.to].includes(n.id)));
  };
  const pick = n => {
    ui.selected = n && n.id !== ui.selected ? n.id : null;
    mark();
    paintSide();
  };
  const close = () => {
    const back = map.querySelector<HTMLElement>('.mp-n.sel');
    pick(null);
    if (back) back.focus();
  };

  const summary = () => {
    const apps = g.nodes.filter(n => n.kind === 'app'),
      bad = g.nodes.filter(hasProblem),
      up = apps.filter(n => stateOf(n)[0] === 'success').length;
    return [
      h('h2', {}, 'Resumo'),
      h(
        'p',
        { class: 'muted' },
        apps.length
          ? `${up} de ${apps.length} aplicações funcionando. Clique em um item para ver detalhes e ações.`
          : 'O desenho aparece quando a primeira aplicação for publicada.',
      ),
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
                  h('span', {}, h('button', { type: 'button', class: 'linkish ul', onclick: () => pick(n) }, n.label)),
                  badge(...stateOf(n)),
                ),
              ),
            )
          : h('p', { class: 'muted m0' }, 'Nada com problema agora.'),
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
              h('span', {}, h('a', { href: i.link }, i.label), h('span', { class: 'hint block' }, i.detail)),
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
        iconBtn('x', 'Fechar', close, 'sm'),
      ),
      h('div', { class: 'row mt2' }, badge(...stateOf(n)), h('span', { class: 'muted' }, n.sub)),
      h('div', { class: 'row mt3' }, actionsOf(n)),
      linksOf(n, g.nodes, pick),
      Object.keys(facts).length > 0 && h('details', { class: 'adv mt3' }, h('summary', {}, 'Mais informações'), kv(facts)),
      n.kind === 'app' && !n.parent && h('details', { class: 'adv' }, h('summary', {}, 'Configuração rápida'), quickConfig(n)),
    ];
  };

  function paintSide() {
    const n = byId[ui.selected!];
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
    head('Diagrama', 'O que está no ar e como tudo se liga'),
    h(
      'div',
      { class: 'mp-tools' },
      segments(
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
      segments(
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
      h('div', { class: 'search' }, icon('search'), search),
    ),
    h('div', { class: 'mp-lay' }, map, side),
  );
  new ResizeObserver(() => {
    // o desenho precisa de 776 px com as três colunas; com menos que isso ao lado do resumo (346 px), o resumo desce
    const w = node.offsetWidth;
    node.dataset.w = w >= 1122 ? 'wide' : w > 680 ? 'mid' : 'small';
  }).observe(node);
  return { node, poll: true, every: 15000 };
}

EXTRA.views.diagram = viewDiagram;
