/* Backups de bancos, volumes e do painel. */
import { act, api, download } from '../core/api.js';
import { h } from '../core/dom.js';
import { ago, bytes, engineName, when } from '../core/format.js';
import { render } from '../core/router.js';
import { can } from '../core/state.js';
import { dataTable } from '../core/table.js';
import { ask, badge, btn, divider, drawer, empty, field, head, item, kpis, menu, modal, section } from '../core/ui.js';
import { rebuildSection } from './backups-rebuild.js';

const TRIGGER = {
  manual: 'Manual',
  schedule: 'Agendado',
  'pre-deploy': 'Antes do deploy',
  'pre-rollback': 'Antes de voltar versão',
  'pre-restore': 'Antes de restaurar',
};
const KIND = { database: 'Banco', volume: 'Volume', service: 'Cofre', panel: 'Painel' };

const run = async (call, msg) => {
  if (await act(call, msg)) render();
};
const schedule = (p, off = 'desligada') => (p.every_h ? `a cada ${p.every_h} h, guarda ${p.keep}` : off);

function editPolicy(current, name, url) {
  const every = h('input', { type: 'number', value: current.every_h, min: 0, max: 720 }),
    keep = h('input', { type: 'number', value: current.keep, min: 1, max: 90 });
  drawer(
    'Agenda de backup',
    name,
    h(
      'div',
      {},
      field('Repetir a cada (horas)', every, '', '0 desliga.'),
      field(
        'Quantos guardar',
        keep,
        '',
        'Os mais antigos são apagados. Dos feitos antes de deploy, de voltar versão e de restaurar, ficam os 20 mais recentes.',
      ),
    ),
    {
      okLabel: 'Salvar agenda',
      onOk: async () => {
        const body = { every_h: Number(every.value), keep: Number(keep.value) };
        if (!(await act(() => api('PUT', url, body), 'Agenda salva'))) return false;
        render();
      },
    },
  );
}

function restore(b) {
  const typed = h('input', { placeholder: b.ref_name, autocomplete: 'off' });
  modal(
    `Restaurar ${b.ref_name}?`,
    h(
      'div',
      {},
      h('p', {}, 'Os dados atuais são trocados pelo backup de ', h('b', {}, when(b.created_at)), '.'),
      h('p', { class: 'muted' }, 'Antes, o painel guarda o estado atual em outro backup, para você poder desfazer.'),
      field(`Digite “${b.ref_name}” para confirmar`, typed),
    ),
    async () => {
      if (!(await act(() => api('POST', `/api/backups/${b.id}/restore`, { confirm: typed.value }), 'Restaurado'))) return false;
      render();
    },
    'Restaurar',
  );
}

/** Tudo o que pode ser copiado, em uma lista só */
function sources(o) {
  const dbs = o.databases.map(d => ({
    kind: 'database',
    name: d.name,
    detail: engineName(d.engine),
    href: '#/databases',
    schedule: schedule(d),
    on: !!d.every_h,
    last: d.last ? d.last.created_at : 0,
    backup: can('dev') && (() => run(() => api('POST', `/api/databases/${d.id}/backup`), 'Backup criado')),
    policy: can('dev') && (() => editPolicy(d, d.name, `/api/databases/${d.id}/backup-policy`)),
  }));
  const volumes = o.apps
    .filter(a => a.volumes.length)
    .map(a => ({
      kind: 'volume',
      name: a.name,
      detail: a.volumes.map(v => v.path).join(', '),
      href: `#/apps/${a.id}`,
      schedule: schedule(o.volumes),
      on: !!o.volumes.every_h,
      last: null,
      backup: can('dev') && (() => run(() => api('POST', `/api/apps/${a.id}/backup-volumes`), 'Volumes salvos')),
      policy: can('admin') && (() => editPolicy(o.volumes, 'Vale para os volumes de todas as aplicações', '/api/backups/volumes/policy')),
    }));
  const panel = {
    kind: 'panel',
    name: 'Este painel',
    detail: 'usuários, aplicações e segredos',
    schedule: schedule(o.panel),
    on: !!o.panel.every_h,
    last: o.panel.last || 0,
    backup: can('admin') && (() => run(() => api('POST', '/api/backups/panel'), 'Backup do painel criado')),
  };
  return [panel, ...dbs, ...volumes];
}

const sourcesTable = o =>
  dataTable({
    key: 'backup-sources',
    title: 'O que é copiado',
    rows: sources(o),
    search: s => `${s.name} ${s.detail} ${KIND[s.kind]}`,
    placeholder: 'Buscar',
    columns: [
      {
        name: 'Origem',
        sort: s => s.name,
        cell: s => [
          s.href ? h('a', { href: s.href }, h('b', {}, s.name)) : h('b', {}, s.name),
          h('div', { class: 'hint wrap' }, `${KIND[s.kind]} · ${s.detail}`),
        ],
      },
      { name: 'Agenda', sort: s => s.schedule, cell: s => (s.on ? s.schedule : badge('warning', 'desligada')) },
      {
        name: 'Último backup',
        sort: s => s.last || 0,
        cell: s =>
          s.last ? ago(s.last) : s.last === null ? h('span', { class: 'muted' }, 'veja no histórico') : badge('warning', 'nunca'),
      },
      {
        name: '',
        cls: 'act',
        cell: s =>
          menu(
            'Ações de ' + s.name,
            s.backup && item('download', 'Fazer backup agora', s.backup),
            s.policy && item('clock', 'Mudar agenda', s.policy),
          ),
      },
    ],
  });

