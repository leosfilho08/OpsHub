/* Backups de bancos, volumes e do painel. */
import { act, api, download } from '../core/api';
import { h } from '../core/dom';
import { ago, bytes, count, engineName, when } from '../core/format';
import { render } from '../core/router';
import { can } from '../core/state';
import { dataTable } from '../core/table';
import { ask, badge, btn, divider, drawer, empty, field, head, item, kpis, menu, modal, tabsNav, toast } from '../core/ui';
import { offsiteSection } from './backups-offsite';
import { rebuildSection } from './backups-rebuild';
import { serviceBackup } from './backups-service';
import { restoreTestSection, testCell, testNow, testsOf } from './backups-test';

const TRIGGER = {
  manual: 'Manual',
  schedule: 'Agendado',
  'pre-deploy': 'Antes de publicar',
  'pre-rollback': 'Antes de voltar versão',
  'pre-update': 'Antes de atualizar',
  'pre-restore': 'Antes de restaurar',
  offsite: 'Trazido de fora',
  pitr: 'Momento escolhido',
};
const KIND = { database: 'Banco', volume: 'Volume', service: 'Serviço', panel: 'Painel' };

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
        'Os mais antigos são apagados. Dos feitos antes de publicar, de voltar versão e de restaurar, ficam os 20 mais recentes.',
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

/** Bancos que recebem o backup enquanto atendem: quem grava neles precisa parar */
const PAUSES_APPS = ['mysql', 'mariadb', 'mongo'];

/** `dbs`: os bancos de agora. Se o do backup foi removido, a pessoa escolhe outro do mesmo tipo. */
function restore(b, dbs) {
  const options = b.gone ? dbs.filter(d => d.engine === b.engine) : [];
  if (b.gone && !options.length)
    return modal(
      'Falta um banco para receber este backup',
      h(
        'p',
        {},
        `O banco ${b.ref_name} foi removido. `,
        b.engine ? `Crie um banco ${engineName(b.engine)} em ` : 'Não reconheci o tipo deste backup. Veja os bancos em ',
        h('a', { href: '#/databases' }, 'Bancos de dados'),
        b.engine ? ' e volte aqui para restaurar nele.' : '.',
      ),
    );
  const target = h('select', {}, ...options.map(d => h('option', { value: d.id }, d.name))),
    typed = h('input', { autocomplete: 'off' }),
    label = h('span', {}),
    destination = () => (b.gone ? options.find(d => d.id === Number(target.value)).name : b.ref_name),
    engine = b.gone ? b.engine : (dbs.find(d => d.name === b.ref_name) || {}).engine;
  const relabel = () => {
    label.textContent = `Digite “${destination()}” para confirmar`;
    typed.placeholder = destination();
  };
  target.addEventListener('change', relabel);
  relabel();
  modal(
    `Restaurar ${b.ref_name}?`,
    h(
      'div',
      {},
      b.trigger === 'pitr'
        ? h('p', {}, 'Os dados atuais são trocados pelos do backup, ', h('b', {}, b.note), '.')
        : h('p', {}, 'Os dados atuais são trocados pelo backup de ', h('b', {}, when(b.created_at)), '.'),
      h('p', { class: 'muted' }, 'Antes, o painel guarda o estado atual em outro backup, para você poder desfazer.'),
      (b.kind === 'volume' || (b.kind === 'database' && PAUSES_APPS.includes(engine))) &&
        h('p', { class: 'muted' }, 'As aplicações que usam estes dados saem do ar durante a restauração e voltam sozinhas.'),
      b.gone &&
        field('Restaurar em qual banco', target, '', `O banco ${b.ref_name} foi removido. Os dados do banco escolhido serão trocados.`),
      field(label, typed),
    ),
    async () => {
      if (
        !(await act(
          () => api('POST', `/api/backups/${b.id}/restore`, { confirm: typed.value, target: b.gone ? Number(target.value) : 0 }),
          'Restaurado',
        ))
      )
        return false;
      render();
    },
    'Restaurar',
  );
}

