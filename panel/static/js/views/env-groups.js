/* Variáveis comuns a várias aplicações. */
import { act, api } from '../core/api.js';
import { h } from '../core/dom.js';
import { render } from '../core/router.js';
import { can } from '../core/state.js';
import { ask, empty, field, head, modal } from '../core/ui.js';
import { usableVaults, varsTable } from './vault-picker.js';

async function viewGroups() {
  const gs = await api('GET', '/api/env-groups');
  const edit = async g => {
    const table = varsTable(g.vars, { vaults: await usableVaults() });
    modal(
      `Grupo ${g.name}`,
      h('div', {}, table.node, h('button', { class: 'btn sm', style: 'margin-top:8px', onclick: table.add }, '+ Variável')),
      async () => {
        const c = table.changes();
        if (!(await act(() => api('PUT', `/api/env-groups/${g.id}`, { vars: c.set, delete: c.delete }), 'Grupo salvo'))) return false;
        render();
      },
      'Salvar',
    );
  };
  const create = () => {
    const n = h('input', { placeholder: 'smtp-e-observabilidade' }),
      d = h('input', { placeholder: 'para que serve (opcional)' });
    modal(
      'Novo grupo de variáveis',
      h('div', {}, field('Nome', n), field('Descrição', d)),
      async () => {
        if (!(await act(() => api('POST', '/api/env-groups', { name: n.value, description: d.value }), 'Grupo criado'))) return false;
        render();
      },
      'Criar',
    );
  };
  const node = h(
    'div',
    {},
    head(
      'Variáveis comuns',
      'Defina uma vez e use em várias aplicações. Prioridade: grupos, terabits.toml, variáveis da aplicação, URLs dos bancos',
      can('dev') && h('button', { class: 'btn pri', onclick: create }, '+ Novo grupo'),
    ),
    gs.length
      ? h(
          'div',
          { class: 'grid g3' },
          gs.map(g =>
            h(
              'div',
              { class: 'card' },
              h(
                'div',
                { class: 'row' },
                h('b', {}, g.name),
                can('admin') &&
                  !g.apps.length &&
                  h(
                    'button',
                    {
                      class: 'btn sm dan right',
                      onclick: async () =>
                        (await ask('Remover o grupo?')) && act(() => api('DELETE', '/api/env-groups/' + g.id), 'Removido').then(render),
                    },
                    'remover',
                  ),
              ),
              g.description && h('div', { class: 'muted' }, g.description),
              h(
                'div',
                { class: 'kv', style: 'margin:10px 0' },
                ...g.vars.flatMap(v => [h('div', { class: 'mono' }, v.key), h('div', { class: 'mono' }, v.value)]),
              ),
              h(
                'div',
                { class: 'muted' },
                'Usado por: ',
                g.apps.length
                  ? g.apps.map(a => h('a', { href: '#/apps/' + a.id + '/config', style: 'margin-right:6px' }, a.name))
                  : 'ninguma aplicação ainda',
              ),
              can('dev') && h('button', { class: 'btn sm', style: 'margin-top:10px', onclick: () => edit(g) }, 'Editar variáveis'),
            ),
          ),
        )
      : h('div', { class: 'card' }, empty('Nenhum grupo ainda.')),
  );
  return { node };
}

export { viewGroups };
