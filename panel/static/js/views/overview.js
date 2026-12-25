/* Visão geral: indicadores e um cartão por aplicação. */
import { act, api } from '../core/api.js';
import { h } from '../core/dom.js';
import { ago, APP_STATE, hasUrl, LABEL, pct, sha7 } from '../core/format.js';
import { go } from '../core/router.js';
import { EXTRA, can, isClient, orgCanCreate, staff } from '../core/state.js';
import { newAppLink } from './org/new-app.js';
import { dataTable } from '../core/table.js';
import { alertBox, badge, btn, empty, head, item, kpis, menu } from '../core/ui.js';

// Cada pipeline vira um quadrado (verde = sucesso, vermelho = falhou, azul = rodando); o mais recente fica à direita.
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

const startDeploy = a =>
  act(() => api('POST', `/api/apps/${a.id}/deploy`), 'Pipeline iniciado').then(r => r && go(`#/apps/${a.id}/pipelines/${r.deployment}`));

/** O próximo passo de uma aplicação: um botão à vista e o resto no menu. */
function appActions(a) {
  const ld = a.last_deployment,
    url = a.current && hasUrl(a) && (a.domain_url || a.url),
    busy = a.state === 'running' || a.state === 'waiting' || a.running_pipeline,
    failed = !busy && ld && ld.status === 'failed',
    deploy = can('dev') && (() => startDeploy(a));
  const main =
    a.state === 'waiting' && a.awaiting_approval && a.awaiting_approval.length
      ? h(
          'a',
          { class: 'btn sm pri', href: `#/apps/${a.id}/pipelines/${a.awaiting_approval[0]}` },
          can('admin') ? 'Revisar e aprovar' : 'Ver pipeline',
        )
      : busy
        ? ld && h('a', { class: 'btn sm', href: `#/apps/${a.id}/pipelines/${ld.id}` }, 'Acompanhar')
        : failed
          ? h('a', { class: 'btn sm', href: `#/apps/${a.id}/pipelines/${ld.id}` }, 'Ver o erro')
          : url
            ? h(
                'a',
                { class: 'btn sm', href: url, target: '_blank', rel: 'noopener' },
                'Abrir',
                h('span', { class: 'sr-only' }, ` ${a.name} (nova aba)`),
              )
            : deploy && !a.current && btn('Publicar', deploy, 'sm');
  return h(
    'div',
    { class: 'row' },
    main,
    menu(
      'Mais ações de ' + a.name,
      deploy && item('play', 'Deploy agora', deploy, { disabled: busy }),
      failed && url && item('external', 'Abrir aplicação', null, { href: url }),
      item('logs', 'Ver logs', null, { href: `#/apps/${a.id}/logs` }),
      item('history', 'Versões e rollback', null, { href: `#/apps/${a.id}/versions` }),
      item('activity', 'Métricas', null, { href: `#/apps/${a.id}/metrics` }),
    ),
  );
}

const priority = a => APP_STATE[a.state][2];
const metric = (label, value) => h('span', {}, label, ' ', h('b', {}, value));

const COLUMNS = [
  {
    name: 'Aplicação',
    sort: a => a.name,
    cell: a => [
      h('a', { href: '#/apps/' + a.id }, a.name),
      h(
        'div',
        { class: 'hint clip appmsg' },
        a.current
          ? [h('span', { class: 'mono' }, sha7(a.current.commit_sha)), ' ', a.current.commit_msg || 'sem mensagem']
          : 'Ainda não publicada',
      ),
    ],
  },
  { name: 'Situação', sort: priority, cell: a => badge(APP_STATE[a.state][0], APP_STATE[a.state][1]) },
  {
    name: 'Últimos pipelines',
    sort: a => (a.last_deployment ? a.last_deployment.finished_at || a.last_deployment.started_at || 0 : 0),
    cell: a => {
      const ld = a.last_deployment;
      return [
        bitGrid(a.recent, a.id),
        h(
          'div',
          { class: 'hint' },
          ld ? `${LABEL[ld.status] || ld.status}, ${ago(ld.finished_at || ld.started_at)}` : 'nenhum pipeline ainda',
        ),
      ];
    },
  },
  {
    name: 'Uso agora',
    cell: a =>
      a.current && a.sample
        ? h(
            'div',
            { class: 'usage' },
            metric('CPU', pct(a.sample.cpu)),
            metric('Mem', Math.round(a.sample.mem_mb) + ' MB'),
            hasUrl(a) && metric('Resposta', Math.round(a.sample.latency_ms) + ' ms'),
          )
        : h('span', { class: 'faint' }, '—'),
  },
  { name: '', cls: 'act', cell: appActions },
];

