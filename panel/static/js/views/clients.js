/* Clientes, página pública de status e relatório de uso. */
import { act, api, download } from '../core/api.js';
import { fill, h } from '../core/dom.js';
import { money } from '../core/format.js';
import { icon } from '../core/icons.js';
import { render } from '../core/router.js';
import { EXTRA, can } from '../core/state.js';
import { dataTable } from '../core/table.js';
import { ask, badge, btn, chk, copy, drawer, empty, ext, field, head, item, kpis, kv, menu, sel, toggle } from '../core/ui.js';

const PRICES = [
  ['price_cpu_h', 'Por CPU-hora (R$)'],
  ['price_gb_h', 'Por GB-hora de memória (R$)'],
  ['price_backup_gb', 'Por GB de backup (R$)'],
];
const PERIODS = [
  ['30', 'Últimos 30 dias'],
  ['mes', 'Mês atual'],
  ['ant', 'Mês anterior'],
];
const opened = new Set(); // continua aberto quando a tela é redesenhada

/** Início e fim do período, em segundos. */
function range(p) {
  const now = new Date(),
    month = n => new Date(now.getFullYear(), now.getMonth() + n, 1).getTime() / 1000,
    end = now.getTime() / 1000;
  if (p === 'mes') return [month(0), end];
  if (p === 'ant') return [month(-1), month(0)];
  return [end - 30 * 86400, end];
}

function edit(c, apps) {
  const name = h('input', { value: c?.name || '' }),
    title = h('input', { value: c?.title || '', placeholder: 'igual ao nome' }),
    prices = PRICES.map(([k, label]) => [k, label, h('input', { type: 'number', min: 0, step: '0.0001', value: c ? c[k] : 0 })]),
    picks = apps
      .filter(a => !a.preview_of)
      .map(a => [
        a.id,
        ...chk(
          a.name,
          c?.apps.some(x => x.id === a.id),
        ),
      ]);
  const [publicRow, isPublic] = toggle(
    'Página de status pública',
    'Quem tem o link vê se as aplicações estão no ar.',
    c ? c.status_public : true,
  );
  drawer(
    c ? 'Editar ' + c.name : 'Novo cliente',
    null,
    h(
      'div',
      {},
      field('Nome', name),
      h(
        'div',
        { class: 'fld' },
        h('label', {}, 'Aplicações deste cliente'),
        picks.length ? picks.map(p => p[1]) : h('p', { class: 'hint' }, 'Nenhuma aplicação ainda.'),
      ),
      h('h3', { class: 'mt5 mb3' }, 'Página de status'),
      publicRow,
      field('Título da página', title, 'mt4'),
      h('h3', { class: 'mt5 mb3' }, 'Preços para o relatório de uso'),
      h(
        'div',
        { class: 'form' },
        prices.map(([, label, input]) => field(label, input)),
      ),
    ),
    {
      okLabel: c ? 'Salvar' : 'Criar cliente',
      onOk: async () => {
        const body = {
          name: name.value,
          title: title.value,
          status_public: isPublic.checked,
          ...Object.fromEntries(prices.map(([k, , input]) => [k, Number(input.value)])),
        };
        const chosen = picks.filter(p => p[2].checked).map(p => p[0]);
        if (c) {
          if (!(await act(() => api('PUT', '/api/clients/' + c.id, { ...body, apps: chosen }), 'Salvo'))) return false;
        } else {
          const r = await act(() => api('POST', '/api/clients', body), 'Cliente criado');
          if (!r) return false;
          opened.add(r.id);
          if (chosen.length) await act(() => api('PUT', '/api/clients/' + r.id, { apps: chosen }));
        }
        render();
      },
    },
  );
}

async function rotate(c) {
  if (!(await ask('Gerar um link novo? O link atual deixa de funcionar.'))) return;
  if (await act(() => api('POST', `/api/clients/${c.id}/rotate`), 'Link renovado')) render();
}