/** Tudo o que pode ser copiado, em uma lista só */
function sources(o) {
  const dbs = o.databases.map(d => ({
    kind: 'database',
    id: d.id,
    name: d.name,
    detail: engineName(d.engine) + (d.pitr_days ? ' · volta a qualquer minuto' : ''),
    href: '#/databases',
    schedule: schedule(d),
    on: !!d.every_h,
    last: d.last ? d.last.created_at : 0,
    call: can('dev') && (() => api('POST', `/api/databases/${d.id}/backup`)),
    policy: can('dev') && (() => editPolicy(d, d.name, `/api/databases/${d.id}/backup-policy`)),
  }));
  const volumes = o.apps
    .filter(a => a.volumes.length)
    .map(a => ({
      kind: 'volume',
      id: a.id,
      name: a.name,
      detail: a.volumes.map(v => v.path).join(', '),
      href: `#/apps/${a.id}`,
      schedule: schedule(o.volumes),
      on: !!o.volumes.every_h,
      last: a.last || 0,
      call: can('dev') && (() => api('POST', `/api/apps/${a.id}/backup-volumes`)),
      policy: can('admin') && (() => editPolicy(o.volumes, 'Vale para os volumes de todas as aplicações', '/api/backups/volumes/policy')),
    }));
  const panel = {
    kind: 'panel',
    name: 'Este painel',
    detail: 'usuários, aplicações e segredos',
    schedule: schedule(o.panel),
    on: !!o.panel.every_h,
    last: o.panel.last || 0,
    call: can('admin') && (() => api('POST', '/api/backups/panel')),
  };
  const services = o.services.map(s => ({
    kind: 'service',
    id: s.id,
    name: s.name,
    detail: s.copied.join(', ') + (s.left_out.length ? ` · sem ${s.left_out.join(', ')}` : ''),
    href: '#/catalog/installed',
    schedule: schedule(s),
    on: !!s.every_h,
    last: s.last || 0,
    call: can('admin') && (() => api('POST', `/api/services/${s.id}/backup`)),
    policy: can('admin') && (() => serviceBackup(s)),
    policyLabel: 'Escolher pastas e agenda',
  }));
  const vault = o.vault && {
    kind: 'service',
    id: o.vault.id,
    name: o.vault.name,
    detail: 'cofre de segredos',
    href: '#/vaults',
    schedule: schedule(o.vault),
    on: true,
    last: o.vault.last || 0,
  };
  return [panel, ...dbs, ...volumes, ...services, vault].filter(Boolean).map(s => ({
    ...s,
    tests: testsOf(o.restore, s.kind, s.id),
    backup: s.call && (() => run(s.call, 'Backup criado')),
  }));
}

const sourcesTable = list =>
  dataTable({
    key: 'backup-sources',
    title: 'O que é copiado',
    rows: list,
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
        cell: s => (s.last ? ago(s.last) : badge('warning', 'nunca')),
      },
      {
        name: 'Teste de restauração',
        sort: s => (s.tests.length ? Number(s.tests.every(t => t.ok)) + 1 : 0),
        cell: s => testCell(s.tests),
      },
      {
        name: '',
        cls: 'act',
        cell: s => [
          !s.last && s.backup && btn('Copiar agora', s.backup, 'sm', { 'aria-label': 'Copiar agora: ' + s.name }),
          menu(
            'Ações de ' + s.name,
            s.backup && item('download', 'Fazer backup agora', s.backup),
            s.policy && item('clock', s.policyLabel || 'Mudar agenda', s.policy),
            can('admin') && s.last > 0 && item('check', 'Testar restauração', () => testNow({ kind: s.kind, ref_id: s.id || null })),
          ),
        ],
      },
    ],
  });

const historyMenu = (b, dbs) =>
  can('admin') &&
  b.status === 'ok' &&
  b.exists &&
  menu(
    `Ações do backup de ${b.ref_name}`,
    item('download', 'Baixar arquivo', () => download(`/api/backups/${b.id}/download`, b.file)),
    b.kind !== 'panel' && item('undo', 'Restaurar', () => restore(b, dbs)),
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

const historyTable = (items, dbs) =>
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
      {
        name: 'Origem',
        sort: b => b.ref_name,
        cell: b => [h('b', {}, b.ref_name), h('div', { class: 'hint' }, (KIND[b.kind] || b.kind) + (b.gone ? ' removido' : ''))],
      },
      { name: 'Motivo', sort: b => TRIGGER[b.trigger] || b.trigger, cell: b => TRIGGER[b.trigger] || b.trigger },
      {
        name: 'Resultado',
        sort: b => (b.status === 'ok' ? b.size : -1),
        cell: b =>
          b.status !== 'ok'
            ? [badge('failed', 'falhou'), b.note && h('div', { class: 'hint wrap' }, b.note)]
            : [
                bytes(b.size),
                b.trigger === 'pitr' && h('div', { class: 'hint wrap' }, b.note),
                !b.exists && h('div', { class: 'hint' }, 'arquivo não está mais no disco'),
                b.offsite_at && h('div', { class: 'hint' }, 'também fora do servidor'),
              ],
      },
      { name: '', cls: 'act', cell: b => historyMenu(b, dbs) },
    ],
    none: empty('Nenhum backup ainda', 'Os backups feitos aparecem aqui, com o tamanho e o motivo de cada um.'),
  });