const historyMenu = b =>
  can('admin') &&
  b.status === 'ok' &&
  b.exists &&
  menu(
    `Ações do backup de ${b.ref_name}`,
    item('download', 'Baixar arquivo', () => download(`/api/backups/${b.id}/download`, b.file)),
    b.kind !== 'panel' && item('undo', 'Restaurar', () => restore(b)),
    divider(),
    item(
      'trash',
      'Apagar',
      async () => {
        if (await ask('Apagar este backup? Não dá para desfazer.')) run(() => api('DELETE', '/api/backups/' + b.id), 'Backup apagado');
      },
      { danger: true },
    ),
  );

const historyTable = items =>
  dataTable({
    key: 'backup-history',
    title: 'Histórico',
    rows: items,
    order: [0, 'desc'],
    search: b => `${b.ref_name} ${KIND[b.kind] || ''} ${b.note} ${b.file}`,
    placeholder: 'Buscar no histórico',
    filters: [
      {
        id: 'kind',
        label: 'Todas as origens',
        options: Object.entries(KIND).filter(([k]) => items.some(b => b.kind === k)),
        test: (b, v) => b.kind === v,
      },
      {
        id: 'status',
        label: 'Todos os resultados',
        options: [
          ['ok', 'Prontos'],
          ['bad', 'Com falha'],
        ],
        test: (b, v) => (b.status === 'ok') === (v === 'ok'),
      },
    ],
    columns: [
      { name: 'Quando', sort: b => b.created_at, cell: b => when(b.created_at) },
      { name: 'Origem', sort: b => b.ref_name, cell: b => [h('b', {}, b.ref_name), h('div', { class: 'hint' }, KIND[b.kind] || b.kind)] },
      { name: 'Motivo', sort: b => TRIGGER[b.trigger] || b.trigger, cell: b => TRIGGER[b.trigger] || b.trigger },
      {
        name: 'Resultado',
        sort: b => (b.status === 'ok' ? b.size : -1),
        cell: b =>
          b.status !== 'ok'
            ? [badge('failed', 'falhou'), b.note && h('div', { class: 'hint wrap' }, b.note)]
            : b.exists
              ? bytes(b.size)
              : [bytes(b.size), h('div', { class: 'hint' }, 'arquivo não está mais no disco')],
      },
      { name: '', cls: 'act', cell: historyMenu },
    ],
    none: empty('Nenhum backup ainda', 'Use “Fazer backup agora” em um item da lista de cima.'),
  });

/** Pasta em outro disco ou na rede que recebe uma cópia de cada backup do painel. */
function outsideCopy(policy) {
  const dir = h('input', { value: policy.backup_copy_to || '', placeholder: '/mnt/backup-externo/terabits', class: 'mono' });
  return section(
    'Cópia fora deste servidor',
    'Cada backup do painel também vai para esta pasta. Ele tem segredos: escolha um lugar que só você acessa.',
    h('p', {}, policy.backup_copy_to ? badge('success', 'ligada') : badge('warning', 'desligada')),
    field('Pasta', dir, '', 'De um disco externo ou de rede já montada. Vazio desliga a cópia.'),
    h(
      'div',
      { class: 'mt4' },
      btn('Salvar pasta', () => run(() => api('PUT', '/api/security/policy', { backup_copy_to: dir.value }), 'Pasta salva'), 'pri'),
    ),
  );
}

async function viewBackups() {
  const [r, policy, rb] = await Promise.all([
    api('GET', '/api/backups'),
    can('admin') ? api('GET', '/api/security/policy') : null,
    can('admin') ? api('GET', '/api/rebuild').catch(e => ({ running: false, missing: [], steps: [], error: e.message })) : null,
  ]);
  const o = r.overview,
    failed = r.items.filter(b => b.status !== 'ok').length,
    unscheduled = o.databases.filter(d => !d.every_h).length,
    last = r.items.find(b => b.status === 'ok');
  const node = h(
    'div',
    {},
    head('Backups', 'Cópias dos bancos, dos volumes das aplicações e do próprio painel'),
    rebuildSection(rb),
    kpis('Resumo dos backups', [
      ['Em disco', bytes(o.total_bytes)],
      ['Último backup', last ? ago(last.created_at) : 'nunca'],
      [
        'Bancos sem agenda',
        unscheduled,
        !o.databases.length ? 'nenhum banco ainda' : unscheduled ? 'ligue a agenda deles' : 'todos agendados',
        unscheduled ? 'warn' : '',
      ],
      ['Falhas no histórico', failed, null, failed ? 'bad' : ''],
    ]),
    sourcesTable(o),
    h('p', { class: 'hint mt3 mb6' }, 'Enquanto um volume é copiado, quem usa ele para por alguns instantes.'),
    policy && h('div', { class: 'sections mb6' }, outsideCopy(policy)),
    historyTable(r.items),
  );
  return rb && rb.running ? { node, poll: true, every: 3000 } : { node };
}

export { viewBackups };
