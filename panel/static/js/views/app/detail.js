/* Página de uma aplicação: cabeçalho, estado e a aba escolhida (a lista delas está em sections.js). */
import { act, api } from '../../core/api.js';
import { h } from '../../core/dom.js';
import { APP_STATE, hasUrl, sha7 } from '../../core/format.js';
import { go } from '../../core/router.js';
import { EXTRA, can, isClient, isManager, staff } from '../../core/state.js';
import { icon } from '../../core/icons.js';
import { alertBox, ask, btn, crumbs, ext, head, item, menuBtn } from '../../core/ui.js';
import { tabConfig } from './config.js';
import { tabDbs, tabEnv } from './env.js';
import { tabFlow } from './flow.js';
import { tabPipelines } from './pipelines.js';
import { tabLogs, tabMetrics } from './runtime.js';
import { duplicateApp, editTags, tagList } from './duplicate.js';
import { testBanner } from './environments.js';
import { editOrigin } from './origin.js';
import { inTest, promote, publish, publishLabel, queueNotice, testFirst } from './publish.js';
import { hasTerminal, pickTab, sectionsNav } from './sections.js';
import { tabSummary } from './summary.js';
import { tabTests } from './tests.js';
import { tabVersions } from './versions.js';

async function viewApp(parts) {
  const id = parts[1],
    a = await api('GET', '/api/apps/' + id),
    tab = pickTab(a, parts[2]),
    parent = inTest(a) ? await api('GET', '/api/apps/' + a.preview_of) : null;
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
      tagList(a.tags),
    ),
    menuBtn(
      'Ações',
      // no celular só a ação principal fica fora do menu
      url && item('external', 'Abrir a aplicação', null, { href: url, cls: 'phone-only' }),
      can('dev') &&
        waitingTest &&
        item('play', publishLabel(a), () => publish(a), { disabled: a.running_pipeline && !testFirst(a), cls: 'phone-only' }),
      can('dev') &&
        a.kind !== 'cron' &&
        item('refresh', 'Reiniciar', () => act(() => api('POST', `/api/apps/${id}/restart`), 'Container reiniciado'), {
          disabled: a.running_pipeline || !a.current,
        }),
      can('dev') && a.current && item('undo', 'Voltar uma versão', null, { href: `#/apps/${id}/versions` }),
      /^https?:/.test(a.repo_url) && item('branch', 'Abrir o repositório', null, { href: a.repo_url.replace(/\.git$/, '') }),
      isManager() && !a.preview_of && item('edit', 'Repositório e porta', () => editOrigin(a)),
      staff('dev') && !a.preview_of && item('copy', 'Duplicar', () => duplicateApp(a)),
      staff('dev') && !a.preview_of && item('tag', 'Etiquetas', () => editTags(a)),
      staff('admin') &&
        testFirst(a) &&
        item('play', 'Publicar direto na produção', async () => {
          if (await ask(`Publicar ${a.name} na produção sem passar pelo teste?`, { ok: 'Publicar direto' }))
            publish(a, a.id, { direct: true });
        }),
      hasTerminal(a) && item('terminal', 'Terminal', null, { href: `#/apps/${id}/terminal` }),
      !isClient() && !parent && item('settings', 'Configurar', null, { href: `#/apps/${id}/config` }),
    ),
    url && h('a', { class: 'btn desk-only', href: url, target: '_blank', rel: 'noopener' }, icon('external'), 'Abrir'),
    can('dev') &&
      btn(publishLabel(a), () => publish(a), waitingTest ? 'desk-only' : 'pri', { disabled: a.running_pipeline && !testFirst(a) }),
    can('dev') &&
      waitingTest &&
      btn('Promover para a produção', () => promote(a.id), 'pri', {
        disabled: a.running_pipeline,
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
  const show = {
    summary: tabSummary,
    pipelines: tabPipelines,
    versions: tabVersions,
    tests: tabTests,
    flow: tabFlow,
    metrics: tabMetrics,
    env: tabEnv,
    dbs: tabDbs,
    logs: tabLogs,
    config: tabConfig,
    ...EXTRA.handlers,
  }[tab];
  const body = await show(a, parts);
  return {
    node: h(
      'div',
      {},
      crumbs(['#/apps', 'Aplicações'], [null, a.name]),
      header,
      waiting,
      queueNotice(a) && h('div', { class: 'mb4' }, queueNotice(a)),
      parent && testBanner(a, parent),
      sectionsNav(a, tab),
      body.node,
    ),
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
