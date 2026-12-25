/* CI do repositório ao lado do pipeline do painel. */
import { stateIcon } from '../../core/icons.js';
import { act, api } from '../../core/api.js';
import { fill, h } from '../../core/dom.js';
import { ago, dur } from '../../core/format.js';
import { linked } from '../../core/places.js';
import { EXTRA, staff } from '../../core/state.js';
import { badge, ext } from '../../core/ui.js';

const NAMES = {
  running: 'rodando',
  queued: 'na fila',
  success: 'passou',
  failed: 'falhou',
  cancelled: 'cancelado',
  skipped: 'ignorado',
  pending: 'pendente',
  warning: 'alerta',
  waiting: 'aguardando',
};
const KINDS = { cancelled: 'skipped', pending: 'queued', waiting: 'warning' };
const stateOf = st => badge(NAMES[st] ? KINDS[st] || st : 'skipped', NAMES[st] || st);
const secs = n => (n == null ? '' : n >= 60 ? Math.floor(n / 60) + ' min ' + (n % 60) + ' s' : n + ' s');
const providerName = p => (p === 'github' ? 'GitHub Actions' : 'GitLab CI');

EXTRA.sideBySide = (a, did, sha) => {
  const box = h('div', { class: 'card mb4', hidden: true });
  const line = (st, name, extra, bold) =>
    h(
      'div',
      { class: 'ci-l' },
      stateOf(st),
      h(bold ? 'b' : 'span', { class: 'grow wrap' }, name),
      extra && h('span', { class: 'muted nowrap small' }, extra),
    );
  let timer = null,
    alive = true;
  const load = async () => {
    if (!alive || (!document.body.contains(box) && box.dataset.shown)) {
      alive = false;
      return;
    }
    let dep = null,
      ci = null,
      jobs = {};
    try {
      dep = await api('GET', '/api/deployments/' + did);
    } catch {
      /* segue só com o CI */
    }
    try {
      ci = await api('GET', `/api/apps/${a.id}/ci?sha=${encodeURIComponent((sha || '').slice(0, 40))}`);
    } catch {
      /* ignore */
    }
    if (!ci || !dep) return;
    box.hidden = false;
    box.dataset.shown = '1';
    const hasCi = !!ci.available;
    const left = h('div', {});
    if (!hasCi) {
      fill(
        left,
        h('p', { class: 'muted mt0 mb2' }, linked(ci.reason || 'Sem CI para este repositório.')),
        h(
          'details',
          {},
          h('summary', { class: 'ptr' }, 'Como ligar esta aplicação ao GitHub'),
          h(
            'ol',
            { class: 'hint ul' },
            h('li', {}, linked('Crie um repositório vazio no GitHub e cadastre o token em GitHub e GitLab.')),
            h('li', {}, 'No servidor: ', h('code', {}, 'cd ' + (a.repo_url || '<pasta do repositório>'))),
            h('li', {}, h('code', {}, `git remote add origin https://github.com/SEU-USUARIO/${a.slug || 'app'}.git`)),
            h('li', {}, h('code', {}, `git push -u origin ${a.branch || 'main'}`)),
            h(
              'li',
              {},
              'Em Configurar, Geral, troque o endereço do repositório pelo do GitHub. Crie um workflow em .github/workflows para ter CI.',
            ),
          ),
        ),
      );
    } else if (!ci.runs.length) {
      fill(
        left,
        h(
          'p',
          { class: 'muted m0' },
          `Nenhuma execução de CI para o commit ${(sha || '').slice(0, 7)} em ${ci.repo}. Se o repositório tem workflow, ele deve aparecer em alguns segundos depois do push.`,
        ),
      );
    } else {
      const runs = ci.runs.slice(0, 3);
      await Promise.all(
        runs.map(async r => {
          try {
            jobs[r.id] = await api('GET', `/api/apps/${a.id}/ci/${r.id}`);
          } catch {
            jobs[r.id] = null;
          }
        }),
      );
      fill(
        left,
        runs.map(r =>
          h(
            'div',
            { class: 'mb2' },
            line(r.status, r.name || 'execução', secs(r.duration_s), true),
            (jobs[r.id] ? jobs[r.id].jobs : []).map(j => h('div', { class: 'ci-sub' }, line(j.status, j.name, secs(j.duration_s)))),
          ),
        ),
      );
    }
    const stages = dep.stages.filter(x => x.name !== 'source');
    const right = h(
      'div',
      {},
      stages.map(x => line(x.status, x.label, x.started_at ? dur(x.started_at, x.finished_at) : '', x.name === 'ci')),
    );
    const ciRunning = hasCi && ci.running > 0,
      depRunning = ['running', 'queued', 'waiting'].includes(dep.status);
    const gate = h(
      'label',
      { class: 'opt' },
      h('input', {
        type: 'checkbox',
        checked: !!a.require_ci,
        disabled: !staff('dev') || !hasCi,
        onchange: async e => {
          const on = e.target.checked;
          const r = await act(
            () => api('PATCH', '/api/apps/' + a.id, { require_ci: on }),
            on ? 'O deploy vai esperar o CI' : 'O deploy não espera mais o CI',
          );
          if (r) a.require_ci = on;
          else e.target.checked = !on;
        },
      }),
      h(
        'span',
        { class: 'grow' },
        h('b', {}, 'Esperar o CI antes de publicar'),
        h(
          'div',
          { class: 'hint' },
          'Os dois rodam ao mesmo tempo. Ligado, o deploy só troca a produção depois que o CI deste commit passar.',
        ),
      ),
    );
    fill(
      box,
      h(
        'div',
        { class: 'row mb2' },
        h('h2', { class: 'm0' }, 'CI e deploy lado a lado'),
        h('span', { class: 'right muted' }, ciRunning || depRunning ? 'atualizando ao vivo' : 'concluído'),
      ),
      h(
        'div',
        { class: 'grid g2' },
        h('div', {}, h('h4', { class: 'mt0 mb2' }, hasCi ? providerName(ci.provider) + ' · ' + ci.repo : 'CI do repositório'), left),
        h('div', {}, h('h4', { class: 'mt0 mb2' }, 'Pipeline do OpsHub #' + dep.id), right),
      ),
      h('div', { class: 'mt3' }, gate),
    );
    clearTimeout(timer);
    if (ciRunning || depRunning) timer = setTimeout(load, 4000);
  };
  load();
  return box;
};

