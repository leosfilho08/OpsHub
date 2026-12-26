/* Variáveis comuns a várias aplicações. */
import { act, api } from '../core/api.js';
import { h } from '../core/dom.js';
import { named } from '../core/form.js';
import { render } from '../core/router.js';
import { can } from '../core/state.js';
import { dataTable } from '../core/table.js';
import { ask, btn, drawer, empty, field, head, item, menu, modal } from '../core/ui.js';
import { usableVaults, varsTable } from './vault-picker.js';

const appLinks = g =>
  g.apps.length
    ? h(
        'div',
        { class: 'row' },
        g.apps.map(a => h('a', { href: '#/apps/' + a.id + '/config' }, a.name)),
      )
    : h('span', { class: 'muted' }, 'nenhuma');

async function edit(g) {
  const table = varsTable(g.vars, { vaults: await usableVaults() });
  modal(
    'Variáveis de ' + g.name,
    h(
      'div',
      {},
      h('p', { class: 'muted mb4' }, 'As aplicações que usam este grupo recebem a mudança no próximo deploy ou reinício.'),
      table.node,
      btn('Variável', table.add, 'sm mt3', { icon: 'plus' }),
    ),
    async () => {
      const c = table.changes();
      if (!(await act(() => api('PUT', `/api/env-groups/${g.id}`, { vars: c.set, delete: c.delete }), 'Grupo salvo'))) return false;
      render();
    },
    'Salvar',
    'wide',
  );
}

function create() {
  const name = h('input', { placeholder: 'smtp-e-observabilidade' }),
    description = h('input', { placeholder: 'para que serve (opcional)' });
  named({ name });
  drawer(
    'Novo grupo de variáveis',
    'Depois de criar, preencha as variáveis.',
    h('div', {}, field('Nome', name), field('Descrição', description)),
    {
      okLabel: 'Criar grupo',
      onOk: async () => {
        if (!(await act(() => api('POST', '/api/env-groups', { name: name.value, description: description.value }), 'Grupo criado')))
          return false;
        render();
      },
    },
  );
}

async function remove(g) {
  if (!(await ask(`Remover o grupo ${g.name}?`))) return;
  await act(() => api('DELETE', '/api/env-groups/' + g.id), 'Removido');
  render();
}

async function viewGroups() {
  const groups = await api('GET', '/api/env-groups');
  const dev = can('dev');
  const table = dataTable({
    key: 'env-groups',
    rows: groups,
    search: g => [g.name, g.description, ...g.vars.map(v => v.key), ...g.apps.map(a => a.name)].join(' '),
    placeholder: 'Buscar por grupo, variável ou aplicação',
    order: [0, 'asc'],
    none: empty(
      'Nenhum grupo ainda',
      'Crie um grupo para não repetir a mesma variável em cada aplicação, como os dados de SMTP.',
      dev && btn('Novo grupo', create, 'pri', { icon: 'plus' }),
    ),
    columns: [
      {
        name: 'Grupo',
        sort: g => g.name,
        cell: g => [h('b', { class: 'block' }, g.name), g.description && h('span', { class: 'hint' }, g.description)],
      },
      {
        name: 'Variáveis',
        sort: g => g.vars.length,
        cell: g =>
          g.vars.length
            ? h(
                'div',
                { class: 'kv' },
                g.vars.flatMap(v => [h('div', { class: 'mono' }, v.key), h('div', { class: 'mono wrap' }, v.value)]),
              )
            : h('span', { class: 'muted' }, 'nenhuma'),
      },
      { name: 'Usado por', sort: g => g.apps.length, cell: appLinks },
      {
        name: '',
        cls: 'act',
        cell: g =>
          dev && [
            btn('Editar', () => edit(g), 'sm'),
            can('admin') &&
              menu(
                'Mais ações de ' + g.name,
                item('trash', 'Remover grupo', () => remove(g), {
                  danger: true,
                  disabled: g.apps.length > 0,
                  title: g.apps.length ? 'Tire o grupo das aplicações antes de remover' : null,
                }),
              ),
          ],
      },
    ],
  });
  return {
    node: h(
      'div',
      {},
      head(
        'Variáveis comuns',
        'Defina uma vez e use em várias aplicações. Em caso de repetição, vale a variável da própria aplicação',
        groups.length > 0 && dev && btn('Novo grupo', create, 'pri', { icon: 'plus' }),
      ),
      table,
    ),
  };
}

export { create, viewGroups };
