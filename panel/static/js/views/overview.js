/* Visão geral: resumo em números, o que precisa da pessoa, as aplicações e a atividade recente. */
import { api } from '../core/api.js';
import { h } from '../core/dom.js';
import { ago, APP_STATE, hasUrl, LABEL, outcome, pct, sha7, warned } from '../core/format.js';
import { EXTRA, can, isClient, orgCanCreate, staff } from '../core/state.js';
import { newAppLink } from './org/new-app.js';
import { dataTable } from '../core/table.js';
import { badge, btn, divider, empty, head, item, menu } from '../core/ui.js';
import { publish } from './app/publish.js';
import { duplicateApp, editTags } from './app/duplicate.js';
import { removeApp } from './app/remove.js';
import { servicesTable } from './catalog/on-air.js';
import { activity, numbers, pendingItems, pendingList, RESULT } from './overview/parts.js';

const resultText = d => (warned(d) ? 'deu certo, com avisos' : RESULT[d.status] || LABEL[d.status]);

// Cada pipeline vira um quadrado (verde = sucesso, vermelho = falhou, azul = rodando); o mais recente fica à direita.
const bitGrid = (recent, appId, n = 8) => {
  const r = (recent || []).slice(-n),
    pad = n - r.length,
    cnt = {};
  r.forEach(d => {
    const text = resultText(d);
    cnt[text] = (cnt[text] || 0) + 1;
  });
  const resumo = r.length
    ? Object.entries(cnt)
        .map(([k, v]) => `${v} ${k}`)
        .join(', ')
    : 'nenhuma ainda';
  const grid = h(
    'span',
    { class: 'bits', 'aria-hidden': 'true' },
    Array.from({ length: pad }, () => h('i', {})),
    r.map(d =>
      h(
        'a',
        {
          href: `#/apps/${appId}/pipelines/${d.id}`,
          title: `#${d.id}: ${resultText(d)}`,
          tabindex: '-1',
        },
        h('i', { class: outcome(d) }),
      ),
    ),
  );
  return [grid, h('span', { class: 'sr-only' }, `Últimas publicações: ${resumo}.`)];
};

/** O próximo passo de uma aplicação: um botão à vista e o resto no menu. menuOnly: o botão já está em outro lugar da tela. */
function appActions(a, menuOnly = false) {
  const ld = a.last_deployment,
    url = a.current && hasUrl(a) && (a.domain_url || a.url),
    busy = a.state === 'running' || a.state === 'waiting' || a.running_pipeline,
    failed = !busy && ld && ld.status === 'failed',
    deploy = can('dev') && (() => publish(a));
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
    !menuOnly && main,
    menu(
      'Mais ações de ' + a.name,
      deploy && item('play', 'Deploy agora', deploy, { disabled: busy }),
      failed && url && item('external', 'Abrir aplicação', null, { href: url }),
      item('logs', 'Ver logs', null, { href: `#/apps/${a.id}/logs` }),
      item('history', 'Versões e rollback', null, { href: `#/apps/${a.id}/versions` }),
      item('activity', 'Métricas', null, { href: `#/apps/${a.id}/metrics` }),
      staff('dev') && !a.preview_of && item('copy', 'Duplicar', () => duplicateApp(a)),
      staff('dev') && !a.preview_of && item('tag', 'Etiquetas', () => editTags(a)),
      can('admin') && divider(),
      can('admin') && item('trash', 'Excluir aplicação', () => removeApp(a), { danger: true, disabled: a.running_pipeline }),
    ),
  );
}

// quem está no ar primeiro; o que falhou já aparece em "Precisa de você"
const ORDER = ['live', 'scheduled', 'checking', 'running', 'waiting', 'down', 'failed', 'new'];
const byState = a => ORDER.indexOf(a.state);
const metric = (label, value) => h('span', {}, label, ' ', h('b', {}, value));

