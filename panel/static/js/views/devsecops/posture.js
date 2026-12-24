/* DevSecOps: aba Postura e runtime. */
import { api } from '../../core/api.js';
import { h } from '../../core/dom.js';
import { badge } from '../../core/ui.js';
import { sevBadge } from './common.js';

export async function tabPosture() {
  const [host, rt] = await Promise.all([api('GET', '/api/secops/host'), api('GET', '/api/secops/runtime')]);
  return h(
    'div',
    {},
    h(
      'div',
      { class: 'card' },
      h('h3', {}, 'Postura do host (CIS-lite)'),
      h(
        'p',
        { class: 'muted' },
        'Conferências simples de leitura; nada é alterado. Resultados críticos/altos viram alertas em Verificações.',
      ),
      h(
        'table',
        {},
        h(
          'tbody',
          {},
          host.map(x =>
            h(
              'tr',
              {},
              h('td', {}, x.ok === null ? badge('skipped', '?') : x.ok ? badge('success', 'ok') : sevBadge(x.severity)),
              h(
                'td',
                {},
                h('b', {}, x.title),
                x.detail && h('div', { class: 'muted', style: 'font-size:12px' }, x.detail),
                !x.ok && x.hint && h('div', { class: 'hint' }, '→ ' + x.hint),
              ),
            ),
          ),
        ),
      ),
    ),
    h(
      'div',
      { class: 'card', style: 'margin-top:12px' },
      h('h3', {}, 'Auditoria de runtime'),
      h(
        'p',
        { class: 'muted' },
        'Compara o container que está rodando com o que o painel implantou (privilégios, capacidades, docker.sock, rede do host, imagem trocada).',
      ),
      rt.length
        ? h(
            'table',
            {},
            h(
              'tbody',
              {},
              rt.map(x =>
                h(
                  'tr',
                  {},
                  h('td', {}, sevBadge(x.severity)),
                  h(
                    'td',
                    {},
                    h('b', {}, x.title),
                    h('div', { class: 'muted', style: 'font-size:12px' }, x.detail),
                    h('div', { class: 'hint' }, '→ ' + x.hint),
                  ),
                ),
              ),
            ),
          )
        : h('div', { class: 'muted' }, '✔ nenhum desvio encontrado nos containers das aplicações.'),
    ),
  );
}
