/* DevSecOps: aba Exceções. */
import { act, api } from '../../core/api.js';
import { h } from '../../core/dom.js';
import { count } from '../../core/format.js';
import { render } from '../../core/router.js';
import { can } from '../../core/state.js';
import { dataTable } from '../../core/table.js';
import { ask, badge, btn, drawer, empty, field, item, menu, sel } from '../../core/ui.js';
import { days } from './common.js';

function add(apps) {
  const finding = h('input', { placeholder: 'sca:CVE-2024-1234:lodash@4.17.20', class: 'mono' }),
    reason = h('textarea', { rows: 4, placeholder: 'Por que é aceitável? Qual o plano de correção?' }),
    validity = h('input', { type: 'number', value: 14, min: 1 }),
    app = sel([['', 'todas as aplicações'], ...apps.map(a => [a.id, a.name])], '');
  drawer(
    'Nova exceção',
    'Libera um achado por tempo limitado e fica na auditoria.',
    h(
      'div',
      {},
      field('Achado (categoria:regra:alvo)', finding, '', 'O id aparece no log do estágio Análise do código. Aceita *.'),
      field('Vale para', app),
      field('Validade em dias', validity),
      field('Motivo', reason),
    ),
    {
      okLabel: 'Criar exceção',
      onOk: async () => {
        const body = { fingerprint: finding.value, reason: reason.value, days: +validity.value, app_id: app.value ? +app.value : null };
        if (!(await act(() => api('POST', '/api/secops/waivers', body), 'Exceção criada'))) return false;
        render();
      },
    },
  );
}

async function revoke(w) {
  if (!(await ask('Revogar a exceção? O bloqueio volta a valer no próximo pipeline.'))) return;
  if (await act(() => api('DELETE', '/api/secops/waivers/' + w.id), 'Revogada')) render();
}

export async function tabWaivers() {
  const [list, apps] = await Promise.all([api('GET', '/api/secops/waivers?all=1'), api('GET', '/api/apps')]);
  const create = can('admin') && (() => btn('Nova exceção', () => add(apps), 'pri', { icon: 'plus' }));
  const active = w => w.state === 'ativa';
  return dataTable({
    key: 'waivers',
    title: 'Exceções',
    rows: list,
    search: w => [w.fingerprint, w.reason, w.app_name, w.created_by].join(' '),
    placeholder: 'Buscar exceção',
    actions: create && create(),
    filters: [
      {
        id: 'state',
        label: 'Todos os estados',
        options: [...new Set(list.map(w => w.state))].map(s => [s, s]),
        test: (w, s) => w.state === s,
      },
    ],
    none: empty(
      'Nenhuma exceção',
      'Quando um achado bloquear um deploy e o risco for aceito, crie uma aqui, com prazo.',
      create && create(),
    ),
    columns: [
      {
        name: 'Achado',
        sort: w => w.fingerprint,
        cell: w => [h('span', { class: 'mono wrap block' }, w.fingerprint), h('span', { class: 'hint' }, w.reason)],
      },
      { name: 'Vale para', sort: w => w.app_name || '', cell: w => w.app_name || 'todas' },
      { name: 'Criada por', sort: w => w.created_by, cell: w => w.created_by },
      { name: 'Vence em', sort: w => w.expires_at, cell: w => (active(w) ? count(days(w.expires_at), 'dia', 'dias') : '—') },
      { name: 'Estado', sort: w => w.state, cell: w => badge(active(w) ? 'success' : 'skipped', w.state) },
      {
        name: '',
        cls: 'act',
        cell: w =>
          active(w) &&
          can('admin') &&
          menu(
            'Ações da exceção',
            item('x', 'Revogar', () => revoke(w), { danger: true }),
          ),
      },
    ],
  });
}
