/* Trilha de auditoria. */
import { api } from '../core/api.js';
import { h } from '../core/dom.js';
import { when } from '../core/format.js';
import { head } from '../core/ui.js';

async function viewAudit() {
  const rows = await api('GET', '/api/audit');
  return {
    node: h(
      'div',
      {},
      head('Auditoria', 'Últimos 200 eventos'),
      h(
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
              ['Quando', 'Usuário', 'Ação', 'Alvo', 'Detalhe', 'IP'].map(x => h('th', {}, x)),
            ),
          ),
          h(
            'tbody',
            {},
            rows.map(r =>
              h(
                'tr',
                {},
                h('td', { class: 'muted' }, when(r.ts)),
                h('td', {}, r.user),
                h('td', {}, h('span', { class: 'mono' }, r.action)),
                h('td', {}, r.target),
                h('td', { class: 'muted' }, r.detail),
                h('td', { class: 'muted' }, r.ip),
              ),
            ),
          ),
        ),
      ),
    ),
  };
}

export { viewAudit };
