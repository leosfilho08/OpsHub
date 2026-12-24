/* Catálogo: locais de armazenamento. */
import { act, api } from '../../core/api.js';
import { h } from '../../core/dom.js';
import { bytes } from '../../core/format.js';
import { render } from '../../core/router.js';
import { can } from '../../core/state.js';
import { ask, badge, empty, field, modal } from '../../core/ui.js';
import { slug } from './install.js';

export async function tabStorage() {
  const locs = await api('GET', '/api/storage');
  const add = async () => {
    const found = can('admin') ? (await act(() => api('GET', '/api/storage/discover'))) || [] : [];
    const n = h('input', { placeholder: 'ssd1' }),
      p = h('input', { placeholder: '/mnt/ssd1' }),
      sys = h('input', { type: 'checkbox' });
    const pick = h(
      'select',
      {
        onchange: e => {
          if (e.target.value) {
            p.value = e.target.value;
            if (!n.value) n.value = slug(e.target.value.split('/').pop() || 'disco').padEnd(3, '0');
          }
        },
      },
      h('option', { value: '' }, 'Escolher entre os discos detectados…'),
      found
        .filter(f => !f.blocked)
        .map(f =>
          h(
            'option',
            { value: f.suggestion },
            `${f.mountpoint} — ${f.fstype}, ${bytes(f.free)} livres de ${bytes(f.total)}${f.system_disk ? ' (disco do sistema)' : ''}`,
          ),
        ),
    );
    modal(
      'Novo local de armazenamento',
      h(
        'div',
        {},
        h(
          'p',
          { class: 'muted' },
          'Uma pasta num disco montado neste computador. Os dados ficam em <pasta>/terabits/…. Discos NTFS/exFAT/FAT/CIFS são recusados (sem permissões Linux).',
        ),
        pick,
        field('Nome', n),
        field('Pasta (caminho absoluto)', p),
        h('label', { class: 'opt' }, sys, h('span', {}, 'Aceito usar o disco do sistema (se o caminho estiver nele)')),
      ),
      async () => {
        const r = await act(
          () => api('POST', '/api/storage', { name: n.value, path: p.value, allow_system_disk: sys.checked }),
          'Local cadastrado',
        );
        if (!r) return false;
        render();
      },
      'Cadastrar',
    );
  };
  return h(
    'div',
    {},
    h(
      'div',
      { class: 'row', style: 'margin-bottom:12px' },
      can('admin') && h('button', { class: 'btn pri', onclick: add }, '+ Novo local'),
    ),
    locs.length
      ? h(
          'div',
          { class: 'grid g3' },
          locs.map(l =>
            h(
              'div',
              { class: 'card' },
              h(
                'div',
                { class: 'row' },
                h('span', { class: 'dot ' + (l.ok ? 'ok' : 'bad') }),
                h('b', {}, l.name),
                l.system_disk && badge('warning', 'disco do sistema'),
              ),
              h(
                'div',
                { class: 'kv', style: 'margin:10px 0' },
                h('div', {}, 'Pasta'),
                h('div', { class: 'mono' }, l.path),
                h('div', {}, 'Disco'),
                h('div', { class: 'mono' }, `${l.device || '?'} · ${l.fstype}`),
                h('div', {}, 'Espaço'),
                h('div', {}, `${bytes(l.free)} livres de ${bytes(l.total)}`),
                h('div', {}, 'Em uso por'),
                h('div', {}, l.in_use + ' banco(s)/serviço(s)'),
              ),
              !l.ok && h('div', { class: 'hint', style: 'color:var(--red)' }, '⛔ ' + l.problem),
              l.warning && h('div', { class: 'hint' }, '⚠ ' + l.warning),
              can('admin') &&
                h(
                  'div',
                  { class: 'row', style: 'margin-top:8px' },
                  h(
                    'button',
                    {
                      class: 'btn sm dan',
                      disabled: l.in_use > 0,
                      title: l.in_use ? 'há dados nele' : '',
                      onclick: async () => {
                        if (
                          (await ask('Remover o cadastro? Os arquivos no disco não são apagados.')) &&
                          (await act(() => api('DELETE', '/api/storage/' + l.id), 'Removido'))
                        )
                          render();
                      },
                    },
                    'Remover cadastro',
                  ),
                ),
            ),
          ),
        )
      : empty('Nenhum local cadastrado. Cadastre o disco onde os bancos e serviços devem guardar dados.'),
  );
}