const columns = pending => [
  {
    name: 'Aplicação',
    sort: a => a.name,
    cell: a => [
      h('a', { href: '#/apps/' + a.id }, a.name),
      h(
        'div',
        { class: 'hint clip appmsg' },
        a.current
          ? ['Versão ', h('span', { class: 'mono' }, sha7(a.current.commit_sha)), ' ', a.current.commit_msg || '']
          : 'Ainda não publicada',
      ),
    ],
  },
  { name: 'Situação', brief: true, sort: byState, cell: a => badge(APP_STATE[a.state][0], APP_STATE[a.state][1]) },
  {
    name: 'Últimas publicações',
    sort: a => (a.last_deployment ? a.last_deployment.finished_at || a.last_deployment.started_at || 0 : 0),
    cell: a => {
      const ld = a.last_deployment;
      return ld
        ? [bitGrid(a.recent, a.id), h('div', { class: 'hint' }, `${resultText(ld)}, ${ago(ld.finished_at || ld.started_at)}`)]
        : h('span', { class: 'faint' }, 'nenhuma');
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
            metric('Memória', Math.round(a.sample.mem_mb) + ' MB'),
            hasUrl(a) && metric('Resposta', Math.round(a.sample.latency_ms) + ' ms'),
          )
        : h('span', { class: 'faint' }, '—'),
  },
  { name: '', cls: 'act', cell: a => appActions(a, pending.has(a.id)) },
];

const legend = () =>
  h(
    'p',
    { class: 'hint legend' },
    'Cada quadrado é uma publicação, e a mais recente fica à direita:',
    [
      ['success', 'deu certo'],
      ['warning', 'deu certo, com avisos'],
      ['failed', 'falhou'],
      ['running', 'em andamento'],
      ['waiting', 'espera aprovação'],
    ].map(([k, t]) => h('span', {}, h('span', { class: 'bits', 'aria-hidden': 'true' }, h('i', { class: k })), t)),
  );

const nothingYet = () =>
  isClient() && !orgCanCreate()
    ? empty('Nenhuma aplicação na sua organização', 'Fale com a equipe que administra a plataforma.')
    : empty(
        'Nenhuma aplicação ainda',
        'O guia leva do repositório até a aplicação no ar em quatro etapas.',
        (isClient() || staff('dev')) && h('a', { class: 'btn', href: '#/start' }, 'Abrir o guia'),
      );

async function viewOverview() {
  const onboarding = EXTRA.onboardingCard && !isClient() ? EXTRA.onboardingCard().catch(() => null) : null;
  const ov = await api('GET', '/api/overview');
  const apps = [...ov.apps].sort((x, y) => byState(x) - byState(y) || x.name.localeCompare(y.name)),
    todo = pendingItems(apps, ov.services),
    pending = new Set(todo.map(t => t.app && t.app.id)),
    services = servicesTable(ov.services, 'overview-services');
  const table = dataTable({
    key: 'overview',
    title: 'Aplicações',
    rows: apps,
    brief: a => [a.id, a.name],
    columns: columns(pending),
    search: a => a.name,
    placeholder: 'Buscar aplicação',
    none: nothingYet(),
  });
  const node = h(
    'div',
    { class: 'ov' },
    head('Visão geral', 'Como estão as aplicações e o que precisa de você agora', apps.length > 0 && newAppLink()),
    (apps.length > 0 || services) && pendingList(todo),
    await onboarding,
    (apps.length > 0 || services) && numbers(ov, apps, todo),
    apps.length > 0
      ? h(
          'div',
          { class: 'ov-main' },
          h('div', {}, table, legend(), services && h('div', { class: 'mt5' }, services)),
          activity(ov.activity),
        )
      : [table, services],
  );
  return { node, poll: true, every: ov.running_pipelines > 0 || apps.some(a => a.state === 'checking') ? 3000 : 20000 };
}

export { appActions, viewOverview };
