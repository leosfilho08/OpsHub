/* Desenho do diagrama: as colunas do caminho (entrada, aplicações, bancos), a visão por servidor e as linhas entre os itens. */
import { h, svg } from '../../core/dom.js';
import { APP_STATE } from '../../core/format.js';
import { icon } from '../../core/icons.js';
import { badge } from '../../core/ui.js';

const ICON = {
  app: '#/apps',
  db: '#/databases',
  server: '#/servers',
  proxy: '#/security',
  container: '#/docker',
  monitoring: '#/monitoring',
  infra: '#/infra',
};
const STATE = {
  ok: ['success', 'funcionando'],
  bad: ['failed', 'com problema'],
  paused: ['warning', 'pausado'],
  off: ['skipped', 'parado'],
};

export const KIND = {
  app: 'Aplicação',
  db: 'Banco de dados',
  server: 'Servidor',
  proxy: 'Entrada da internet',
  container: 'Container avulso',
  monitoring: 'Monitoramento',
  infra: 'Infraestrutura',
};
export const stateOf = n => (n.kind === 'app' ? APP_STATE[n.status] : STATE[n.status]) || STATE.off;
export const hasProblem = n => stateOf(n)[0] === 'failed';

const named = (n, kind) => n.links.filter(l => l.kind === kind).map(l => l.label);

/** Botão de um item. `count` aparece na visão por servidor: quantas cópias estão naquela máquina. */
export function card(n, onPick, { count, showServer = true } = {}) {
  const [cls, text] = stateOf(n);
  const where =
    showServer && n.servers?.length && n.servers.map(s => (n.servers.length > 1 ? `${s.label} (${s.count})` : s.label)).join(', ');
  const total = (n.servers || []).reduce((t, s) => t + s.count, 0);
  const facts = count < total ? `${count} de ${total} cópias aqui` : n.sub === '1 cópia' ? '' : n.sub; // uma cópia é o normal: não precisa dizer
  const uses = n.kind === 'app' ? named(n, 'data') : n.kind === 'db' ? named(n, 'data') : n.kind === 'proxy' ? named(n, 'http') : [];
  return h(
    'button',
    {
      type: 'button',
      class: 'mp-n' + (n.parent ? ' child' : '') + (cls === 'failed' ? ' bad' : ''),
      'data-id': n.id,
      'aria-pressed': 'false',
      onclick: () => onPick(n),
    },
    icon(ICON[n.kind]),
    h(
      'span',
      { class: 'b' },
      h('span', { class: 't' }, h('b', {}, n.label), badge(cls, text)),
      n.domain && h('span', { class: 's' }, n.domain),
      facts && h('span', { class: 's' }, facts),
      where && h('span', { class: 'on-srv' }, icon('#/servers'), h('span', {}, 'em ' + where)),
      uses.length > 0 &&
        h('span', { class: 's uses' }, (n.kind === 'app' ? 'usa ' : n.kind === 'db' ? 'usado por ' : 'leva a ') + uses.join(', ')),
    ),
  );
}

// Aplicações com domínio primeiro e as prévias logo abaixo da aplicação de origem; bancos na altura de quem os usa: menos linhas cruzadas
function arrange(nodes) {
  const apps = nodes.filter(n => n.kind === 'app');
  const rank = a => (a.domain ? 0 : a.links.some(l => l.kind === 'data') ? 1 : 2);
  const roots = apps
    .filter(a => !a.parent || !apps.some(p => p.id === a.parent))
    .sort((a, b) => rank(a) - rank(b) || a.label.localeCompare(b.label));
  const ordered = roots.flatMap(r => [r, ...apps.filter(a => a.parent === r.id)]);
  const at = Object.fromEntries(ordered.map((a, i) => [a.id, i]));
  const height = d => {
    const users = d.links.filter(l => l.id in at).map(l => at[l.id]);
    return users.length ? users.reduce((x, y) => x + y, 0) / users.length : Infinity;
  };
  const dbs = nodes.filter(n => n.kind === 'db').sort((a, b) => height(a) - height(b) || a.label.localeCompare(b.label));
  return { apps: ordered, linked: dbs.filter(d => height(d) < Infinity), loose: dbs.filter(d => height(d) === Infinity) };
}

const column = (title, hint, ...items) =>
  h(
    'section',
    { class: 'mp-col', 'aria-label': title },
    h('div', { class: 'mp-h' }, h('h2', {}, title), h('span', { class: 'hint' }, hint)),
    items,
  );
const none = (...text) => h('div', { class: 'mp-none' }, text);

