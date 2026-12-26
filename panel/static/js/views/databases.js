/* Bancos de dados gerenciados. */
import { act, api } from '../core/api.js';
import { h } from '../core/dom.js';
import { named } from '../core/form.js';
import { bytes, count, ENGINES } from '../core/format.js';
import { render } from '../core/router.js';
import { can } from '../core/state.js';
import { dataTable } from '../core/table.js';
import { ask, badge, btn, copy, divider, drawer, empty, field, head, iconBtn, item, menu, modal, sel } from '../core/ui.js';
import { editLimits } from './container-limits.js';
import { goBackInTime } from './databases-minute.js';

const STATE = { running: 'rodando', exited: 'parado', absent: 'sem container', error: 'sem container' };
const path = (d, more = '') => `/api/databases/${d.id}${more}`;

const then = async (call, msg) => {
  if (await act(call, msg)) render();
};
const power = (d, action, msg) => then(() => api('POST', path(d, '/action'), { action }), msg);

async function createDb() {
  const places = can('admin') ? (await act(() => api('GET', '/api/storage'))) || [] : [];
  const name = h('input', { placeholder: 'loja-db', autocomplete: 'off' }),
    engine = sel(Object.entries(ENGINES), 'postgres'),
    place = h(
      'select',
      {},
      h('option', { value: '' }, 'Volume do Docker (disco do sistema)'),
      places.map(l =>
        h('option', { value: l.id, disabled: !l.ok }, `${l.name}, ${l.path} (${l.ok ? bytes(l.free) + ' livres' : 'indisponível'})`),
      ),
    );
  named({ name });
  drawer(
    'Novo banco de dados',
    'Roda em um container com senha gerada, na rede interna do painel e em 127.0.0.1.',
    h(
      'div',
      {},
      field('Nome', name),
      field('Motor', engine),
      can('admin') && field('Onde guardar os dados', place),
      can('admin') &&
        !places.length &&
        h(
          'p',
          { class: 'hint mt2' },
          'Para usar outro disco, cadastre antes um local em ',
          h('a', { href: '#/storage' }, 'Armazenamento'),
          '.',
        ),
      h('p', { class: 'hint mt4' }, 'Precisa de outro motor? Procure no ', h('a', { href: '#/catalog' }, 'Catálogo'), '.'),
    ),
    {
      okLabel: 'Criar banco',
      onOk: async () => {
        const body = { name: name.value, engine: engine.value, storage_id: place.value ? +place.value : null };
        if (!(await act(() => api('POST', '/api/databases', body), 'Banco criado'))) return false;
        render();
      },
    },
  );
}

function removeDb(d) {
  const wipe = h('input', { type: 'checkbox' });
  modal(
    `Remover ${d.name}?`,
    h(
      'div',
      {},
      h('p', {}, 'O container é removido. Por padrão, os dados continuam guardados.'),
      d.links.length > 0 && h('p', {}, 'Param de funcionar: ', h('b', {}, d.links.map(l => l.name).join(', ')), '.'),
      d.data_path && h('label', { class: 'opt' }, wipe, h('span', {}, `Apagar também os dados em ${d.data_path} (não tem volta)`)),
    ),
    async () => {
      if (!(await act(() => api('DELETE', path(d, wipe.checked ? '?delete_data=1' : '')), 'Banco removido'))) return false;
      render();
    },
    'Remover',
  );
}

async function showLogs(d) {
  const r = await act(() => api('GET', path(d, '/logs')));
  if (r) modal('Logs de ' + d.name, h('pre', { class: 'log' }, r.logs || '(vazio)'), null, null, 'wide');
}

async function reveal(d) {
  if (!(await ask('Mostrar a senha? Fica registrado na auditoria.'))) return;
  const r = await act(() => api('POST', path(d, '/reveal')));
  if (!r) return;
  const line = (label, value) => [
    h('div', {}, label),
    h(
      'div',
      { class: 'row nw' },
      h('span', { class: 'mono grow wrap' }, value),
      iconBtn('copy', 'Copiar ' + label.toLowerCase(), () => copy(value)),
    ),
  ];
  drawer(
    'Conexão de ' + d.name,
    'A senha aparece só agora. Não envie por mensagem.',
    h(
      'div',
      { class: 'kv' },
      line('Usuário', r.user),
      line('Senha', r.password),
      line('Banco', r.database),
      line('Das aplicações', r.url_internal),
      line('Da sua máquina', r.url_local),
    ),
  );
}

async function limits(d) {
  const x = await act(() => api('GET', path(d)));
  if (x) editLimits({ name: d.name, note: 'Ajusta o container sem tocar nos dados.', limits: x.limits, url: path(d), onDone: render });
}

function linkTo(d, apps) {
  const app = sel(
      apps.filter(a => !d.links.some(l => l.id === a.id)).map(a => [a.id, a.name]),
      '',
    ),
    env = h('input', { value: d.env_name, class: 'mono' });
  named({ env_name: env });
  drawer(
    `Vincular ${d.name} a uma aplicação`,
    'A aplicação recebe o endereço de conexão em uma variável. A senha não aparece na tela.',
    h(
      'div',
      {},
      field('Aplicação', app),
      field('Nome da variável', env),
      h('p', { class: 'hint mt3' }, 'Reinicie a aplicação depois para ela enxergar a variável.'),
    ),
    {
      okLabel: 'Vincular',
      onOk: async () => {
        const body = { database_id: d.id, env_name: env.value };
        if (!(await act(() => api('POST', `/api/apps/${app.value}/databases`, body), 'Vinculado. Reinicie a aplicação'))) return false;
        render();
      },
    },
  );
}