async function viewOverview() {
  const onboarding = EXTRA.onboardingCard && !isClient() ? EXTRA.onboardingCard().catch(() => null) : null;
  const ov = await api('GET', '/api/overview');
  const d = ov.dora,
    apps = [...ov.apps].sort((x, y) => priority(x) - priority(y) || x.name.localeCompare(y.name)),
    failing = apps.filter(a => a.state === 'down' || a.state === 'failed'),
    published = apps.filter(a => a.current && a.kind !== 'cron'),
    live = published.filter(a => a.sample && a.sample.healthy).length;
  const node = h(
    'div',
    {},
    head('Visão geral', 'O que está no ar, o que falhou e o que fazer agora', apps.length > 0 && newAppLink()),
    await onboarding,
    failing.length > 0 &&
      h(
        'div',
        { class: 'mb4' },
        alertBox(
          'bad',
          failing.length === 1 ? `${failing[0].name} precisa de atenção` : failing.length + ' aplicações precisam de atenção',
          'O último pipeline falhou ou a aplicação publicada não responde.',
          failing.length === 1 && h('a', { class: 'btn sm', href: '#/apps/' + failing[0].id }, 'Ver a causa'),
        ),
      ),
    kpis('Indicadores da plataforma', [
      [
        'Publicadas no ar',
        live + ' / ' + published.length,
        null,
        live && live === published.length ? 'ok' : live < published.length ? 'warn' : '',
      ],
      ['Pipelines rodando', ov.running_pipelines],
      [
        'Deploys em 30 dias',
        d.deploys_30d,
        d.rollbacks_30d ? d.rollbacks_30d + (d.rollbacks_30d === 1 ? ' rollback' : ' rollbacks') : 'nenhum rollback',
      ],
      [
        'Taxa de sucesso',
        d.success_rate == null ? null : d.success_rate + '%',
        null,
        d.success_rate != null && d.success_rate < 50 ? 'bad' : '',
      ],
      ['Duração média', d.avg_pipeline_s == null ? null : d.avg_pipeline_s + ' s'],
      ['Bancos de dados', ov.databases, null, '', isClient() ? null : '#/databases'],
    ]),
    dataTable({
      key: 'overview',
      title: 'Aplicações',
      rows: apps,
      columns: COLUMNS,
      search: a => a.name,
      placeholder: 'Buscar aplicação',
      none: isClient()
        ? orgCanCreate()
          ? empty(
              'Nenhuma aplicação ainda',
              'O guia leva do repositório até a aplicação no ar em quatro etapas.',
              h('a', { class: 'btn', href: '#/start' }, 'Abrir o guia'),
            )
          : empty('Nenhuma aplicação na sua organização', 'Fale com a equipe que administra a plataforma.')
        : empty(
            'Nenhuma aplicação ainda',
            'O guia leva do repositório até a aplicação no ar em quatro etapas.',
            staff('dev') && h('a', { class: 'btn', href: '#/start' }, 'Abrir o guia'),
          ),
    }),
  );
  return { node, poll: true, every: ov.running_pipelines > 0 || apps.some(a => a.state === 'checking') ? 3000 : 20000 };
}

export { COLUMNS, appActions, viewOverview };
