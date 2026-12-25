/* Página de uma aplicação: cabeçalho, estado e abas. */
import { act, api } from '../../core/api.js';
import { h } from '../../core/dom.js';
import { APP_STATE, hasUrl, sha7 } from '../../core/format.js';
import { go } from '../../core/router.js';
import { EXTRA, can, isClient, isManager, staff } from '../../core/state.js';
import { icon } from '../../core/icons.js';
import { alertBox, ask, btn, crumbs, ext, head, item, menuBtn, tabsNav } from '../../core/ui.js';
import { tabConfig } from './config.js';
import { tabDbs, tabEnv } from './env.js';
import { tabFlow } from './flow.js';
import { tabPipelines } from './pipelines.js';
import { tabLogs, tabMetrics } from './runtime.js';
import { testBanner } from './environments.js';
import { editOrigin } from './origin.js';
import { inTest, promote, publish, publishLabel, testFirst } from './publish.js';
import { tabVersions } from './versions.js';

// Abas de quem é de uma organização: acompanhar, publicar e editar as próprias variáveis; a configuração fica com a equipe
const CLIENT_TABS = ['pipelines', 'versions', 'services', 'logs', 'metrics', 'commits', 'env', 'jobs', 'environments'];

async function viewApp(parts) {
  const id = parts[1],
    tab = isClient() && !CLIENT_TABS.includes(parts[2]) ? 'pipelines' : parts[2] || 'pipelines';
  const a = await api('GET', '/api/apps/' + id),
    parent = inTest(a) ? await api('GET', '/api/apps/' + a.preview_of) : null;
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
    setup =
      isClient() || inTest(a)
        ? []
        : [['flow', 'Pipeline'], ...(a.preview_of ? [] : [['deploy', 'Tipo e estratégia']]), ['config', 'Geral']],
    envs = [['environments', 'Teste e produção'], ...(a.kind === 'web' && !isClient() ? [['previews', 'Prévias de Pull Request']] : [])];
  const dot = { live: 'ok', scheduled: 'ok', running: 'run', checking: 'run', waiting: 'wait', down: 'bad', failed: 'bad' }[a.state] || '';
  const phrase =
    { live: 'no ar e saudável', down: hasUrl(a) ? 'sem resposta no health check' : 'o processo parou' }[a.state] || APP_STATE[a.state][1];
  const url = a.current && hasUrl(a) && (a.domain_url || a.url);
  const waitingTest = tab !== 'environments' && a.test_env && a.test_env.waiting; // na aba Ambientes o botão já está no cartão da produção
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
      parent
        ? h('a', { href: `#/apps/${parent.id}/environments` }, 'ambiente de teste de ' + parent.name)
        : a.preview_of && h('a', { href: '#/apps/' + a.preview_of }, 'preview do PR #' + a.pr_number),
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
      staff('admin') &&
        testFirst(a) &&
        item('play', 'Publicar direto na produção', async () => {
          if (await ask(`Publicar ${a.name} na produção sem passar pelo teste?`, { ok: 'Publicar direto' }))
            publish(a, a.id, { direct: true });
        }),
      !isClient() && !parent && item('settings', 'Configurar', null, { href: `#/apps/${id}/config` }),
    ),
    url && h('a', { class: 'btn', href: url, target: '_blank', rel: 'noopener' }, icon('external'), 'Abrir'),
    can('dev') && btn(publishLabel(a), () => publish(a), waitingTest ? '' : 'pri', { disabled: a.running_pipeline && !testFirst(a) }),
    can('dev') &&
      waitingTest &&
      btn('Promover', () => promote(a.id), 'pri', {
        disabled: a.running_pipeline,
        title: 'Levar para a produção a versão que está no teste',
      }),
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
    inside = list => list.some(([k]) => k === tab),
    group = [setup, envs].find(inside),
    inSetup = group === setup;
  const nav = [
    tabsNav(
      'Seções da aplicação',
      [...watch.map(link), ...(setup.length ? [null, [`#/apps/${id}/${inSetup ? tab : 'config'}`, 'Configurar']] : [])],
      `#/apps/${id}/${group === envs ? 'environments' : tab}`,
    ),
    group &&
      group.length > 1 &&
      h(
        'nav',
        { class: 'seg mb4', 'aria-label': inSetup ? 'Configurações da aplicação' : 'Ambientes da aplicação' },
        group.map(([k, l]) =>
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
    node: h('div', {}, crumbs(['#/apps', 'Aplicações'], [null, a.name]), header, waiting, parent && testBanner(a, parent), nav, body.node),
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
