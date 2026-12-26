/* Backups: o teste que abre de verdade o último backup de cada item. */
import { act, api } from '../core/api.js';
import { h } from '../core/dom.js';
import { ago, count } from '../core/format.js';
import { render } from '../core/router.js';
import { alertBox, badge, btn, kv, section, sel } from '../core/ui.js';

const EVERY = [
  [7, 'Toda semana'],
  [30, 'Todo mês'],
  [0, 'Desligado'],
];

const testNow = async what => {
  if (await act(() => api('POST', '/api/backups/test', what || {}), 'Teste iniciado')) render();
};

/** Os testes dos itens de uma linha da lista (uma aplicação pode ter vários volumes) */
const testsOf = (restore, kind, id) => restore.items.filter(t => t.kind === kind && (t.ref_id || 0) === (id || 0));

const testCell = tests => {
  if (!tests.length) return h('span', { class: 'muted' }, 'ainda não testado');
  const bad = tests.find(t => !t.ok),
    t = bad || tests[0];
  return [
    badge(bad ? 'failed' : 'success', bad ? 'não restaura' : 'restaura'),
    h('div', { class: 'hint wrap' }, `${ago(t.at)}${t.outside ? ', com a cópia de fora' : ''}: ${t.detail}`),
  ];
};

const result = r => {
  const good = r.items.filter(t => t.ok).length;
  if (!r.total) return 'ainda não há backup para testar';
  return r.items.length
    ? `${good} de ${count(r.total, 'item testado e restaurando', 'itens testados e restaurando')}`
    : 'nenhum teste ainda';
};

function restoreTestSection(r) {
  const every = sel(EVERY, r.every_d, false, 'De quanto em quanto tempo testar'),
    last = Math.max(0, ...r.items.map(t => t.at));
  every.addEventListener('change', async () => {
    await act(() => api('PUT', '/api/backups/test/policy', { every_d: Number(every.value) }), 'Agenda do teste salva');
    render();
  });
  return section(
    'Teste de restauração',
    'O painel abre o último backup de cada item para saber se ele volta mesmo. Bancos são restaurados em um banco temporário, apagado no fim. Nada do que está no ar é tocado.',
    r.items.some(t => !t.ok) &&
      alertBox('bad', 'Há backup que não restaura', 'Veja o motivo na lista acima, faça um backup novo e teste de novo.'),
    kv({
      Testar: every,
      Resultado: result(r),
      'Último teste': last ? ago(last) : 'ainda não houve',
      ...(r.running && { Agora: h('span', { role: 'status' }, `testando ${r.running}…`) }),
    }),
    h(
      'div',
      { class: 'row mt4' },
      btn('Testar todos agora', () => testNow(), '', { disabled: !!r.running || !r.total }),
    ),
  );
}

export { restoreTestSection, testCell, testNow, testsOf };