/** Consumo do período, com o custo e a planilha para cobrança. */
function usage(c) {
  const out = h('div', { class: 'mt4', 'aria-live': 'polite' }),
    period = sel(PERIODS, '30', false, 'Período do consumo de ' + c.name);
  period.className = 'w-auto';
  const load = async () => {
    const [start, end] = range(period.value),
      query = `start=${start}&end=${end}`,
      r = await act(() => api('GET', `/api/clients/${c.id}/usage?${query}`));
    if (!r) return;
    fill(
      out,
      kpis('Custo do período', [
        ['Total', money(r.cost.total)],
        ['CPU', money(r.cost.cpu)],
        ['Memória', money(r.cost.memory)],
        ['Backups', money(r.cost.backup), r.totals.backup_gb + ' GB'],
      ]),
      dataTable({
        key: 'usage-' + c.id,
        rows: r.apps,
        search: a => a.app,
        placeholder: 'Buscar aplicação',
        none: empty('Nenhuma aplicação neste cliente'),
        columns: [
          { name: 'Aplicação', sort: a => a.app, cell: a => a.app },
          { name: 'No ar', sort: a => a.uptime_pct ?? -1, cell: a => (a.uptime_pct == null ? '—' : a.uptime_pct + '%') },
          { name: 'CPU média', sort: a => a.avg_cpu_pct, cell: a => a.avg_cpu_pct + '%' },
          { name: 'Memória média', sort: a => a.avg_mem_mb, cell: a => Math.round(a.avg_mem_mb) + ' MB' },
          { name: 'CPU-horas', sort: a => a.cpu_hours, cell: a => String(a.cpu_hours) },
          { name: 'GB-horas', sort: a => a.gb_hours, cell: a => String(a.gb_hours) },
          { name: 'Deploys', sort: a => a.deploys, cell: a => String(a.deploys) },
        ],
      }),
      h(
        'div',
        { class: 'row mt3' },
        btn('Baixar planilha para cobrança', () => download(`/api/clients/${c.id}/usage.csv?${query}`, `uso-${c.slug}.csv`), 'sm', {
          icon: 'download',
        }),
      ),
      h('p', { class: 'hint mt3' }, r.note),
    );
  };
  return h('div', {}, h('h2', { class: 'mb3' }, 'Relatório de uso'), h('div', { class: 'row' }, period, btn('Gerar relatório', load)), out);
}

function clientItem(c, apps) {
  const admin = can('admin'),
    link = c.status_url || location.origin + c.status_path;
  return h(
    'details',
    { class: 'it', open: opened.has(c.id), ontoggle: e => (e.target.open ? opened.add(c.id) : opened.delete(c.id)) },
    h(
      'summary',
      { class: 'it-h' },
      h('span', { class: 'logo-box' }, icon('#/clients')),
      h(
        'span',
        { class: 'grow' },
        h('b', {}, c.name),
        h('span', { class: 'hint' }, c.apps.map(a => a.name).join(', ') || 'sem aplicações'),
      ),
      badge(c.status_public ? 'success' : 'skipped', c.status_public ? 'status público' : 'status desligado'),
      h('span', { class: 'chv' }, icon('down')),
    ),
    h(
      'div',
      { class: 'it-b' },
      kv({
        'Página de status': c.status_public ? h('span', { class: 'wrap' }, ext(c.status_path, link)) : 'desligada',
        'Quem entra no painel': h(
          'span',
          {},
          c.users.length ? c.users.join(', ') + ', vendo só estas aplicações. ' : 'ninguém deste cliente ainda. ',
          admin && h('a', { class: 'ul', href: '#/users' }, 'Abrir usuários'),
        ),
      }),
      h(
        'div',
        { class: 'row mt4 mb5' },
        c.status_public && btn('Copiar link', () => copy(link, 'Link copiado'), 'sm', { icon: 'copy' }),
        admin && btn('Editar', () => edit(c, apps), 'sm', { icon: 'edit' }),
        admin &&
          c.status_public &&
          menu(
            'Mais ações de ' + c.name,
            item('refresh', 'Renovar link de status', () => rotate(c), { danger: true }),
          ),
      ),
      usage(c),
    ),
  );
}

async function viewClients() {
  const [clients, apps] = await Promise.all([api('GET', '/api/clients'), api('GET', '/api/apps')]);
  const create = () => btn('Novo cliente', () => edit(null, apps), 'pri', { icon: 'plus' });
  if (clients.length === 1) opened.add(clients[0].id);
  return {
    node: h(
      'div',
      {},
      head('Clientes', 'Página de status e relatório de uso de cada cliente', clients.length > 0 && can('admin') && create()),
      clients.length
        ? h(
            'div',
            { class: 'items' },
            clients.map(c => clientItem(c, apps)),
          )
        : empty('Nenhum cliente ainda', 'Crie um e associe as aplicações dele.', can('admin') && create()),
      h(
        'p',
        { class: 'hint mt4' },
        'A página pública mostra só o nome das aplicações, se estão no ar, a disponibilidade de 30 dias e incidentes. Nunca mostra endereços, versões, logs ou variáveis. Se o link vazar, renove.',
      ),
    ),
  };
}

EXTRA.views.clients = viewClients;