async function unlink(d, l) {
  if (await ask(`Desvincular ${d.name} de ${l.name}? A aplicação perde a variável de conexão no próximo deploy.`, { ok: 'Desvincular' }))
    then(() => api('DELETE', `/api/apps/${l.id}/databases/${d.id}`), 'Desvinculado');
}

function dbMenu(d, apps) {
  const up = d.status === 'running',
    dev = can('dev'),
    admin = can('admin');
  return menu(
    'Ações de ' + d.name,
    admin && item('key', 'Ver conexão e senha', () => reveal(d)),
    dev && apps.some(a => !d.links.some(l => l.id === a.id)) && item('link', 'Vincular a uma aplicação', () => linkTo(d, apps)),
    dev && item('logs', 'Ver logs', () => showLogs(d)),
    admin && item('settings', 'Limites', () => limits(d)),
    divider(),
    dev && item('download', 'Fazer backup agora', () => act(() => api('POST', path(d, '/backup')), 'Backup criado. Está em Backups')),
    item('history', 'Ver backups', null, { href: '#/backups' }),
    dev && d.pitr && item('undo', 'Voltar no tempo', () => goBackInTime(d)),
    dev && divider(),
    dev && !up && item('play', 'Iniciar', () => power(d, 'start', 'Banco iniciado')),
    dev && up && item('refresh', 'Reiniciar', () => power(d, 'restart', 'Reiniciado')),
    dev &&
      up &&
      item(
        'stop',
        'Parar',
        async () => (await ask(`Parar ${d.name}? As aplicações vinculadas ficam sem o banco.`)) && power(d, 'stop', 'Banco parado'),
        { danger: true },
      ),
    dev && d.links.length > 0 && d.links.map(l => item('unlink', 'Desvincular de ' + l.name, () => unlink(d, l), { danger: true })),
    admin && item('trash', 'Remover banco', () => removeDb(d), { danger: true }),
  );
}

async function viewDatabases() {
  const [dbs, apps] = await Promise.all([api('GET', '/api/databases'), api('GET', '/api/apps')]);
  const create = cls => can('dev') && btn('Novo banco', createDb, cls);
  const node = h(
    'div',
    {},
    head('Bancos de dados', 'Bancos que o painel cria, vincula às aplicações e copia', dbs.length > 0 && create('pri')),
    dataTable({
      key: 'databases',
      rows: dbs,
      order: [0, 'asc'],
      search: d => [d.name, ENGINES[d.engine], ...d.links.map(l => l.name)].join(' '),
      placeholder: 'Buscar banco ou aplicação',
      filters:
        new Set(dbs.map(d => d.engine)).size > 1
          ? [
              {
                id: 'engine',
                label: 'Todos os motores',
                options: Object.entries(ENGINES).filter(([k]) => dbs.some(d => d.engine === k)),
                test: (d, v) => d.engine === v,
              },
            ]
          : [],
      columns: [
        {
          name: 'Banco',
          sort: d => d.name,
          cell: d => [h('b', {}, d.name), h('div', { class: 'hint' }, ENGINES[d.engine] || d.engine)],
        },
        {
          name: 'Situação',
          sort: d => STATE[d.status] || d.status,
          cell: d => badge(d.status === 'running' ? 'success' : 'failed', STATE[d.status] || d.status),
        },
        {
          name: 'Aplicações',
          sort: d => d.links.length,
          cell: d =>
            d.links.length
              ? d.links.map((l, i) => [i > 0 && ', ', h('a', { href: '#/apps/' + l.id }, l.name)])
              : h('span', { class: 'muted' }, 'nenhuma'),
        },
        {
          name: 'Endereço',
          cell: d => [
            h('div', { class: 'mono' }, `${d.host}:${d.inner_port}`),
            d.port &&
              h('div', { class: 'hint mono' }, `${d.exposed ? '0.0.0.0' : '127.0.0.1'}:${d.port}`, d.exposed && ' (aberta para a rede)'),
          ],
        },
        {
          name: 'Dados',
          cell: d => [
            d.storage
              ? [d.storage.name, h('div', { class: 'hint mono wrap' }, d.data_path)]
              : h('span', { class: 'muted' }, 'volume do Docker'),
            d.pitr_days > 0 && h('div', { class: 'hint' }, `volta a qualquer minuto, ${count(d.pitr_days, 'dia', 'dias')}`),
          ],
        },
        { name: '', cls: 'act', cell: d => dbMenu(d, apps) },
      ],
      none: empty(
        'Nenhum banco ainda',
        'Crie um banco e vincule a uma aplicação: ela recebe o endereço de conexão sozinha.',
        create('pri'),
      ),
    }),
  );
  return { node, poll: true, every: 15000 };
}

export { createDb, showLogs, viewDatabases };
