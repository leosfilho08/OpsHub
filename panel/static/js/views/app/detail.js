/* Página de uma aplicação: cabeçalho, estado e abas. */
import { act, api } from '../../core/api.js';
import { h } from '../../core/dom.js';
import { APP_STATE, hasUrl, sha7 } from '../../core/format.js';
import { go } from '../../core/router.js';
import { EXTRA, can, isClient, isManager } from '../../core/state.js';
import { icon } from '../../core/icons.js';
import { alertBox, ask, btn, crumbs, ext, head, item, menuBtn, tabsNav } from '../../core/ui.js';
import { tabConfig } from './config.js';
import { tabDbs, tabEnv } from './env.js';
import { tabFlow } from './flow.js';
import { tabPipelines } from './pipelines.js';
import { tabLogs, tabMetrics } from './runtime.js';
import { editOrigin } from './origin.js';
import { tabVersions } from './versions.js';

// Abas de quem é de uma organização: acompanhar, publicar e editar as próprias variáveis; a configuração fica com a equipe
const CLIENT_TABS = ['pipelines', 'versions', 'services', 'logs', 'metrics', 'commits', 'env', 'jobs'];

async function viewApp(parts) {
  const id = parts[1],
    tab = isClient() && !CLIENT_TABS.includes(parts[2]) ? 'pipelines' : parts[2] || 'pipelines';
  const a = await api('GET', '/api/apps/' + id);
  // acompanhar fica nas abas; o que se ajusta de vez em quando fica junto em "Configurar", com os mesmos endereços de sempre
  const watch = [
      ['pipelines', 'Pipelines'],
      ['versions', 'Versões'],
      ...(a.kind === 'compose' ? [['services', 'Serviços']] : []),
      ...(a.kind === 'cron' ? [['jobs', 'Execuções']] : []),
      ['logs', 'Logs'],
      ['metrics', 'Métricas'],
      ['commits', 'Histórico'],
      ['env', 'Variáveis'],
      ['dbs', 'Bancos'],
      ...EXTRA.tabs(a),
    ].filter(([key]) => !isClient() || CLIENT_TABS.includes(key)),
    setup = isClient() ? [] : [['flow', 'Pipeline'], ...(a.preview_of ? [] : [['deploy', 'Tipo e estratégia']]), ['config', 'Geral']];
  const dot = { live: 'ok', scheduled: 'ok', running: 'run', checking: 'run', waiting: 'wait', down: 'bad', failed: 'bad' }[a.state] || '';
  const phrase =
    { live: 'no ar e saudável', down: hasUrl(a) ? 'sem resposta no health check' : 'o processo parou' }[a.state] || APP_STATE[a.state][1];
  const url = a.current && hasUrl(a) && (a.domain_url || a.url);
  const header = head(
    a.name,
    h(
      'span',
      { class: 'facts' },
      h('span', {}, h('span', { class: 'dot ' + dot }), ' ', phrase),
      a.current && h('span', {}, 'versão ', h('span', { class: 'mono' }, sha7(a.current.commit_sha))),
      a.replicas > 1 && h('span', {}, (a.sample && a.sample.total ? a.sample.up : '?') + '/' + a.replicas + ' réplicas saudáveis'),
      a.compose_services.length > 0 && h('a', { href: `#/apps/${id}/services` }, a.compose_services.length + ' serviços'),
      h('span', { class: 'mark', title: a.repo_url }, icon('branch'), h('span', {}, a.branch)),
      a.preview_of && h('a', { href: '#/apps/' + a.preview_of }, 'preview do PR #' + a.pr_number),
      a.domain_url && ext(a.domain_url, a.domain),
    ),
    menuBtn(
      'Ações',
      can('dev') &&
        a.kind !== 'cron' &&
        item('refresh', 'Reiniciar', () => act(() => api('POST', `/api/apps/${id}/restart`), 'Container reiniciado'), {
          disabled: a.running_pipeline || !a.current,
        }),
      can('dev') && a.current && item('undo', 'Voltar uma versão', null, { href: `#/apps/${id}/versions` }),
      /^https?:/.test(a.repo_url) && item('branch', 'Abrir o repositório', null, { href: a.repo_url.replace(/\.git$/, '') }),
      isManager() && !a.preview_of && item('edit', 'Repositório e porta', () => editOrigin(a)),
      !isClient() && item('settings', 'Configurar', null, { href: `#/apps/${id}/config` }),
    ),
    url && h('a', { class: 'btn', href: url, target: '_blank', rel: 'noopener' }, icon('external'), 'Abrir'),
    can('dev') &&
      btn(
        'Deploy agora',
        () =>
          act(() => api('POST', `/api/apps/${id}/deploy`), 'Pipeline iniciado').then(
            r => r && go(`#/apps/${id}/pipelines/${r.deployment}`),
          ),
        'pri',
        { disabled: a.running_pipeline },
      ),
  );
  const pending = a.awaiting_approval && a.awaiting_approval[0];
  const waiting =
    pending && String(pending) !== parts[3]
      ? h(
          'div',
          { class: 'mb4' },
          alertBox(
            'warn',
            'Deploy aguardando aprovação',
            can('admin') ? 'Testes e segurança passaram. Revise para publicar.' : 'Somente um administrador pode aprovar.',
            h('a', { class: 'btn sm', href: `#/apps/${id}/pipelines/${pending}` }, 'Abrir pipeline #' + pending),
          ),
        )
      : null;
  const link = ([k, l]) => [`#/apps/${id}/${k}`, l],
    inSetup = setup.some(([k]) => k === tab);
  const nav = [
    tabsNav(
      'Seções da aplicação',
      [...watch.map(link), ...(setup.length ? [null, [`#/apps/${id}/${inSetup ? tab : 'config'}`, 'Configurar']] : [])],
      `#/apps/${id}/${tab}`,
    ),
    inSetup &&
      h(
        'nav',
        { class: 'seg mb4', 'aria-label': 'Configurações da aplicação' },
        setup.map(([k, l]) =>
          h('a', { href: `#/apps/${id}/${k}`, class: k === tab ? 'on' : '', 'aria-current': k === tab ? 'page' : null }, l),
        ),
      ),
  ];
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
    node: h('div', {}, crumbs(['#/apps', 'Aplicações'], [null, a.name]), header, waiting, nav, body.node),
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