EXTRA.ciCard = (appId, sha) => {
  const box = h('div', { class: 'card mb4', hidden: true });
  const KEY = 'tb_ci_' + appId + (sha ? '_' + sha.slice(0, 7) : '');
  const getOpen = () => {
    try {
      return sessionStorage.getItem(KEY) || '';
    } catch {
      return '';
    }
  };
  const setOpen = v => {
    try {
      v ? sessionStorage.setItem(KEY, v) : sessionStorage.removeItem(KEY);
    } catch {
      /* ignore */
    }
  };
  const link = (u, t) => (u ? ext(u, t) : null);

  const jobsView = async (runId, holder) => {
    try {
      const d = await api('GET', `/api/apps/${appId}/ci/${runId}`);
      fill(
        holder,
        d.summary && h('div', { class: 'diag-sum mt2 mb2' }, d.summary),
        d.hint && h('p', { class: 'hint mt0 mb2' }, 'Dica: ' + d.hint),
        d.jobs.map(j =>
          h(
            'details',
            { class: 'ci-job', open: j.status === 'failed' && !j.allow_failure },
            h(
              'summary',
              { class: 'row ptr' },
              stateOf(j.status),
              h('b', {}, j.name),
              j.group && h('span', { class: 'muted' }, j.group),
              j.allow_failure && h('span', { class: 'chip' }, 'pode falhar'),
              h('span', { class: 'muted' }, secs(j.duration_s)),
              link(j.url, 'log no provedor'),
            ),
            j.steps && j.steps.length
              ? h(
                  'div',
                  { class: 'ci-sub' },
                  j.steps.map(x =>
                    h('div', { class: 'row small' + (x.status === 'failed' ? ' t-bad' : '') }, stateIcon(x.status, 14), x.name),
                  ),
                )
              : null,
          ),
        ),
        d.log_url && h('div', { class: 'mt2' }, link(d.log_url, 'Abrir o log do job que falhou')),
      );
    } catch (e) {
      fill(holder, h('p', { class: 'muted' }, e.message || 'Não foi possível carregar os jobs.'));
    }
  };

  const load = async () => {
    let r;
    try {
      r = await api('GET', `/api/apps/${appId}/ci` + (sha ? '?sha=' + encodeURIComponent(sha.slice(0, 40)) : ''));
    } catch {
      return;
    }
    if (!r.available) {
      if (sha || /nem do GitLab/.test(r.reason || '')) return; // repositório local ou sem CI: não polui a tela
      box.hidden = false;
      return fill(box, h('h2', {}, 'CI do repositório'), h('p', { class: 'muted m0' }, linked(r.reason)));
    }
    if (!r.runs.length) {
      if (sha) return;
      box.hidden = false;
      return fill(
        box,
        h('h2', {}, 'CI do repositório'),
        h(
          'p',
          { class: 'muted m0' },
          `Nenhuma execução recente em ${r.repo} (branch ${r.branch}). Crie um workflow (GitHub Actions) ou um .gitlab-ci.yml para ver aqui.`,
        ),
      );
    }
    box.hidden = false;
    let openId = getOpen() || (sha ? r.runs[0].id : '');
    const rows = r.runs.slice(0, sha ? 5 : 8).map(x => {
      const holder = h('div', { class: 'ci-sub' });
      const wrap = h('div', { class: 'ci-run' });
      const head = h(
        'div',
        { class: 'row ptr', tabindex: 0, role: 'button', 'aria-expanded': String(openId === x.id) },
        stateOf(x.status),
        h('b', {}, x.name || 'execução'),
        h('span', { class: 'mono' }, x.sha),
        x.event && h('span', { class: 'chip' }, x.event),
        x.title && h('span', { class: 'muted' }, x.title.slice(0, 50)),
        h('span', { class: 'right muted' }, [secs(x.duration_s), x.started_at ? ago(x.started_at) : ''].filter(Boolean).join(' · ')),
      );
      const toggle = () => {
        if (holder.childNodes.length) {
          holder.replaceChildren();
          setOpen('');
          head.setAttribute('aria-expanded', 'false');
        } else {
          setOpen(x.id);
          head.setAttribute('aria-expanded', 'true');
          fill(holder, h('p', { class: 'muted' }, 'Carregando os jobs…'));
          jobsView(x.id, holder);
        }
      };
      head.onclick = toggle;
      head.onkeydown = e => {
        if (e.key === 'Enter' || e.key === ' ') {
          e.preventDefault();
          toggle();
        }
      };
      if (openId === x.id) {
        fill(holder, h('p', { class: 'muted' }, 'Carregando os jobs…'));
        jobsView(x.id, holder);
      }
      wrap.append(head, holder);
      return wrap;
    });
    fill(
      box,
      h(
        'div',
        { class: 'row' },
        h('h2', { class: 'm0' }, sha ? 'CI deste commit' : 'CI do repositório'),
        h('span', { class: 'muted' }, `${providerName(r.provider)} · ${r.repo} · ${r.branch}`),
        r.running > 0 && badge('running', r.running + ' rodando'),
      ),
      rows,
      h(
        'p',
        { class: 'hint mt2 mb0' },
        'Somente leitura: é o CI da própria aplicação. O deploy continua sendo feito pelo pipeline do OpsHub.',
      ),
    );
    if (r.running > 0)
      setTimeout(() => {
        if (document.body.contains(box)) load();
      }, 7000);
  };
  load();
  return box;
};
