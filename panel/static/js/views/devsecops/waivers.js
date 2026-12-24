/* DevSecOps: aba Exceções. */
import { act, api } from '../../core/api.js';
import { h } from '../../core/dom.js';
import { render } from '../../core/router.js';
import { can } from '../../core/state.js';
import { ask, badge, empty, field, modal } from '../../core/ui.js';
import { days } from './common.js';

export async function tabWaivers() {
  const list = await api('GET', '/api/secops/waivers?all=1'),
    apps = await api('GET', '/api/apps');
  const add = () => {
    const fp = h('input', { placeholder: 'sca:CVE-2024-1234:lodash@4.17.20  (aceita * )', class: 'mono' }),
      reason = h('textarea', { rows: 3, placeholder: 'Por que é aceitável? Qual o plano de correção?', style: 'width:100%' }),
      d = h('input', { type: 'number', value: 14, min: 1, style: 'width:100px' });
    const app = h(
      'select',
      {},
      h('option', { value: '' }, 'todas as aplicações'),
      apps.map(a => h('option', { value: a.id }, a.name)),
    );
    modal(
      'Nova exceção (waiver)',
      h(
        'div',
        {},
        h(
          'p',
          { class: 'muted' },
          'A exceção libera UM achado por tempo limitado e fica na auditoria. O "id" de cada achado aparece no log do estágio Análise do código.',
        ),
        field('Achado (categoria:regra:alvo)', fp),
        field('Vale para', app),
        field('Validade em dias (obrigatória)', d),
        field('Motivo', reason),
      ),
      async () => {
        const r = await act(
          () =>
            api('POST', '/api/secops/waivers', {
              fingerprint: fp.value,
              reason: reason.value,
              days: +d.value,
              app_id: app.value ? +app.value : null,
            }),
          'Exceção criada',
        );
        if (!r) return false;
        render();
      },
      'Criar',
    );
  };
  return h(
    'div',
    {},
    can('admin') &&
      h('div', { class: 'row', style: 'margin-bottom:12px' }, h('button', { class: 'btn pri', onclick: add }, '+ Nova exceção')),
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
                ['Achado', 'Escopo', 'Motivo', 'Validade', 'Estado', ''].map(x => h('th', {}, x)),
              ),
            ),
            h(
              'tbody',
              {},
              list.map(w =>
                h(
                  'tr',
                  {},
                  h('td', { class: 'mono', style: 'font-size:12px;word-break:break-all' }, w.fingerprint),
                  h('td', {}, w.app_name || 'todas'),
                  h('td', {}, w.reason, h('div', { class: 'muted', style: 'font-size:12px' }, 'por ' + w.created_by)),
                  h('td', {}, w.state === 'ativa' ? `${days(w.expires_at)} dia(s)` : '—'),
                  h('td', {}, badge(w.state === 'ativa' ? 'success' : 'skipped', w.state)),
                  h(
                    'td',
                    {},
                    w.state === 'ativa' &&
                      can('admin') &&
                      h(
                        'button',
                        {
                          class: 'btn sm dan',
                          onclick: async () => {
                            if (
                              (await ask('Revogar a exceção? O bloqueio volta a valer no próximo pipeline.')) &&
                              (await act(() => api('DELETE', '/api/secops/waivers/' + w.id), 'Revogada'))
                            )
                              render();
                          },
                        },
                        'Revogar',
                      ),
                  ),
                ),
              ),
            ),
          ),
        )
      : empty('Nenhuma exceção. Quando um achado bloquear um deploy e o risco for aceito, crie uma aqui — com prazo.'),
  );
}
