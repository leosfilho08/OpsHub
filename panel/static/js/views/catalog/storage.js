/* Catálogo: locais de armazenamento. */
import { act, api } from '../../core/api.js';
import { h } from '../../core/dom.js';
import { bytes, count } from '../../core/format.js';
import { render } from '../../core/router.js';
import { can } from '../../core/state.js';
import { dataTable } from '../../core/table.js';
import { ask, badge, btn, drawer, empty, field, item, mark, menu, meter } from '../../core/ui.js';
import { slug } from './install.js';

async function addPlace() {
  const found = ((await act(() => api('GET', '/api/storage/discover'))) || []).filter(f => !f.blocked);
  const name = h('input', { placeholder: 'ssd1' }),
    path = h('input', { placeholder: '/mnt/ssd1', class: 'mono' }),
    system = h('input', { type: 'checkbox' });
  const pick = h(
    'select',
    {
      onchange: () => {
        if (!pick.value) return;
        path.value = pick.value;
        if (!name.value) name.value = slug(pick.value.split('/').pop() || 'disco').padEnd(3, '0');
      },
    },
    h('option', { value: '' }, found.length ? 'Escolher um disco detectado' : 'Nenhum disco detectado'),
    found.map(f =>
      h(
        'option',
        { value: f.suggestion },
        `${f.mountpoint}, ${f.fstype}, ${bytes(f.free)} livres de ${bytes(f.total)}${f.system_disk ? ' (disco do sistema)' : ''}`,
      ),
    ),
  );
  drawer(
    'Novo local de armazenamento',
    'Uma pasta em um disco montado neste computador. Os dados ficam na subpasta terabits.',
    h(
      'div',
      {},
      field('Discos deste computador', pick),
      field('Nome', name),
      field('Pasta', path, '', 'Caminho completo. Discos NTFS, exFAT, FAT e de rede Windows não servem: não têm permissões do Linux.'),
      h('label', { class: 'opt mt4' }, system, h('span', {}, 'Aceito usar o disco do sistema, se a pasta estiver nele')),
    ),
    {
      okLabel: 'Cadastrar',
      onOk: async () => {
        const body = { name: name.value, path: path.value, allow_system_disk: system.checked };
        if (!(await act(() => api('POST', '/api/storage', body), 'Local cadastrado'))) return false;
        render();
      },
    },
  );
}

async function remove(l) {
  if (
    (await ask(`Remover o cadastro de ${l.name}? Os arquivos no disco não são apagados.`)) &&
    (await act(() => api('DELETE', '/api/storage/' + l.id), 'Cadastro removido'))
  )
    render();
}

const usage = l => (l.total ? (100 * (l.total - l.free)) / l.total : 0);

export async function tabStorage() {
  const places = await api('GET', '/api/storage');
  const add = cls => can('admin') && btn('Novo local', addPlace, cls);
  return dataTable({
    key: 'storage',
    title: 'Onde os dados ficam',
    rows: places,
    actions: add('sm pri'),
    columns: [
      {
        name: 'Local',
        sort: l => l.name,
        cell: l => [
          h('div', { class: 'row' }, h('b', {}, l.name), l.system_disk && badge('warning', 'disco do sistema')),
          h('div', { class: 'hint mono wrap' }, l.path),
          !l.ok && h('div', {}, mark('bad', l.problem)),
          l.warning && h('div', {}, mark('warn', l.warning)),
        ],
      },
      { name: 'Disco', cell: l => [l.device || '?', h('div', { class: 'hint' }, l.fstype)] },
      {
        name: 'Espaço',
        sort: usage,
        cell: l => [
          `${bytes(l.free)} livres de ${bytes(l.total)}`,
          h('div', { class: 'mt2' }, meter(usage(l), 'Uso do disco de ' + l.name, usage(l) > 90 ? 'bad' : usage(l) > 80 ? 'warn' : '')),
        ],
      },
      {
        name: 'Em uso por',
        sort: l => l.in_use,
        cell: l => (l.in_use ? count(l.in_use, 'banco ou serviço', 'bancos ou serviços') : h('span', { class: 'muted' }, 'nada')),
      },
      {
        name: '',
        cls: 'act',
        cell: l =>
          can('admin') &&
          menu(
            'Ações de ' + l.name,
            item('trash', 'Remover cadastro', () => remove(l), {
              danger: true,
              disabled: l.in_use > 0,
              title: l.in_use ? 'Há dados neste local' : null,
            }),
          ),
      },
    ],
    none: empty('Nenhum local cadastrado', 'Cadastre o disco onde os bancos e serviços devem guardar dados.', add('pri')),
  });
}
