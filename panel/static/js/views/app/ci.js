/* CI do repositório ao lado do pipeline do painel. */
import { act, api } from '../../core/api.js';
import { fill, h } from '../../core/dom.js';
import { ago, dur } from '../../core/format.js';
import { EXTRA, staff } from '../../core/state.js';
import { badge } from '../../core/ui.js';

EXTRA.sideBySide = (a, did, sha) => {
  const box = h('div', { class: 'card', style: 'margin-bottom:14px;display:none' });
  const PT = {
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
  const KIND = {
    running: 'running',
    queued: 'queued',
    success: 'success',
    failed: 'failed',
    cancelled: 'skipped',
    skipped: 'skipped',
    pending: 'queued',
    warning: 'warning',
    waiting: 'warning',
  };
  const sb = st => badge(KIND[st] || 'skipped', PT[st] || st);
  const secs = n => (n == null ? '' : n >= 60 ? Math.floor(n / 60) + ' min ' + (n % 60) + ' s' : n + ' s');
  const line = (st, name, extra, bold) =>
    h(
      'div',
      { class: 'row', style: 'gap:8px;padding:5px 0;border-bottom:1px solid var(--line);flex-wrap:nowrap;align-items:center' },
      sb(st),
      h(bold ? 'b' : 'span', { style: 'flex:1;min-width:0;overflow-wrap:anywhere' }, name),
      extra && h('span', { class: 'muted', style: 'white-space:nowrap;font-size:12px' }, extra),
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
    box.style.display = '';
    box.dataset.shown = '1';
    const hasCi = !!ci.available;
    const left = h('div', {});
    if (!hasCi) {
      fill(
        left,
        h('p', { class: 'muted', style: 'margin:0 0 8px' }, ci.reason || 'Sem CI para este repositório.'),
        h(
          'details',
          {},
          h('summary', { style: 'cursor:pointer' }, 'Como ligar esta aplicação ao GitHub'),
          h(
            'ol',
            { class: 'hint', style: 'margin:6px 0 0 16px;padding:0' },
            h('li', {}, 'Crie um repositório vazio no GitHub e cadastre o token em Integrações.'),
            h('li', {}, 'No servidor: ', h('code', {}, 'cd ' + (a.repo_url || '<pasta do repositório>'))),
            h('li', {}, h('code', {}, `git remote add origin https://github.com/SEU-USUARIO/${a.slug || 'app'}.git`)),
            h('li', {}, h('code', {}, `git push -u origin ${a.branch || 'main'}`)),
            h(
              'li',
              {},
              'Em Configuração da aplicação, troque a URL do repositório pela do GitHub. Crie um workflow em .github/workflows para ter CI.',
            ),
          ),
        ),
      );
    } else if (!ci.runs.length) {
      fill(
        left,
        h(
          'p',
          { class: 'muted', style: 'margin:0' },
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
            { style: 'margin-bottom:8px' },
            line(r.status, r.name || 'execução', secs(r.duration_s), true),
            (jobs[r.id] ? jobs[r.id].jobs : []).map(j =>
              h('div', { style: 'margin-left:14px' }, line(j.status, j.name, secs(j.duration_s))),
            ),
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
        style: 'width:auto;flex:none;margin:3px 0 0',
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
        { style: 'flex:1;min-width:0' },
        h('b', {}, 'Esperar o CI antes de publicar'),
        h(
          'div',
          { class: 'hint' },
          'Os dois rodam ao mesmo tempo (testes e build do OpsHub andam enquanto o CI roda). Ligado, a etapa "CI" do OpsHub aguarda o CI deste commit ficar verde antes de trocar a produção; se falhar, a produção não muda.',
        ),
      ),
    );
    fill(
      box,
      h(
        'div',
        { class: 'row', style: 'margin-bottom:8px' },
        h('h2', { style: 'margin:0' }, 'Lado a lado: CI × OpsHub'),
        h('span', { class: 'right muted' }, ciRunning || depRunning ? 'atualizando ao vivo…' : 'concluído'),
      ),
      h(
        'div',
        { class: 'grid g2' },
        h(
          'div',
          {},
          h(
            'h4',
            { style: 'margin:0 0 6px' },
            hasCi ? (ci.provider === 'github' ? 'GitHub Actions' : 'GitLab CI') + ' · ' + ci.repo : 'CI do repositório',
          ),
          left,
        ),
        h('div', {}, h('h4', { style: 'margin:0 0 6px' }, 'Pipeline do OpsHub #' + dep.id), right),
      ),
      h('div', { style: 'margin-top:10px' }, gate),
    );
    clearTimeout(timer);
    if (ciRunning || depRunning) timer = setTimeout(load, 4000);
  };
  load();
  return box;
};

EXTRA.ciCard = (appId, sha) => {
  const box = h('div', { class: 'card', style: 'margin-bottom:14px;display:none' });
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
  const PT = { running: 'rodando', queued: 'na fila', success: 'passou', failed: 'falhou', cancelled: 'cancelado', skipped: 'ignorado' };
  const KIND = { running: 'running', queued: 'queued', success: 'success', failed: 'failed', cancelled: 'skipped', skipped: 'skipped' };
  const sb = st => badge(KIND[st] || 'skipped', PT[st] || st);
  const secs = n => (n == null ? '' : n >= 60 ? Math.floor(n / 60) + ' min ' + (n % 60) + ' s' : n + ' s');
  const link = (u, t) => (u ? h('a', { href: u, target: '_blank', rel: 'noopener noreferrer' }, t) : null);

  const jobsView = async (runId, holder) => {
    try {
      const d = await api('GET', `/api/apps/${appId}/ci/${runId}`);
      fill(
        holder,
        d.summary && h('div', { class: 'diag-sum', style: 'margin:6px 0' }, d.summary),
        d.hint && h('p', { class: 'hint', style: 'margin:0 0 8px' }, 'Dica: ' + d.hint),
        d.jobs.map(j =>
          h(
            'details',
            { class: 'check', open: j.status === 'failed' && !j.allow_failure, style: 'display:block;padding:6px 0' },
            h(
              'summary',
              { style: 'cursor:pointer;list-style:none;display:flex;gap:8px;align-items:center;flex-wrap:wrap' },
              sb(j.status),
              h('b', {}, j.name),
              j.group && h('span', { class: 'muted' }, j.group),
              j.allow_failure && h('span', { class: 'chip' }, 'pode falhar'),
              h('span', { class: 'muted' }, secs(j.duration_s)),
              link(j.url, 'log no provedor ↗'),
            ),
            j.steps && j.steps.length
              ? h(
                  'div',
                  { style: 'margin:6px 0 2px 14px' },
                  j.steps.map(x =>
                    h(
                      'div',
                      { class: 'row', style: 'gap:8px;font-size:13px;' + (x.status === 'failed' ? 'color:var(--red)' : '') },
                      h(
                        'span',
                        { style: 'width:16px' },
                        x.status === 'success' ? '✓' : x.status === 'failed' ? '✕' : x.status === 'running' ? '…' : '–',
                      ),
                      x.name,
                    ),
                  ),
                )
              : null,
          ),
        ),
        d.log_url && h('div', { style: 'margin-top:6px' }, link(d.log_url, 'Abrir o log do job que falhou ↗')),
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
      box.style.display = '';
      return fill(box, h('h2', {}, 'CI do repositório'), h('p', { class: 'muted', style: 'margin:0' }, r.reason));
    }
    if (!r.runs.length) {
      if (sha) return;
      box.style.display = '';
      return fill(
        box,
        h('h2', {}, 'CI do repositório'),
        h(
          'p',
          { class: 'muted', style: 'margin:0' },
          `Nenhuma execução recente em ${r.repo} (branch ${r.branch}). Crie um workflow (GitHub Actions) ou um .gitlab-ci.yml para ver aqui.`,
        ),
      );
    }
    box.style.display = '';
    let openId = getOpen() || (sha ? r.runs[0].id : '');
    const rows = r.runs.slice(0, sha ? 5 : 8).map(x => {
      const holder = h('div', { style: 'margin:6px 0 4px 6px' });
      const wrap = h('div', { class: 'check', style: 'display:block;padding:8px 0' });
      const head = h(
        'div',
        { class: 'row', style: 'gap:10px;cursor:pointer', tabindex: 0, role: 'button', 'aria-expanded': String(openId === x.id) },
        sb(x.status),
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
          fill(holder, h('p', { class: 'muted' }, 'Carregando jobs…'));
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
        fill(holder, h('p', { class: 'muted' }, 'Carregando jobs…'));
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
        h('h2', { style: 'margin:0' }, sha ? 'CI deste commit' : 'CI do repositório'),
        h('span', { class: 'muted' }, `${r.provider === 'github' ? 'GitHub Actions' : 'GitLab CI'} · ${r.repo} · ${r.branch}`),
        r.running > 0 && badge('running', r.running + ' rodando'),
      ),
      rows,
      h(
        'p',
        { class: 'hint', style: 'margin:8px 0 0' },
        'Somente leitura: é o CI da própria aplicação. O deploy continua sendo feito pela pipeline do OpsHub.',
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
