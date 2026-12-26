/* Rede, Domínios: o endereço público do painel, usado em links de e-mail, avisos, webhooks e login com o Google. */
import { act, api } from '../../core/api';
import { h } from '../../core/dom';
import { render } from '../../core/router';
import { can } from '../../core/state';
import { alertBox, btn, field, section } from '../../core/ui';

export function addressSection({ url, local }) {
  const input = h('input', {
    value: url,
    placeholder: 'https://painel.empresa.com.br',
    inputmode: 'url',
    autocomplete: 'off',
    disabled: !can('admin'),
  });
  const save = async () => {
    if (await act(() => api('PUT', '/api/notifications', { public_url: input.value }), 'Endereço salvo')) render();
  };
  return section(
    'Endereço do painel',
    'Aparece nos links de e-mails e avisos, recebe os webhooks do GitHub e do GitLab e serve para o login com o Google.',
    field('Endereço público', input),
    !url && h('div', { class: 'mt3' }, alertBox('warn', 'Sem endereço, os avisos chegam sem botões e os webhooks não funcionam')),
    local &&
      h(
        'div',
        { class: 'mt3' },
        alertBox(
          'warn',
          `${url} só abre no próprio computador do painel`,
          'No celular ou em outra máquina, os links não vão funcionar. Use o domínio ou o IP da rede.',
        ),
      ),
    can('admin') && h('div', { class: 'mt4' }, btn('Salvar endereço', save, 'pri')),
  );
}
