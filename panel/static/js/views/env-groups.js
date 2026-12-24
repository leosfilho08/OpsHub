/* Variáveis comuns a várias aplicações. */
import { act, api } from '../core/api.js';
import { h } from '../core/dom.js';
import { render } from '../core/router.js';
import { can } from '../core/state.js';
import { ask, empty, field, head, modal } from '../core/ui.js';

async function viewGroups() {
  const gs = await api('GET', '/api/env-groups');
  const edit = g => {
    const body = h('tbody'),
      dels = [];
    const add = (k, v, sec) => {
      const kk = h('input', { value: k || '', readOnly: !!k, placeholder: 'NOME', class: 'mono' }),
        vv = h('input', { value: v || '', placeholder: 'valor', class: 'mono' }),
        sc = h('input', { type: 'checkbox', checked: sec !== false, style: 'width:auto' });
      const tr = h(
        'tr',
        {},
        h('td', {}, kk),
        h('td', {}, vv),
        h('td', {}, sc),
        h(
          'td',
          {},
          h(
            'button',
            {
              class: 'btn sm dan',
              onclick: () => {
                if (k) dels.push(k);
                tr.remove();
              },
            },
            'x',
          ),
        ),
      );
      tr._g = () => ({ key: kk.value.trim(), value: vv.value, secret: sc.checked });
      body.append(tr);
    };
    g.vars.forEach(v => add(v.key, v.value, v.secret));
    modal(
      `Grupo ${g.name}`,
      h(
        'div',
        {},
        h(
          'table',
          {},
          h(
            'thead',
            {},
            h(
              'tr',
              {},
              ['Nome', 'Valor', 'Secreto', ''].map(x => h('th', {}, x)),
            ),
          ),
          body,
        ),
        h('button', { class: 'btn sm', style: 'margin-top:8px', onclick: () => add('', '', true) }, '+ Variável'),
      ),
      async () => {
        if (
          !(await act(
            () => api('PUT', `/api/env-groups/${g.id}`, { vars: [...body.children].map(t => t._g()).filter(x => x.key), delete: dels }),
            'Grupo salvo',
          ))
        )
          return false;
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
