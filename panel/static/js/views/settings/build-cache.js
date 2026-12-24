/* Cartão Cache de build. */
import { act, api } from '../../core/api.js';
import { h } from '../../core/dom.js';
import { EXTRA, can } from '../../core/state.js';
import { btn } from '../../core/ui.js';

EXTRA.buildCacheCard = async () => {
  let c;
  try {
    c = await api('GET', '/api/build-cache');
  } catch {
    return null;
  }
  const ref = h('input', { value: c.ref || '', placeholder: '127.0.0.1:5000/cache', disabled: !can('admin') });
  return h(
    'div',
    { class: 'card', style: 'margin-bottom:14px' },
    h('h2', {}, 'Cache de build em registry'),
    h(
      'p',
      { class: 'hint', style: 'margin:0 0 8px' },
      'Reaproveita as camadas do build anterior (npm install, pip install…) guardadas num registry, e builds repetidos ficam bem mais rápidos. Cadastre o registry abaixo (com usuário e senha) e informe aqui o endereço base; deixe vazio para desligar. Para ter um registry próprio, ligue o papel "Registry de imagens" na tela do Ansible.',
    ),
    h(
      'div',
      { class: 'row' },
      ref,
      can('admin') &&
        btn(
          'Salvar',
          async () => {
            const r = await act(() => api('POST', '/api/build-cache', { ref: ref.value }), 'Salvo');
            if (r) ref.value = r.ref;
          },
          'pri',
        ),
    ),
  );
};
