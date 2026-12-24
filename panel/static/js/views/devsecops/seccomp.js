/* DevSecOps: aba Perfis seccomp. */
import { act, api } from '../../core/api.js';
import { h } from '../../core/dom.js';
import { render } from '../../core/router.js';
import { can } from '../../core/state.js';
import { ask, empty, field, modal } from '../../core/ui.js';

export async function tabSeccomp() {
  const list = await api('GET', '/api/secops/seccomp');
  const add = () => {
    const n = h('input', { placeholder: 'web-estrito' }),
      c = h('textarea', {
        rows: 12,
        style: 'width:100%;font-family:monospace',
        placeholder: '{"defaultAction":"SCMP_ACT_ERRNO","syscalls":[{"names":["read","write","exit"],"action":"SCMP_ACT_ALLOW"}]}',
      });
    modal(
      'Novo perfil seccomp',
      h(
        'div',
        {},
        h(
          'p',
          { class: 'muted' },
          'JSON no formato do Docker. Perfis que liberam tudo (equivalentes a unconfined) são recusados. Vale só para containers no servidor local.',
        ),
        field('Nome', n),
        field('Conteúdo', c),
      ),
      async () => {
        const r = await act(() => api('PUT', '/api/secops/seccomp/' + encodeURIComponent(n.value), { content: c.value }), 'Perfil salvo');
        if (!r) return false;
        render();
      },
      'Salvar',
    );
  };
  return h(
    'div',
    {},
    can('admin') &&
      h('div', { class: 'row', style: 'margin-bottom:12px' }, h('button', { class: 'btn pri', onclick: add }, '+ Novo perfil')),
    list.length
      ? h(
          'div',
          { class: 'card' },
          h(
            'table',
            {},
            h(
              'thead',
              {},
              h(
                'tr',
                {},
                ['Perfil', 'sha256', 'Criado por', ''].map(x => h('th', {}, x)),
              ),
            ),
            h(
              'tbody',
              {},
              list.map(p =>
                h(
                  'tr',
                  {},
                  h('td', { class: 'mono' }, p.name),
                  h('td', { class: 'mono muted' }, (p.sha256 || '').slice(0, 12)),
                  h('td', {}, p.created_by),
                  h(
                    'td',
                    {},
                    h(
                      'button',
                      {
                        class: 'btn sm dan',
                        onclick: async () => {
                          if (
                            (await ask('Remover o perfil?')) &&
                            (await act(() => api('DELETE', '/api/secops/seccomp/' + p.name), 'Removido'))
                          )
                            render();
                        },
                      },
                      'Remover',
                    ),
                  ),
                ),
              ),
            ),
          ),
        )
      : empty('Sem perfis. Sem um perfil próprio, vale o padrão do Docker (já restritivo).'),
  );
}