/** Copia o que nunca foi copiado, um item de cada vez. O que falhar não impede os outros. */
async function copyMissing(missing) {
  const stops = missing.filter(s => s.kind === 'volume' || s.kind === 'service').map(s => s.name);
  if (
    stops.length &&
    !(await ask(`Enquanto são copiados, estes param por alguns instantes: ${stops.join(', ')}. Copiar agora?`, { ok: 'Copiar' }))
  )
    return;
  for (const [i, s] of missing.entries()) {
    toast(`Copiando ${s.name} (${i + 1} de ${missing.length})`);
    await act(s.call);
  }
  render();
}

const TABS = [
  ['copias', 'Cópias'],
  ['historico', 'Histórico'],
  ['ajustes', 'Ajustes'],
];
const address = tab => '#/backups' + (tab === 'copias' ? '' : '/' + tab);

/** O que é copiado, com o que falta à vista */
function copies(o, items) {
  const list = sources(o),
    never = list.filter(s => !s.last),
    off = list.filter(s => !s.on).length,
    last = items.find(b => b.status === 'ok');
  return h(
    'div',
    {},
    kpis('Resumo dos backups', [
      [
        'Último backup',
        last ? ago(last.created_at) : 'nunca',
        last ? (last.kind === 'panel' ? 'do próprio painel' : 'de ' + last.ref_name) : null,
      ],
      ['Sem nenhuma cópia', never.length, never.length ? 'use “Copiar o que falta”' : 'tudo tem cópia', never.length ? 'warn' : ''],
      ['Sem agenda', off, off ? 'só são copiados à mão' : 'tudo é copiado sozinho', off ? 'warn' : ''],
      ['Em disco', bytes(o.total_bytes)],
    ]),
    sourcesTable(list),
    h('p', { class: 'hint mt3' }, 'Enquanto um volume ou um serviço é copiado, quem usa ele para por alguns instantes.'),
  );
}

async function viewBackups(parts) {
  const tabs = TABS.filter(([k]) => k !== 'ajustes' || can('admin')),
    tab = tabs.some(([k]) => k === parts[1]) ? parts[1] : 'copias';
  const [r, outside, rb] = await Promise.all([
    api('GET', '/api/backups'),
    can('admin') && tab === 'ajustes' ? api('GET', '/api/offsite') : null,
    can('admin') ? api('GET', '/api/rebuild').catch(e => ({ running: false, missing: [], steps: [], error: e.message })) : null,
  ]);
  const o = r.overview,
    failed = r.items.filter(b => b.status !== 'ok').length,
    missing = sources(o).filter(s => !s.last && s.backup);
  const body = {
    copias: () => copies(o, r.items),
    historico: () => historyTable(r.items, o.databases),
    ajustes: () => h('div', { class: 'sections' }, offsiteSection(outside), restoreTestSection(o.restore)),
  }[tab];
  const node = h(
    'div',
    {},
    head(
      'Backups',
      'Cópias dos bancos, dos volumes das aplicações, dos serviços do catálogo e do próprio painel',
      tab === 'copias' &&
        missing.length > 0 &&
        btn('Copiar o que falta', () => copyMissing(missing), rb && !rb.running && rb.missing.length ? '' : 'pri'),
    ),
    tabsNav(
      'Seções dos backups',
      tabs.map(([k, name]) => [address(k), name, k === 'historico' && failed ? count(failed, 'falha', 'falhas') : null]),
      address(tab),
    ),
    tab === 'copias' && rebuildSection(rb),
    body(),
  );
  return (rb && rb.running) || (outside && outside.running) || o.restore.running ? { node, poll: true, every: 3000 } : { node };
}

export { viewBackups };
