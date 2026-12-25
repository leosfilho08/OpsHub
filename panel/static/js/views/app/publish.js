/* Publicar e promover. Com ambiente de teste, "publicar" vai primeiro para ele e a produção recebe a mesma versão pela promoção. */
import { act, api } from '../../core/api.js';
import { h } from '../../core/dom.js';
import { ago, count, sha7 } from '../../core/format.js';
import { go } from '../../core/router.js';
import { can } from '../../core/state.js';
import { alertBox, mark, modal } from '../../core/ui.js';

const LEVEL = { ok: 'ok', warn: 'warn', fail: 'bad' };

const testFirst = a => !!(a.test_env && a.test_env.gate);
const inTest = a => a.environment === 'test';
/** Onde a versão nova desta aplicação é publicada. */
const publishId = a => (testFirst(a) ? a.test_env.id : a.id);
const publishLabel = a => (testFirst(a) || inTest(a) ? 'Publicar no teste' : 'Deploy agora');

async function publish(a, id = publishId(a), body) {
  const r = await act(
    () => api('POST', `/api/apps/${id}/deploy`, body),
    testFirst(a) && id !== a.id ? 'Publicando no teste' : 'Pipeline iniciado',
  );
  if (r) go(`#/apps/${id}/pipelines/${r.deployment}`);
}

const checksList = checks =>
  h(
    'div',
    {},
    checks.map(c =>
      h(
        'div',
        { class: 'check' },
        mark(LEVEL[c.level] || 'info'),
        h('div', { class: 'grow' }, h('b', {}, c.title), c.detail && h('div', { class: 'hint' }, c.detail)),
      ),
    ),
  );

const changesList = changes =>
  h(
    'ul',
    { class: 'env-changes' },
    changes.map(c =>
      h(
        'li',
        {},
        h('span', { class: 'mono' }, sha7(c.sha)),
        h('span', {}, c.subject),
        h('span', { class: 'hint' }, `${c.author}, ${ago(c.at)}`),
      ),
    ),
  );

/** Confere e leva para a produção (`id`) a versão que está no ar no ambiente de teste. */
async function promote(id) {
  const plan = await act(() => api('GET', `/api/apps/${id}/promote-plan`));
  if (!plan) return;
  const risky = plan.checks.some(c => c.level === 'warn' && /release/.test(c.title)),
    backup = h('input', { type: 'checkbox', checked: risky });
  const body = h(
    'div',
    {},
    checksList(plan.checks),
    plan.changes.length > 0 && h('h3', { class: 'mt4' }, count(plan.changes.length, 'mudança vai', 'mudanças vão') + ' para a produção'),
    plan.changes.length > 0 && changesList(plan.changes),
    plan.safe && h('label', { class: 'opt mt3' }, backup, 'Fazer backup dos bancos e volumes da produção antes'),
    !plan.safe && h('div', { class: 'mt3' }, alertBox('bad', 'Não dá para promover agora', 'Resolva os itens marcados com erro.')),
  );
  if (!plan.safe || !can('dev')) return modal('Verificações antes de promover', body, null);
  modal(
    'Levar esta versão para a produção?',
    body,
    async () => {
      const r = await act(() => api('POST', `/api/apps/${id}/promote`, { backup_first: backup.checked }), 'Promovendo a versão');
      if (!r) return false;
      go(`#/apps/${id}/pipelines/${r.deployment}`);
    },
    'Promover para a produção',
  );
}

export { changesList, checksList, inTest, promote, publish, publishId, publishLabel, testFirst };
