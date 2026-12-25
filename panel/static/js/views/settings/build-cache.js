/* Cache de build guardado em um registry. */
import { act, api } from '../../core/api.js';
import { h } from '../../core/dom.js';
import { EXTRA, can } from '../../core/state.js';
import { btn, field, section } from '../../core/ui.js';

EXTRA.buildCacheCard = async () => {
  const c = await api('GET', '/api/build-cache').catch(() => null);
  if (!c) return null;
  const ref = h('input', { value: c.ref || '', placeholder: '127.0.0.1:5000/cache', disabled: !can('admin') });
  const save = async () => {
    const r = await act(() => api('POST', '/api/build-cache', { ref: ref.value }), 'Salvo');
    if (r) ref.value = r.ref;
  };
  return section(
    'Cache de build',
    'Reaproveita as camadas do build anterior. Builds repetidos ficam bem mais rápidos.',
    field(
      'Endereço base',
      ref,
      '',
      'O registry precisa estar cadastrado na lista acima. Vazio desliga. Para ter um próprio, ligue “Registry de imagens” no Ansible.',
    ),
    can('admin') && h('div', { class: 'mt4' }, btn('Salvar', save, 'pri')),
  );
};
