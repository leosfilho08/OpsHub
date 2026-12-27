/* Servidores Docker por SSH e clusters Kubernetes. */
import { api } from '../core/api';
import { h } from '../core/dom';
import { ago } from '../core/format';
import { can } from '../core/state';
import { dataTable } from '../core/table';
import { badge, btn, empty, head, menu } from '../core/ui';
import { address, clusterForm, isCluster, serverForm, serverItems } from './servers/actions';
import { viewServer } from './servers/page';

async function viewServers(parts) {
  if (parts[1] && can('dev')) return viewServer(parts[1]);
  const list = await api('GET', '/api/servers');
  const admin = can('admin');
  const table = dataTable({
    key: 'servers',
    rows: list,
    search: sv => [sv.name, address(sv), sv.apps.join(' ')].join(' '),
    placeholder: 'Buscar servidor',
    order: [0, 'asc'],
    none: empty(
      'Nenhum servidor extra',
      'As aplicações rodam neste computador. Adicione outra máquina para dividir a carga ou ter réplicas.',
      admin && btn('Adicionar servidor', () => serverForm(), 'pri', { icon: 'plus' }),
    ),
    columns: [
      { name: 'Nome', sort: sv => sv.name, cell: sv => h('b', {}, can('dev') ? h('a', { href: '#/servers/' + sv.id }, sv.name) : sv.name) },
      { name: 'Tipo', sort: sv => sv.kind, cell: sv => (isCluster(sv) ? 'Kubernetes' : 'Docker por SSH') },
      { name: 'Endereço', cell: sv => h('span', { class: 'mono wrap' }, address(sv)) },
      {
        name: 'Estado',
        sort: sv => sv.status,
        cell: sv => [
          badge(sv.status === 'online' ? 'success' : 'failed', sv.status),
          sv.status !== 'online' && sv.detail && h('div', { class: 'hint' }, sv.detail.slice(0, 160)),
        ],
      },
      { name: 'Aplicações', cell: sv => (sv.apps.length ? sv.apps.join(', ') : h('span', { class: 'muted' }, 'nenhuma')) },
      { name: 'Verificado', sort: sv => sv.checked_at || 0, cell: sv => h('span', { class: 'muted' }, ago(sv.checked_at)) },
      {
        name: '',
        cls: 'act',
        cell: sv => menu('Ações de ' + sv.name, ...serverItems(sv)),
      },
    ],
  });
  return {
    node: h(
      'div',
      {},
      head(
        'Servidores',
        'Máquinas com Docker e clusters Kubernetes onde as aplicações podem rodar',
        admin && [
          btn('Cluster Kubernetes', () => clusterForm(), '', { icon: 'plus' }),
          list.length > 0 && btn('Adicionar servidor', () => serverForm(), 'pri', { icon: 'plus' }),
        ],
      ),
      table,
      can('dev') &&
        h(
          'p',
          { class: 'hint mt4' },
          'O painel e o que não tem servidor escolhido rodam ',
          h('a', { href: '#/servers/0' }, 'neste computador'),
          '.',
        ),
    ),
  };
}

const addServer = () => serverForm();

export { addServer, viewServers };
