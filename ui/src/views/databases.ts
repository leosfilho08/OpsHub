/* Bancos de dados gerenciados. */
import { api } from '../core/api';
import { h } from '../core/dom';
import { count, ENGINES } from '../core/format';
import { can } from '../core/state';
import { dataTable } from '../core/table';
import { tile } from '../core/tile';
import { badge, btn, empty, head } from '../core/ui';
import { createDb, dbMenu, showLogs } from './databases/actions';
import { STATE, viewDatabase } from './databases/page';

const situation = d => badge(d.status === 'running' ? 'success' : 'failed', STATE[d.status] || d.status);
const usedBy = d =>
  d.links.length
    ? d.links.map((l, i) => [i > 0 && ', ', h('a', { href: '#/apps/' + l.id }, l.name)])
    : h('span', { class: 'muted' }, 'nenhuma');

const dbTile = (d, apps) =>
  tile({
    name: d.name,
    href: '#/databases/' + d.id,
    logo: d.logo,
    kind: ENGINES[d.engine] || d.engine,
    badge: situation(d),
    facts: [
      ['Aplicações', usedBy(d)],
      ['Endereço', h('span', { class: 'mono clip', title: `${d.host}:${d.inner_port}` }, `${d.host}:${d.inner_port}`)],
      d.trouble
        ? ['Não inicia', h('a', { href: '#/databases/' + d.id }, d.trouble.title)]
        : ['Dados', d.storage ? h('span', { class: 'clip', title: d.data_path }, d.storage.name) : 'volume do Docker'],
    ],
    menu: dbMenu(d, apps),
  });

async function viewDatabases(parts) {
  if (parts[1]) return viewDatabase(parts[1], parts[2]);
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
      card: d => dbTile(d, apps),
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
          cell: d => [
            h('a', { href: '#/databases/' + d.id }, h('b', {}, d.name)),
            h('div', { class: 'hint' }, ENGINES[d.engine] || d.engine),
          ],
        },
        {
          name: 'Situação',
          sort: d => STATE[d.status] || d.status,
          cell: d => [situation(d), d.trouble && h('div', { class: 'hint' }, d.trouble.title)],
        },
        {
          name: 'Aplicações',
          sort: d => d.links.length,
          cell: usedBy,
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
