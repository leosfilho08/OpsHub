/* Organizações: pessoas, aplicações, rede, página pública de status e relatório de uso de cada empresa. */
import { act, api, download } from '../core/api';
import { fill, h } from '../core/dom';
import { named } from '../core/form';
import { money } from '../core/format';
import { go, render } from '../core/router';
import { EXTRA, can } from '../core/state';
import { dataTable } from '../core/table';
import {
  ask,
  btn,
  chk,
  copy,
  crumbs,
  divider,
  drawer,
  empty,
  ext,
  field,
  head,
  item,
  kpis,
  mark,
  menuBtn,
  modal,
  section,
  sel,
  tabsNav,
  toast,
  toggle,
} from '../core/ui';
import { noticesTable } from './clients/notices';
import { membersTable } from './org/members';
import { confirmBreaks, networkPanel } from './org/network';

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
/** Início e fim do período, em segundos. */
function range(p) {
  const now = new Date(),
    month = n => new Date(now.getFullYear(), now.getMonth() + n, 1).getTime() / 1000,
    end = now.getTime() / 1000;
  if (p === 'mes') return [month(0), end];
  if (p === 'ant') return [month(-1), month(0)];
  return [end - 30 * 86400, end];
}

const appsWord = n => (n === 0 ? 'nenhuma aplicação' : n === 1 ? '1 aplicação' : n + ' aplicações');
const LIMIT_HINT =
  'Quantas aplicações o Responsável pode ter na organização, cadastrando por conta própria. Com 0, só a equipe da plataforma cadastra.';

export function create() {
  const name = h('input', { placeholder: 'Padaria Sol', autocomplete: 'off' }),
    limit = h('input', { type: 'number', min: 0, max: 100, value: 3 });
  named({ name, max_apps: limit });
  const [netRow, separated] = toggle(
    'Rede separada no Docker',
    'Os containers desta organização não alcançam os das outras. Recomendado.',
    true,
  );
  drawer(
    'Nova organização',
    'Uma empresa ou cliente, com as próprias pessoas e aplicações.',
    h('div', {}, field('Nome', name), field('Limite de aplicações', limit, '', LIMIT_HINT), h('div', { class: 'mt5' }, netRow)),
    {
      okLabel: 'Criar organização',
      onOk: async () => {
        const body = { name: name.value, max_apps: Number(limit.value), separated: separated.checked };
        const r = await act(() => api('POST', '/api/clients', body), 'Organização criada');
        if (!r) return false;
        go('#/clients/' + r.id);
      },
    },
  );
}

const save = async (c, body) => {
  if (await act(() => api('PUT', '/api/clients/' + c.id, body), 'Salvo')) render();
};

function rename(c) {
  const name = h('input', { value: c.name });
  named({ name });
  modal('Mudar o nome', field('Nome', name), async () => {
    if (!(await act(() => api('PUT', '/api/clients/' + c.id, { name: name.value }), 'Salvo'))) return false;
    render();
  });
}

async function remove(c) {
  const ok = await ask(
    `Remover a organização ${c.name}? As aplicações continuam no ar, sem organização. O histórico de uso dela sai dos relatórios.`,
    {
      type: c.name,
    },
  );
  if (ok && (await act(() => api('DELETE', '/api/clients/' + c.id), 'Organização removida'))) go('#/clients');
}

