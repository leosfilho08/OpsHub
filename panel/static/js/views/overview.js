/* Visão geral: indicadores e um cartão por aplicação. */
import { act, api } from '../core/api.js';
import { spark } from '../core/charts.js';
import { h } from '../core/dom.js';
import { APP_STATE, LABEL, ago, hasUrl, sha7 } from '../core/format.js';
import { go } from '../core/router.js';
import { EXTRA, can, isClient, staff } from '../core/state.js';
import { badge, empty, head } from '../core/ui.js';

// "Grade de Bits": cada pipeline vira um quadrado (verde = sucesso, vermelho = falhou, azul = rodando); o mais recente fica à direita.
const bitGrid = (recent, appId, n = 8) => {
  const r = (recent || []).slice(-n),
    pad = n - r.length,
    cnt = {};
  r.forEach(d => {
    cnt[d.status] = (cnt[d.status] || 0) + 1;
  });
  const resumo = r.length
    ? Object.entries(cnt)
        .map(([k, v]) => v + ' ' + (LABEL[k] || k))
        .join(', ')
    : 'nenhum ainda';
  const grid = h(
    'span',
    { class: 'bits', 'aria-hidden': 'true' },
    Array.from({ length: pad }, () => h('i', {})),
    r.map(d =>
      h(
        'a',
        {
          href: `#/apps/${appId}/pipelines/${d.id}`,
          title: `#${d.id}: ${LABEL[d.status] || d.status}`,
          tabindex: '-1',
        },
        h('i', { class: d.status }),
      ),
    ),
  );
  return [grid, h('span', { class: 'sr-only' }, `Últimos ${n} pipelines: ${resumo}.`)];
};