export function flowView(nodes, edges, onPick) {
  const { apps, linked, loose } = arrange(nodes),
    several = new Set(apps.flatMap(a => a.servers.map(x => x.id))).size > 1, // com uma máquina só, repetir o nome dela não ajuda
    make = n => card(n, onPick, { showServer: several }),
    entry = nodes.filter(n => n.kind === 'proxy');
  const inner = apps.filter(a => !a.domain && ['web', 'compose'].includes(a.app_type)).length;
  const lines = svg('svg', { 'aria-hidden': 'true' });
  const flow = h(
    'div',
    { class: 'card mp-flow' + (apps.length > 8 ? ' dense' : '') },
    lines,
    column(
      'Entrada',
      'por onde as pessoas chegam',
      entry.length ? entry.map(make) : none('Nenhum domínio publicado.'),
      inner > 0 && none(`${inner} ${inner === 1 ? 'aplicação abre' : 'aplicações abrem'} só pela rede interna, sem domínio.`),
    ),
    column('Aplicações', `${apps.length} no painel`, apps.length ? apps.map(make) : none('Nenhuma aplicação encontrada.')),
    column(
      'Bancos de dados',
      'onde os dados ficam',
      linked.map(make),
      loose.length > 0 && [h('p', { class: 'mp-sub' }, 'Sem aplicação ligada'), loose.map(make)],
      !linked.length && !loose.length && none('Nenhum banco encontrado.'),
    ),
  );
  wire(flow, lines, edges);
  return flow;
}

// Linhas só entre colunas vizinhas. São refeitas quando o quadro muda de tamanho (janela, texto maior, fonte carregada).
function wire(flow, layer, edges) {
  const at = id => flow.querySelector(`[data-id="${CSS.escape(id)}"]`);
  const lines = edges
    .filter(e => e.kind === 'http' || e.kind === 'data')
    .map(e => ({ e, a: at(e.from), b: at(e.to) }))
    .filter(l => l.a && l.b);
  lines.forEach(l => {
    l.path = svg('path', { class: 'mp-line', 'data-from': l.e.from, 'data-to': l.e.to });
    layer.append(l.path);
  });
  const draw = () => {
    const box = flow.getBoundingClientRect(),
      k = box.width / flow.offsetWidth || 1; // texto ampliado: a medida da tela vira medida do quadro
    // várias linhas no mesmo item saem de alturas diferentes, para não virarem uma só
    const spread = (list, l) => (list.indexOf(l) + 1) / (list.length + 1);
    lines.forEach(l => {
      const a = l.a.getBoundingClientRect(),
        b = l.b.getBoundingClientRect();
      const x1 = (a.right - box.left) / k,
        x2 = (b.left - box.left) / k,
        y1 =
          (a.top -
            box.top +
            a.height *
              spread(
                lines.filter(o => o.a === l.a),
                l,
              )) /
          k,
        y2 =
          (b.top -
            box.top +
            b.height *
              spread(
                lines.filter(o => o.b === l.b),
                l,
              )) /
          k,
        mid = (x1 + x2) / 2;
      l.path.setAttribute('d', `M${x1} ${y1}C${mid} ${y1} ${mid} ${y2} ${x2} ${y2}`);
    });
  };
  new ResizeObserver(draw).observe(flow);
}

export function serverView(nodes, onPick) {
  const apps = nodes.filter(n => n.kind === 'app'),
    servers = nodes.filter(n => n.kind === 'server');
  const part = (title, items) => items.length > 0 && [h('h3', {}, title), h('div', { class: 'mp-grid' }, items)];
  const box = s => {
    const here = apps.filter(a => a.servers.some(x => x.id === s.id)),
      local = s.id === 'server:local',
      dbs = local ? nodes.filter(n => n.kind === 'db') : []; // os bancos do painel sempre rodam na máquina dele
    const [cls, text] = stateOf(s);
    return h(
      'section',
      { class: 'card mp-srv', 'aria-label': s.label },
      h(
        'div',
        { class: 'top' },
        h('div', {}, h('h2', { style: 'margin:0' }, s.label), h('span', { class: 'hint' }, s.sub)),
        h(
          'div',
          { class: 'row' },
          badge(cls, text),
          h('button', { type: 'button', class: 'btn sm', onclick: () => onPick(s) }, 'Detalhes'),
        ),
      ),
      part(
        'Aplicações',
        here.map(a => card(a, onPick, { count: a.servers.find(x => x.id === s.id).count, showServer: false })),
      ),
      part(
        'Bancos de dados',
        dbs.map(d => card(d, onPick)),
      ),
      !here.length && !dbs.length && h('p', { class: 'muted', style: 'margin-bottom:0' }, 'Nada rodando aqui.'),
    );
  };
  const nowhere = apps.filter(a => !a.servers.length);
  return h(
    'div',
    { class: 'mp-srvs' },
    servers.map(box),
    nowhere.length > 0 &&
      h(
        'section',
        { class: 'card mp-srv' },
        h('h2', { style: 'margin:0' }, 'Ainda não estão em nenhum servidor'),
        part(
          'Aplicações',
          nowhere.map(a => card(a, onPick)),
        ),
      ),
  );
}

/** O que existe na máquina mas não faz parte do caminho das aplicações. */
export function outside(nodes, onPick, open) {
  const rest = nodes.filter(n => ['infra', 'monitoring', 'container'].includes(n.kind));
  if (!rest.length) return null;
  return h(
    'details',
    { class: 'card mp-out', open },
    h(
      'summary',
      { style: 'cursor:pointer' },
      h('b', {}, `Outros itens (${rest.length})`),
      h('span', { class: 'hint' }, ' infraestrutura, monitoramento e containers que não são do painel'),
    ),
    h(
      'div',
      { class: 'mp-grid', style: 'margin-top:12px' },
      rest.map(n => card(n, onPick)),
    ),
  );
}
