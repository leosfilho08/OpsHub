/* DevSecOps: aba Perfis seccomp. */
import { act, api } from '../../core/api.js';
import { h } from '../../core/dom.js';
import { codeField } from '../../core/editor.js';
import { render } from '../../core/router.js';
import { can } from '../../core/state.js';
import { dataTable } from '../../core/table.js';
import { ask, btn, drawer, empty, field, item, menu } from '../../core/ui.js';

const SAMPLE = '{"defaultAction":"SCMP_ACT_ERRNO","syscalls":[{"names":["read","write","exit"],"action":"SCMP_ACT_ALLOW"}]}';

function add() {
  const name = h('input', { placeholder: 'web-estrito' }),
    content = codeField({ label: 'Conteúdo do perfil', lang: 'json', hint: SAMPLE, height: 320 });
  drawer(
    'Novo perfil seccomp',
    'JSON no formato do Docker. Vale só para containers no servidor local.',
    h(
      'div',
      {},
      field('Nome', name),
      field('Conteúdo', content.node, '', 'Perfis que liberam tudo (equivalentes a unconfined) são recusados.'),
    ),
    {
      onOk: async () => {
        const path = '/api/secops/seccomp/' + encodeURIComponent(name.value);
        if (!(await act(() => api('PUT', path, { content: content.read() }), 'Perfil salvo'))) return false;
        render();
      },
    },
  );
}

async function remove(p) {
  if (!(await ask(`Remover o perfil ${p.name}?`))) return;
  if (await act(() => api('DELETE', '/api/secops/seccomp/' + p.name), 'Removido')) render();
}

export async function tabSeccomp() {
  const list = await api('GET', '/api/secops/seccomp');
  const admin = can('admin');
  return dataTable({
    key: 'seccomp',
    title: 'Perfis seccomp',
    rows: list,
    search: p => p.name,
    placeholder: 'Buscar perfil',
    actions: admin && btn('Novo perfil', add, 'pri', { icon: 'plus' }),
    none: empty(
      'Nenhum perfil próprio',
      'Sem um perfil, vale o padrão do Docker, que já é restritivo.',
      admin && btn('Novo perfil', add, 'pri', { icon: 'plus' }),
    ),
    columns: [
      { name: 'Perfil', sort: p => p.name, cell: p => h('span', { class: 'mono' }, p.name) },
      { name: 'Identificação (sha256)', cell: p => h('span', { class: 'mono muted' }, (p.sha256 || '').slice(0, 12)) },
      { name: 'Criado por', sort: p => p.created_by, cell: p => p.created_by },
      {
        name: '',
        cls: 'act',
        cell: p =>
          admin &&
          menu(
            'Ações de ' + p.name,
            item('trash', 'Remover', () => remove(p), { danger: true }),
          ),
      },
    ],
  });
}