async function viewOverview() {
  const onboarding = EXTRA.onboardingCard && !isClient() ? EXTRA.onboardingCard().catch(() => null) : null;
  const ov = await api('GET', '/api/overview');
  const d = ov.dora;
  const priority = a => APP_STATE[a.state][2];
  const edge = { down: 'attn', failed: 'attn', waiting: 'wait', running: 'busy', live: 'live', scheduled: 'live' };
  const apps = [...ov.apps].sort((x, y) => priority(x) - priority(y) || x.name.localeCompare(y.name));
  const cards = apps.map(a => {
    const s = a.sample,
      ld = a.last_deployment,
      busy = a.state === 'running' || a.state === 'waiting',
      isWeb = hasUrl(a),
      [stateClass, stateText] = APP_STATE[a.state];
    return h(
      'article',
      { class: 'card appc ' + (edge[a.state] || ''), 'aria-labelledby': 'app-' + a.id },
      h('div', { class: 'ah' }, h('b', {}, h('a', { href: '#/apps/' + a.id, id: 'app-' + a.id }, a.name)), badge(stateClass, stateText)),
      h(
        'div',
        { class: 'sub' },
        a.current
          ? [h('span', { class: 'mono' }, sha7(a.current.commit_sha)), ' · ', (a.current.commit_msg || 'sem mensagem').slice(0, 70)]
          : 'Ainda não publicada',
      ),
      h(
        'div',
        { class: 'hist' },
        bitGrid(a.recent, a.id),
        ld
          ? h(
              'span',
              {},
              h('span', { class: 'sr-only' }, 'Último pipeline: '),
              LABEL[ld.status] || ld.status,
              ' · ',
              ago(ld.finished_at || ld.started_at),
            )
          : h('span', {}, 'nenhum pipeline ainda'),
      ),
      a.current && s
        ? h(
            'div',
            { class: 'met' },
            h('span', {}, 'CPU ', h('b', {}, s.cpu.toFixed(1) + '%')),
            h('span', {}, 'Mem ', h('b', {}, Math.round(s.mem_mb) + ' MB')),
            isWeb && h('span', {}, 'Resposta ', h('b', {}, Math.round(s.latency_ms) + ' ms')),
            a.cpu_hour.length ? h('span', { class: 'right', 'aria-hidden': 'true' }, spark(a.cpu_hour, 'cpu', 'currentColor')) : '',
          )
        : '',
      h(
        'div',
        { class: 'acts' },
        a.state === 'waiting' &&
          h(
            'a',
            { class: 'btn sm pri', href: `#/apps/${a.id}/pipelines/${a.awaiting_approval[0]}` },
            can('admin') ? 'Revisar e aprovar' : 'Ver pipeline',
          ),
        can('dev') &&
          a.state !== 'waiting' &&
          h(
            'button',
            {
              class: 'btn sm' + (a.current ? '' : ' pri'),
              disabled: busy,
              onclick: () =>
                act(() => api('POST', `/api/apps/${a.id}/deploy`), 'Pipeline iniciado').then(
                  r => r && go(`#/apps/${a.id}/pipelines/${r.deployment}`),
                ),
            },
            busy ? 'Rodando…' : 'Deploy agora',
          ),
        !busy && ld && ld.status === 'failed' && h('a', { class: 'btn sm', href: `#/apps/${a.id}/pipelines/${ld.id}` }, 'Ver o erro'),
        a.current &&
          isWeb &&
          h(
            'a',
            { class: 'btn sm', href: a.domain_url || a.url, target: '_blank', rel: 'noopener' },
            'Abrir',
            h('span', { class: 'sr-only' }, ' (nova aba)'),
          ),
      ),
    );
  });
  const failing = apps.filter(a => a.state === 'down' || a.state === 'failed'),
    published = apps.filter(a => a.current && a.kind !== 'cron'),
    live = published.filter(a => a.sample && a.sample.healthy).length;
  const k = (v, l, cls, sub) =>
    h('div', { class: 'k' + (cls ? ' ' + cls : '') }, h('b', {}, v ?? '—'), h('span', {}, l), sub && h('small', {}, sub));
  const onb = await onboarding;
  const node = h(
    'div',
    {},
    head(
      'Visão geral',
      'O que está no ar, o que falhou e o que fazer agora',
      staff('dev') && h('a', { class: 'btn pri', href: '#/apps/new' }, '+ Nova aplicação'),
    ),
    onb,
    h(
      'section',
      { class: 'card kpis', 'aria-label': 'Indicadores da plataforma' },
      k(live + ' / ' + published.length, 'publicadas no ar', live && live === published.length ? 'ok' : ''),
      k(ov.running_pipelines, 'pipelines rodando'),
      k(d.deploys_30d, 'deploys em 30 dias', '', d.rollbacks_30d ? d.rollbacks_30d + ' rollback(s)' : 'nenhum rollback'),
      k(d.success_rate == null ? '—' : d.success_rate + '%', 'taxa de sucesso', d.success_rate != null && d.success_rate < 50 ? 'bad' : ''),
      k(d.avg_pipeline_s == null ? '—' : d.avg_pipeline_s + ' s', 'duração média do pipeline'),
      h(
        isClient() ? 'div' : 'a',
        { class: 'k', href: isClient() ? null : '#/databases', style: 'text-decoration:none' },
        h('b', {}, ov.databases),
        h('span', {}, 'bancos de dados'),
      ),
    ),
    failing.length
      ? h(
          'div',
          { class: 'attnbar', role: 'note' },
          h('b', {}, failing.length === 1 ? '1 aplicação precisa de atenção' : failing.length + ' aplicações precisam de atenção'),
          h('span', { class: 'muted' }, 'o primeiro pipeline falhou ou a app publicada não responde. Abra o cartão para ver a causa.'),
        )
      : null,
    h(
      'div',
      { class: 'sech' },
      h('h2', {}, 'Aplicações'),
      h('span', { class: 'n' }, ov.apps.length + ' no total'),
      h(
        'span',
        { class: 'r muted', style: 'font-size:12.5px' },
        h('span', { class: 'bits', 'aria-hidden': 'true' }, h('i', { class: 'success' })),
        ' sucesso ',
        h('span', { class: 'bits', 'aria-hidden': 'true' }, h('i', { class: 'failed' })),
        ' falhou ',
        h('span', { class: 'bits', 'aria-hidden': 'true' }, h('i', { class: 'running' })),
        ' rodando · últimos 8 pipelines',
      ),
    ),
    cards.length
      ? h('div', { class: 'grid g3' }, cards)
      : h(
          'div',
          { class: 'card' },
          empty(
            isClient()
              ? 'Nenhuma aplicação foi ligada ao seu cadastro ainda. Fale com a equipe que administra a plataforma.'
              : 'Nenhuma aplicação ainda. Clique em "+ Nova aplicação" para publicar a primeira a partir de um repositório Git.',
          ),
        ),
  );
  return { node, poll: true, every: ov.running_pipelines > 0 || apps.some(a => a.state === 'checking') ? 3000 : 20000 };
}

export { viewOverview };
