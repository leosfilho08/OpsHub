/* Como abrir a página de um serviço instalado: o botão "Abrir" e a explicação quando só o servidor tem acesso. */
import { act, api } from '../../core/api.js';
import { h } from '../../core/dom.js';
import { icon } from '../../core/icons.js';
import { render } from '../../core/router.js';
import { btn, copy, modal } from '../../core/ui.js';

const HERE = /^(localhost|127\.0\.0\.1|\[::1\])$/;
const atServer = () => HERE.test(location.hostname);

// Endereço que funciona no navegador de quem está olhando, ou '' se este computador não alcança o serviço.
export function address(s) {
  if (s.domain) return 'https://' + s.domain;
  if (!s.web || !(s.expose || atServer())) return '';
  return `${s.web.scheme}://${atServer() ? '127.0.0.1' : location.hostname}:${s.web.port}`;
}

export const setExpose = (s, on) =>
  act(() => api('POST', `/api/services/${s.id}/expose`, { on }), on ? 'Liberado para a rede' : 'Agora só o servidor acessa');

function explain(s) {
  const port = s.web.port;
  const cmd = `ssh -L ${port}:127.0.0.1:${port} usuario@${location.hostname}`;
  modal(
    'Como abrir ' + (s.title || s.name),
    h(
      'div',
      {},
      h('p', {}, 'Por segurança, este serviço só abre no próprio servidor, e você está em outro computador. Há dois caminhos:'),
      h(
        'p',
        {},
        h('b', {}, '1. Liberar para a rede. '),
        'Qualquer aparelho que alcance este servidor poderá abrir a página. Antes, veja se o serviço pede senha.',
      ),
      h(
        'p',
        {},
        h('b', {}, '2. Abrir só para você, por um túnel. '),
        'Rode o comando abaixo no seu computador e abra ',
        h('code', {}, `http://127.0.0.1:${port}`),
        '.',
      ),
      h(
        'div',
        { class: 'pw' },
        h('code', {}, cmd),
        btn('Copiar', () => copy(cmd), 'sm'),
      ),
    ),
    async () => {
      if (!(await setExpose(s, true))) return false;
      render();
    },
    'Liberar para a rede',
  );
}

export function openLink(s, cls = '') {
  if (!s.web && !s.domain) return null;
  const url = address(s);
  return url
    ? h(
        'a',
        {
          class: 'btn ' + cls,
          href: url,
          target: '_blank',
          rel: 'noopener noreferrer',
          'aria-label': `Abrir ${s.title || s.name} em outra aba`,
        },
        icon('external'),
        'Abrir',
      )
    : h('button', { class: 'btn ' + cls, onclick: () => explain(s) }, 'Como abrir');
}
