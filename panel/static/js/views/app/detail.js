/* Página de uma aplicação: cabeçalho, estado e abas. */
import { act, api } from '../../core/api.js';
import { h } from '../../core/dom.js';
import { APP_STATE, hasUrl, sha7 } from '../../core/format.js';
import { go } from '../../core/router.js';
import { EXTRA, can, isClient } from '../../core/state.js';
import { ask, head } from '../../core/ui.js';
import { tabConfig } from './config.js';
import { tabDbs, tabEnv } from './env.js';
import { tabFlow } from './flow.js';
import { tabPipelines } from './pipelines.js';
import { tabLogs, tabMetrics } from './runtime.js';
import { tabVersions } from './versions.js';

// Abas de quem é de um cliente: acompanhar, publicar e editar as próprias variáveis; a configuração fica com a equipe
const CLIENT_TABS = ['pipelines', 'versions', 'services', 'logs', 'metrics', 'commits', 'env', 'jobs'];

async function viewApp(parts) {
  const id = parts[1],
    tab = isClient() && !CLIENT_TABS.includes(parts[2]) ? 'pipelines' : parts[2] || 'pipelines';
  const a = await api('GET', '/api/apps/' + id);
  // abas em dois grupos: acompanhar (pipelines, versões, logs, métricas, histórico) e configurar (variáveis, bancos, pipeline, configuração...)
  const tabs = [
    ['pipelines', 'Pipelines'],
    ['versions', 'Versões e rollback'],
    ...(a.kind === 'compose' ? [['services', 'Serviços']] : []),
    ['logs', 'Logs'],
    ['metrics', 'Métricas'],
    ['commits', 'Histórico'],
    ['env', 'Variáveis'],
    ['dbs', 'Bancos'],
    ['flow', 'Configurar pipeline'],
    ['config', 'Configuração'],
    ...EXTRA.tabs(a),
  ].filter(([key]) => !isClient() || CLIENT_TABS.includes(key));
  const dot = { live: 'ok', scheduled: 'ok', running: 'run', checking: 'run', waiting: 'wait', down: 'bad', failed: 'bad' }[a.state] || '';
  const phrase =
    { live: 'no ar e saudável', down: hasUrl(a) ? 'sem resposta no health check' : 'o processo parou' }[a.state] || APP_STATE[a.state][1];
  const header = head(
    a.name,
    [
      a.repo_url,
      ' · branch ',
      a.branch,
      a.preview_of && [' · ', h('a', { href: '#/apps/' + a.preview_of }, 'preview do PR #' + a.pr_number)],
    ],
    a.current &&
      hasUrl(a) &&
      (a.domain_url || a.url) &&
      h('a', { class: 'btn', href: a.domain_url || a.url, target: '_blank', rel: 'noopener' }, 'Abrir aplicação'),
    can('dev') &&
      a.kind !== 'cron' &&
      h(
        'button',
        {
          class: 'btn',
          disabled: a.running_pipeline || !a.current,
          onclick: () => act(() => api('POST', `/api/apps/${id}/restart`), 'Container reiniciado'),
        },
        'Reiniciar',
      ),
    can('dev') &&
      h(
        'button',
        {
          class: 'btn pri',
          disabled: a.running_pipeline,
          onclick: () =>
            act(() => api('POST', `/api/apps/${id}/deploy`), 'Pipeline iniciado').then(
              r => r && go(`#/apps/${id}/pipelines/${r.deployment}`),
            ),
        },
        'Deploy agora',
      ),
  );
  const status = h(
    'div',
    { class: 'row', style: 'margin:-8px 0 8px' },
    h('span', { class: 'dot ' + dot }),
    phrase,
    a.current && [' · versão ', h('b', { class: 'mono' }, sha7(a.current.commit_sha))],
    a.replicas > 1 && [' · ', h('b', {}, (a.sample && a.sample.total ? a.sample.up : '?') + '/' + a.replicas), ' réplicas saudáveis'],
    a.compose_services.length > 0 && [' · ', h('a', { href: `#/apps/${id}/services` }, a.compose_services.length + ' serviços')],
    a.domain_url && [' · ', h('a', { href: a.domain_url, target: '_blank', rel: 'noopener' }, a.domain)],
  );
  const waiting =
    a.awaiting_approval && a.awaiting_approval.length
      ? h(
          'div',
          { class: 'card', style: 'margin-bottom:12px' },
          h('b', {}, '⏸ Deploy aguardando aprovação'),
          ' — ',
          h('a', { href: `#/apps/${id}/pipelines/${a.awaiting_approval[0]}` }, 'abrir pipeline #' + a.awaiting_approval[0]),
          can('admin') ? ' para aprovar ou rejeitar.' : ' (somente um administrador pode aprovar).',
        )
      : null;
  const nav = h(
    'div',
    { class: 'tabs' },
    tabs.map(([k, l]) => h('a', { href: `#/apps/${id}/${k}`, class: k === tab ? 'on' : '' }, l)),
  );
  const T =
    {
      pipelines: tabPipelines,
      versions: tabVersions,
      flow: tabFlow,
      metrics: tabMetrics,
      env: tabEnv,
      dbs: tabDbs,
      logs: tabLogs,
      config: tabConfig,
      ...EXTRA.handlers,
    }[tab] || tabPipelines;
  const body = await T(a, parts);
  return {
    node: h('div', {}, header, status, waiting, nav, body.node),
    poll: body.live ? false : body.poll || a.running_pipeline || !!waiting,
    every: body.every,
  };
}

async function doRollback(appId, depId, label) {
  if (!(await ask(depId ? `Voltar a aplicação para a versão ${label}?` : 'Voltar para a versão anterior que funcionou?'))) return;
  act(() => api('POST', `/api/apps/${appId}/rollback`, depId ? { deployment_id: depId } : {}), 'Rollback iniciado').then(
    r => r && go(`#/apps/${appId}/pipelines/${r.deployment}`),
  );
}

export { doRollback, viewApp };
