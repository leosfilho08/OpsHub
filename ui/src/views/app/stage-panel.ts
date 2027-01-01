/* Detalhe da etapa clicada: passos, log e de quem ela depende. Serve para a Opsteira, o GitHub e o GitLab. */
import { asError } from '../../core/errors';
import { stateIcon } from '../../core/icons';
import { api } from '../../core/api';
import { fill, h } from '../../core/dom';
import { LABEL, dur } from '../../core/format';
import { EXTRA } from '../../core/state';
import { badge, ext } from '../../core/ui';
import { isBusy, providerName, siteName } from './provider-flow';
import { sourceIcon } from './stage-flow';

const TRIES = 4,
  RETRY = 5000;

const stepsList = steps =>
  h(
    'ol',
    { class: 'pl-steps', 'aria-label': 'Passos' },
    steps.map(x =>
      h(
        'li',
        { class: 's-' + x.status, title: LABEL[x.status] },
        stateIcon(x.status, 14),
        h('span', { class: 'grow' }, x.name, h('span', { class: 'sr-only' }, ': ' + LABEL[x.status])),
        x.started_at && x.finished_at && h('span', { class: 'muted small nowrap' }, dur(x.started_at, x.finished_at)),
      ),
    ),
  );

function stagePanel(a, d) {
  const title = h('div', { class: 'row mb2' }),
    about = h('div', {}),
    doing = h('p', { class: 'mark mb2', hidden: true }),
    logEl = h('pre', { class: 'log', tabindex: 0, 'aria-label': 'Log da etapa' }),
    logs = new Map(); // log do provedor por job: { text, final, note, tries }
  let cur: any = null,
    drawn = '',
    timer: number | undefined;
  const tools = EXTRA.logTools(d, () => cur, logEl);

  /** O que mostrar no lugar do log quando ele ainda não existe */
  const noLog = s => {
    const j = s.job;
    if (s.status === 'pending') return j.needs.length ? `Ainda não começou. Espera: ${j.needs.join(', ')}.` : 'Ainda não começou.';
    if (s.status === 'queued') return `Na fila do ${siteName(s.provider)}.`;
    if (['skipped', 'cancelled'].includes(s.status) && !s.started_at)
      return `Este job não rodou (${s.status === 'skipped' ? 'pulado' : LABEL[s.status]}).`;
    if (j.has_log === false) return 'Este job só dispara outra pipeline e não tem log próprio.';
    if (s.status === 'running' && s.provider === 'github')
      return 'O GitHub só entrega o log quando o job termina.' + (j.steps.length ? ' Enquanto isso, acompanhe os passos acima.' : '');
    return '';
  };

  async function fetchLog(s) {
    const id = s.job.id,
      known = logs.get(id) || { text: '', tries: 0 };
    if (known.busy || known.final) return;
    known.busy = true;
    logs.set(id, known);
    let r;
    try {
      r = await api('GET', `/api/apps/${a.id}/ci-log/${id}`);
    } catch (e) {
      r = { available: false, reason: asError(e).message };
    }
    known.busy = false;
    known.tries++;
    known.text = r.available ? (r.truncated ? '(só o fim do log: ele é muito grande)\n' : '') + (r.log || '(sem saída)') : r.reason;
    known.final = r.available && !isBusy(s.status);
    if (!logEl.isConnected || !cur || !cur.job || cur.job.id !== id) return;
    paintLog();
    // o log demora alguns segundos para ficar pronto depois que o job termina
    clearTimeout(timer);
    if (!known.final && !isBusy(cur.status) && known.tries < TRIES)
      timer = setTimeout(() => cur!.job && cur!.job.id === id && fetchLog(cur), RETRY);
  }

  function paintLog() {
    if (cur!.job) cur!.log = noLog(cur) || (logs.get(cur!.job.id) || {}).text || 'Buscando o log…';
    const stuck = logEl.scrollHeight - logEl.scrollTop - logEl.clientHeight < 24,
      top = logEl.scrollTop;
    tools.paint();
    logEl.scrollTop = stuck ? logEl.scrollHeight : top;
  }

  /** O download que a etapa espera, com o andamento */
  function paintDoing(s) {
    const text = (s.status === 'running' && s.doing) || '';
    doing.hidden = !text;
    if (doing.textContent !== text) fill(doing, stateIcon('running', 14), h('span', {}, text));
  }

  function describe(s) {
    const now = JSON.stringify([s.name, s.status, s.job]);
    if (now === drawn) return; // nada mudou: não recria o link nem os passos
    drawn = now;
    el.className = 'card mb4 ' + (s.job ? 'src-ci' : 'src-own'); // o mesmo tom da pipeline de onde a etapa veio
    const where = s.job ? providerName(s.provider) : 'Opsteira';
    fill(
      title,
      sourceIcon(s.job ? s.provider : 'opsteira'),
      h('h2', { class: 'm0' }, s.label),
      badge(s.status),
      h('span', { class: 'muted' }, where),
      s.job && s.job.url && h('span', { class: 'right small' }, ext(s.job.url, 'Abrir no ' + siteName(s.provider))),
    );
    fill(
      about,
      s.job && s.job.needs.length > 0 && h('p', { class: 'hint mt0 mb2' }, 'Começa depois de: ' + s.job.needs.join(', ') + '.'),
      s.job && s.job.allow_failure && h('p', { class: 'hint mt0 mb2' }, 'Este job pode falhar sem reprovar a pipeline.'),
      s.job && s.job.steps.length > 0 && stepsList(s.job.steps),
    );
  }

  function show(s) {
    const other = !cur || cur.name !== s.name;
    cur = s;
    describe(s);
    paintDoing(s);
    paintLog();
    if (other) logEl.scrollTop = 0;
    if (s.job && s.job.id && !noLog(s)) fetchLog(s);
  }

  const el = h('div', {}, title, about, doing, logEl, tools.el);
  return { el, show };
}

export { stagePanel };