function chooseApps(c, apps) {
  const picks = apps
    .filter(a => !a.preview_of)
    .map(a => [
      a.id,
      ...chk(
        a.name,
        c.apps.some(x => x.id === a.id),
      ),
    ]);
  const close = drawer(
    'Aplicações de ' + c.name,
    'Uma aplicação fica em uma organização só. Marcar uma que já é de outra faz a mudança.',
    h('div', {}, picks.length ? picks.map(p => p[1]) : h('p', { class: 'hint' }, 'Nenhuma aplicação cadastrada ainda.')),
    {
      okLabel: 'Salvar aplicações',
      onOk: () => {
        const chosen = picks.filter(p => p[2].checked).map(p => p[0]);
        return confirmBreaks(
          force => api('PUT', '/api/clients/' + c.id, { apps: chosen, force }),
          () => {
            close();
            toast('Aplicações salvas');
            render();
          },
          'Mudar mesmo assim',
        );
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
        none: empty('Nenhuma aplicação nesta organização'),
        columns: [
          { name: 'Aplicação', sort: a => a.app, cell: a => a.app },
          { name: 'No ar', sort: a => a.uptime_pct ?? -1, cell: a => (a.uptime_pct == null ? '—' : a.uptime_pct + '%') },
          { name: 'CPU média', sort: a => a.avg_cpu_pct, cell: a => a.avg_cpu_pct + '%' },
          { name: 'Memória média', sort: a => a.avg_mem_mb, cell: a => Math.round(a.avg_mem_mb) + ' MB' },
          { name: 'CPU-horas', sort: a => a.cpu_hours, cell: a => String(a.cpu_hours) },
          { name: 'GB-horas', sort: a => a.gb_hours, cell: a => String(a.gb_hours) },
          { name: 'Publicações', sort: a => a.deploys, cell: a => String(a.deploys) },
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

const peopleTab = c => membersTable({ key: 'org-members', base: `/api/clients/${c.id}/members`, members: c.members, manage: can('admin') });

function appsTab(c, apps) {
  const limit = h('input', { type: 'number', min: 0, max: 100, value: c.max_apps, class: 'w-auto' }),
    pick = cls => can('admin') && btn('Escolher aplicações', () => chooseApps(c, apps), cls);
  return h(
    'div',
    {},
    dataTable({
      key: 'org-apps',
      title: 'Aplicações',
      rows: c.apps,
      order: [0, 'asc'],
      search: a => a.name,
      placeholder: 'Buscar aplicação',
      actions: c.apps.length > 0 && pick('sm'),
      columns: [
        { name: 'Aplicação', sort: a => a.name, cell: a => h('a', { href: '#/apps/' + a.id }, h('b', {}, a.name)) },
        { name: 'Origem', cell: a => h('span', { class: 'wrap muted' }, (apps.find(x => x.id === a.id) || {}).repo_url || '—') },
      ],
      none: empty('Nenhuma aplicação nesta organização', 'As pessoas dela só veem as aplicações escolhidas aqui.', pick('pri')),
    }),
    can('admin') &&
      h(
        'div',
        { class: 'sections mt6' },
        section(
          'Cadastro pela própria organização',
          LIMIT_HINT,
          field('Limite de aplicações', limit),
          h(
            'div',
            { class: 'mt4' },
            btn('Salvar limite', () => save(c, { max_apps: Number(limit.value) })),
          ),
        ),
      ),
  );
}

const networkTab = async c => networkPanel(c, await api('GET', `/api/clients/${c.id}/network`));

async function statusTab(c) {
  const admin = can('admin'),
    link = c.status_url || location.origin + c.status_path,
    title = h('input', { value: c.title || '', placeholder: 'igual ao nome', disabled: !admin });
  const [publicRow, isPublic] = toggle('Página de status pública', 'Quem tem o link vê se as aplicações estão no ar.', c.status_public, {
    disabled: !admin,
  });
  return h(
    'div',
    { class: 'sections' },
    section(
      'Página de status',
      'Mostra só o nome das aplicações, se estão no ar, a disponibilidade de 30 dias e incidentes. Nunca mostra endereços, versões, logs ou variáveis.',
      publicRow,
      field('Título da página', title, 'mt4'),
      admin &&
        h(
          'div',
          { class: 'mt4' },
          btn('Salvar', () => save(c, { status_public: isPublic.checked, title: title.value }), 'pri'),
        ),
    ),
    c.status_public &&
      section(
        'Link',
        'Se vazar, renove: o antigo deixa de funcionar.',
        h('p', { class: 'wrap' }, ext(c.status_path, link)),
        h(
          'div',
          { class: 'row mt3' },
          btn('Copiar link', () => copy(link, 'Link copiado'), 'sm', { icon: 'copy' }),
          admin && btn('Renovar link', () => rotate(c), 'sm', { icon: 'refresh' }),
        ),
      ),
    c.status_public && (await noticesTable(c.id)),
  );
}

function usageTab(c) {
  const prices = PRICES.map(([k, label]) => [k, label, h('input', { type: 'number', min: 0, step: '0.0001', value: c[k] })]);
  return h(
    'div',
    {},
    usage(c),
    can('admin') &&
      h(
        'div',
        { class: 'sections mt6' },
        section(
          'Preços',
          'Usados para calcular o custo do relatório.',
          h(
            'div',
            { class: 'form' },
            prices.map(([, label, input]: any[]) => field(label, input)),
          ),
          h(
            'div',
            { class: 'mt4' },
            btn('Salvar preços', () => save(c, Object.fromEntries(prices.map(([k, , input]: any[]) => [k, Number(input.value)])))),
          ),
        ),
      ),
  );
}

// [endereço, nome, conteúdo, só administrador?]
const TABS = [
  ['pessoas', 'Pessoas', peopleTab],
  ['aplicacoes', 'Aplicações', appsTab],
  ['rede', 'Rede', networkTab, true],
  ['status', 'Página de status', statusTab],
  ['uso', 'Uso e custos', usageTab],
];

async function viewOrganization(id, tab) {
  const [clients, apps] = await Promise.all([api('GET', '/api/clients'), api('GET', '/api/apps')]);
  const c = clients.find(x => String(x.id) === id);
  if (!c)
    return {
      node: h(
        'div',
        {},
        head('Organização não encontrada'),
        empty('Ela pode ter sido removida', null, h('a', { class: 'btn', href: '#/clients' }, 'Ver organizações')),
      ),
    };
  const tabs: any[][] = TABS.filter(t => !t[3] || can('admin')),
    cur = tabs.find(t => t[0] === tab) || tabs[0],
    count = { pessoas: c.members.length, aplicacoes: c.apps.length };
  return {
    node: h(
      'div',
      {},
      crumbs(['#/clients', 'Organizações'], [null, c.name]),
      head(
        c.name,
        `${appsWord(c.apps.length)}, ${c.separated ? 'rede separada' : 'rede comum'}`,
        can('admin') &&
          menuBtn(
            'Ações',
            item('edit', 'Mudar o nome', () => rename(c)),
            divider(),
            item('trash', 'Remover organização', () => remove(c), { danger: true }),
          ),
      ),
      tabsNav(
        'Seções da organização',
        tabs.map(t => [`#/clients/${c.id}/${t[0]}`, t[1], count[t[0]]]),
        `#/clients/${c.id}/${cur[0]}`,
      ),
      await cur[2](c, apps),
    ),
  };
}

async function viewClients(parts) {
  if (parts[1]) return viewOrganization(parts[1], parts[2]);
  const clients = await api('GET', '/api/clients'),
    add = cls => can('admin') && btn('Nova organização', create, cls, { icon: 'plus' });
  return {
    node: h(
      'div',
      {},
      head('Organizações', 'Cada empresa com as próprias pessoas, aplicações e rede', clients.length > 0 && add('pri')),
      dataTable({
        key: 'orgs',
        rows: clients,
        order: [0, 'asc'],
        search: c => [c.name, ...c.apps.map(a => a.name), ...c.members.map(m => m.username)].join(' '),
        placeholder: 'Buscar organização, aplicação ou pessoa',
        columns: [
          { name: 'Organização', sort: c => c.name, cell: c => h('a', { href: '#/clients/' + c.id }, h('b', {}, c.name)) },
          { name: 'Aplicações', sort: c => c.apps.length, cell: c => String(c.apps.length) },
          { name: 'Pessoas', sort: c => c.members.length, cell: c => String(c.members.length) },
          {
            name: 'Rede',
            sort: c => Number(c.separated),
            cell: c => (c.separated ? mark('ok', 'Separada') : mark('muted', 'Comum')),
          },
          {
            name: 'Página de status',
            cell: c => (c.status_public ? ext(c.status_path, 'Abrir') : h('span', { class: 'muted' }, 'Desligada')),
          },
        ],
        none: empty('Nenhuma organização ainda', 'Crie uma para cada empresa ou cliente que usa a plataforma.', add('pri')),
      }),
    ),
  };
}

EXTRA.views.clients = viewClients;
