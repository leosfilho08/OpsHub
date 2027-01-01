/* Execuções recentes do CI do repositório, na aba Pipelines. */
import { asError } from '../../core/errors';
import { stateIcon } from '../../core/icons';
import { api } from '../../core/api';
import { fill, h } from '../../core/dom';
import { ago } from '../../core/format';
import { linked } from '../../core/places';
import { EXTRA } from '../../core/state';
import { badge, ext } from '../../core/ui';
import { providerName } from './provider-flow';

const NAMES = {
  running: 'em andamento',
  queued: 'na fila',
  success: 'passou',
  failed: 'falhou',
  cancelled: 'cancelado',
  skipped: 'pulado',
  pending: 'pendente',
  warning: 'alerta',
  waiting: 'aguardando',
};
const KINDS = { cancelled: 'skipped', pending: 'queued', waiting: 'warning' };
const stateOf = st => badge(NAMES[st] ? KINDS[st] || st : 'skipped', NAMES[st] || st);
const secs = n => (n == null ? '' : n >= 60 ? Math.floor(n / 60) + ' min ' + (n % 60) + ' s' : n + ' s');

EXTRA.ciCard = appId => {
  const box = h('div', { class: 'card mb4', hidden: true });
  const KEY = 'tb_ci_' + appId;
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
  // sem nada para mostrar, uma linha: o que importa nesta aba é a lista de pipelines logo abaixo
  const oneLine = text => {
    box.className = 'hint mb4';
    fill(box, h('b', {}, 'CI do repositório: '), text);
  };
  const link = (u, t) => (u ? ext(u, t) : null);

  const jobsView = async (runId, holder) => {
    try {
      const d = await api('GET', `/api/apps/${appId}/ci/${runId}`);
      fill(
        holder,
        d.duration_s != null && h('p', { class: 'muted small mt0 mb2' }, 'Rodou por ' + secs(d.duration_s)),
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
      fill(holder, h('p', { class: 'muted' }, asError(e).message || 'Não foi possível carregar os jobs.'));
    }
  };

  const load = async () => {
    let r;
    try {
      r = await api('GET', `/api/apps/${appId}/ci`);
    } catch {
      return;
    }
    if (!r.available) {
      if (/nem do GitLab|não conhece o servidor/.test(r.reason || '')) return; // repositório local ou sem CI: não polui a tela
      box.hidden = false;
      return oneLine(linked(r.reason));
    }
    if (!r.runs.length) {
      box.hidden = false;
      return oneLine(
        `Nenhuma execução recente em ${r.repo} (branch ${r.branch}). Crie um workflow do GitHub Actions ou um .gitlab-ci.yml.`,
      );
    }
    box.hidden = false;
    box.className = 'card mb4';
    let openId = getOpen();
    const rows = r.runs.slice(0, 8).map(x => {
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
        h('h2', { class: 'm0' }, 'CI do repositório'),
        h('span', { class: 'muted' }, `${providerName(r.provider)} · ${r.repo} · ${r.branch}`),
        r.running > 0 && badge('running', r.running + ' em andamento'),
      ),
      rows,
      h(
        'p',
        { class: 'hint mt2 mb0' },
        'Somente leitura: é o CI da própria aplicação. A publicação continua sendo feita pela pipeline da Opsteira.',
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
