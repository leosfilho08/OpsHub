/* Publicar e promover. Com ambiente de teste, "publicar" vai primeiro para ele e a produção recebe a mesma versão pela promoção. */
import { asError } from '../../core/errors';
import { act, api } from '../../core/api';
import { h } from '../../core/dom';
import { ago, count, sha7 } from '../../core/format';
import { go, render } from '../../core/router';
import { can } from '../../core/state';
import { alertBox, btn, mark, modal, toast } from '../../core/ui';
import { sayWindow } from './window-field';

const LEVEL = { ok: 'ok', warn: 'warn', fail: 'bad' };

const testFirst = a => !!(a.test_env && a.test_env.gate);
const inTest = a => a.environment === 'test';
/** Onde a versão nova desta aplicação é publicada. */
const publishId = a => (testFirst(a) ? a.test_env.id : a.id);
const publishLabel = a => (testFirst(a) || inTest(a) ? 'Publicar no teste' : 'Publicar');

/** Fora do horário de publicar: a fila ou agora. Devolve a escolha, ou null se a pessoa desistir. */
const chooseMoment = w =>
  new Promise<string | false>(resolve => {
    const option = (value, title, hint, checked?) =>
      h(
        'label',
        { class: 'pick' },
        h('input', { type: 'radio', name: 'moment', value, checked }),
        h('span', {}, h('b', {}, title), h('span', { class: 'hint block' }, hint)),
      );
    const body = h(
      'div',
      {},
      h('p', {}, `Esta aplicação publica em: ${sayWindow(w.text)}. Agora são ${w.now} no relógio da Opsteira.`),
      option('queue', 'Deixar na fila', `Sai ${w.opens}. Se chegar um commit novo antes, vai o mais recente.`, true),
      w.can_skip
        ? option('now', 'Publicar agora mesmo', 'Fora do horário. Fica registrado na auditoria.')
        : h('p', { class: 'hint' }, 'O horário é regra obrigatória: fora dele, só um administrador publica.'),
    );
    const close = modal(
      'Fora do horário de publicar',
      body,
      () => done(body.querySelector<HTMLInputElement>('input:checked')!.value),
      'Continuar',
    );
    const done = value => (seen.disconnect(), resolve(value), true);
    const seen = new MutationObserver(() => body.isConnected || done(null)); // Cancelar, Esc
    seen.observe(document.body, { childList: true });
    return close;
  });

/** Pede uma publicação e mostra o andamento dela. Serve para publicar, publicar um commit e promover. */
async function send(id, path, body = {}, okMsg = 'Publicação iniciada') {
  let r;
  try {
    r = await api('POST', `/api/apps/${id}/${path}`, body);
  } catch (e) {
    const closed = asError(e).data && asError(e).data.window;
    if (!closed) return void toast(asError(e).message, true);
    const choice = await chooseMoment(closed);
    r = choice && (await act(() => api('POST', `/api/apps/${id}/${path}`, { ...body, [choice]: true })));
    okMsg = choice === 'queue' ? `Na fila: sai ${closed.opens}` : okMsg;
  }
  if (!r) return;
  toast(okMsg);
  if (r.deployment) return go(`#/apps/${id}/pipelines/${r.deployment}`);
  if (location.hash.startsWith(`#/apps/${id}`)) render();
  else go('#/apps/' + id);
}

const publish = (a, id = publishId(a), body?) =>
  send(id, 'deploy', body, testFirst(a) && id !== a.id ? 'Publicando no teste' : 'Publicação iniciada');

/** Aviso de que uma versão espera na fila, com as saídas: publicar já ou desistir. */
function queueNotice(a) {
  const w = a.publish_window,
    q = w && w.waiting;
  if (!q) return null;
  const what = [q.sha && sha7(q.sha), q.msg && `“${q.msg}”`].filter(Boolean).join(' ') || 'A versão mais nova da branch';
  const when = a.running_pipeline
    ? 'Sai quando a publicação em andamento terminar.'
    : w.open
      ? 'Sai em instantes.'
      : `Sai ${w.opens}. O horário é ${sayWindow(w.text)}.`;
  const why =
    { poll: 'commit novo', webhook: 'commit novo', promote: 'promoção pedida por ' + q.actor }[q.trigger] || 'pedido por ' + q.actor;
  return alertBox(
    'info',
    'Uma versão espera na fila',
    `${what} (${why}, ${ago(q.created_at)}). ${when}`,
    can('dev') &&
      w.can_skip &&
      !a.running_pipeline &&
      btn(
        'Publicar agora',
        async () => {
          const r = await act(() => api('POST', `/api/apps/${a.id}/queue/now`), 'Publicação iniciada');
          if (r) go(`#/apps/${a.id}/pipelines/${r.deployment}`);
        },
        'sm',
      ),
    can('dev') &&
      btn(
        'Tirar da fila',
        async () => {
          if (await act(() => api('DELETE', `/api/apps/${a.id}/queue`), 'Versão tirada da fila')) render();
        },
        'sm',
      ),
  );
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
  const named = v => [h('span', { class: 'mono' }, sha7(v.commit_sha)), v.commit_msg ? ` “${v.commit_msg}”` : ''];
  const body = h(
    'div',
    {},
    plan.version && h('p', {}, 'Vai para a produção: ', named(plan.version), '.'),
    plan.version &&
      h(
        'p',
        { class: 'hint mb3' },
        plan.production ? ['No ar hoje: ', named(plan.production), '.'] : 'A produção ainda não tem nenhuma versão no ar.',
      ),
    checksList(plan.checks),
    plan.changes.length > 0 && h('h3', { class: 'mt4' }, count(plan.changes.length, 'mudança vai', 'mudanças vão') + ' para a produção'),
    plan.changes.length > 0 && changesList(plan.changes),
    plan.safe && h('label', { class: 'opt mt3' }, backup, 'Fazer backup dos bancos e volumes da produção antes'),
    !plan.safe && h('div', { class: 'mt3' }, alertBox('bad', 'Não dá para promover agora', 'Resolva os itens marcados com erro.')),
  );
  if (!plan.safe || !can('dev')) return modal('Verificações antes de promover', body, null);
  modal(
    `Promover ${plan.version ? 'a versão ' + sha7(plan.version.commit_sha) : 'esta versão'} para a produção?`,
    body,
    () => void send(id, 'promote', { backup_first: backup.checked }, 'Promovendo a versão'),
    'Promover para a produção',
  );
}

export { changesList, checksList, inTest, promote, publish, publishId, publishLabel, queueNotice, send, testFirst };
