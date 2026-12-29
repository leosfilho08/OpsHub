/* Página de uma aplicação: cabeçalho, estado e a aba escolhida (a lista delas está em sections.js). */
import { act, api } from '../../core/api';
import { h } from '../../core/dom';
import { APP_STATE, ago, when, hasUrl, sha7 } from '../../core/format';
import { go, render } from '../../core/router';
import { EXTRA, can, isClient, isManager, staff } from '../../core/state';
import { icon } from '../../core/icons';
import { alertBox, ask, btn, crumbs, ext, head, item, menuBtn } from '../../core/ui';
import { tabConfig } from './config';
import { tabDbs, tabEnv } from './env';
import { tabFlow } from './flow';
import { tabPipelines } from './pipelines';
import { tabLogs, tabMetrics } from './runtime';
import { duplicateApp, editTags, tagList } from './duplicate';
import { testBanner } from './environments';
import { editLogo } from './logo';
import { editOrigin } from './origin';
import { inTest, promote, publish, publishLabel, queueNotice, testFirst } from './publish';
import { hasTerminal, pickTab, sectionsNav } from './sections';
import { tabSummary } from './summary';
import { tabTests } from './tests';
import { tabVersions } from './versions';

/** Publicação mexendo nos containers agora. Parada à espera de aprovação, ela não atrapalha. */
const working = a => a.running_pipeline && !(a.awaiting_approval && a.awaiting_approval.length);

async function restart(a) {
  if (await act(() => api('POST', `/api/apps/${a.id}/restart`), 'Aplicação reiniciada')) render();
}

async function start(a) {
  if (await act(() => api('POST', `/api/apps/${a.id}/start`), 'Aplicação ligada')) render();
}

async function stop(a) {
  const what =
    a.kind === 'cron'
      ? 'Ela deixa de rodar nos horários marcados.'
      : 'Ninguém consegue abrir enquanto ela estiver parada, e commits novos não publicam.';
  if (!(await ask(`Parar ${a.name}? ${what} Nada é apagado, e o painel não trata como queda.`, { ok: 'Parar' }))) return;
  if (await act(() => api('POST', `/api/apps/${a.id}/stop`), 'Aplicação parada')) render();
}

async function reopen(a) {
  if (await act(() => api('PUT', `/api/apps/${a.id}/maintenance`, { on: false }), 'O site voltou')) render();
}

// abas que já têm o próprio botão principal
const OWN_ACTION = ['services', 'tests', 'flow', 'env', 'dbs', 'environments', 'terminal', 'config'];

/** O que está diferente do normal e se resolve com um clique: parada de propósito ou variável salva que ainda não vale. */
function runningNotice(a) {
  const button = (label, run) => can('dev') && btn(label, run, 'sm', { disabled: working(a) });
  if (a.stopped_at)
    return alertBox(
      'info',
      'Parada de propósito',
      `Parou ${ago(a.stopped_at)}. Os dados e as variáveis continuam guardados.`,
      button('Ligar', () => start(a)),
    );
  if (a.maintenance_at)
    return alertBox(
      'warn',
      'Em manutenção',
      `Quem abre o endereço vê o aviso desde ${when(a.maintenance_at)}.`,
      can('dev') && btn('Tirar da manutenção', () => reopen(a), 'sm'),
    );
  const names = a.env_waiting || [];
  if (!names.length) return null;
  const shown = names.slice(0, 4).join(', ') + (names.length > 4 ? ` e mais ${names.length - 4}` : '');
  return alertBox(
    'warn',
    names.length === 1 ? 'Uma variável mudou e ainda não vale' : `${names.length} variáveis mudaram e ainda não valem`,
    `${shown}. A aplicação recebe as variáveis quando liga.`,
    button('Reiniciar', () => restart(a)),
  );
}

async function viewApp(parts) {
  const id = parts[1],
    a = await api('GET', '/api/apps/' + id),
    tab = pickTab(a, parts[2]),
    parent = inTest(a) ? await api('GET', '/api/apps/' + a.preview_of) : null;
  const dot = { live: 'ok', scheduled: 'ok', running: 'run', checking: 'run', waiting: 'wait', down: 'bad', failed: 'bad' }[a.state] || '';
  const phrase =
    { live: 'no ar e saudável', down: hasUrl(a) ? 'não responde à verificação de saúde' : 'o processo parou' }[a.state] ||
    APP_STATE[a.state][1];
  const url = a.current && hasUrl(a) && (a.domain_url || a.url);
  const waitingTest = tab !== 'environments' && a.test_env && a.test_env.waiting; // na aba Ambientes o botão já está no cartão da produção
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
  // um só botão azul: o da aba que tem ação própria, o da aprovação que espera ou, sem nenhum dos dois, o do alto da página
  const pending = a.awaiting_approval && a.awaiting_approval[0],
    own = OWN_ACTION.includes(tab) || body.own,
    main = own || pending ? '' : 'pri';
  const header = head(
    a.name,
    h(
      'span',
      { class: 'facts' },
      h('span', {}, h('span', { class: 'dot ' + dot }), ' ', phrase),
      a.current && h('span', {}, 'versão ', h('span', { class: 'mono' }, sha7(a.current.commit_sha))),
      a.replicas > 1 &&
        !a.stopped_at &&
        h('span', {}, (a.sample && a.sample.total ? a.sample.up : '?') + '/' + a.replicas + ' réplicas saudáveis'),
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
        !a.stopped_at &&
        item('refresh', 'Reiniciar', () => restart(a), { disabled: working(a) || !a.current }),
      can('dev') &&
        a.current &&
        (a.stopped_at
          ? item('play', 'Ligar', () => start(a), { disabled: working(a) })
          : item('power', 'Parar', () => stop(a), { disabled: working(a) })),
      can('dev') && a.current && item('undo', 'Voltar uma versão', null, { href: `#/apps/${id}/versions` }),
      /^https?:/.test(a.repo_url) && item('branch', 'Abrir o repositório', null, { href: a.repo_url.replace(/\.git$/, '') }),
      isManager() && !a.preview_of && item('edit', 'Repositório e porta', () => editOrigin(a)),
      staff('dev') && !a.preview_of && item('copy', 'Duplicar', () => duplicateApp(a)),
      staff('dev') && !a.preview_of && item('tag', 'Etiquetas', () => editTags(a)),
      can('dev') && !a.preview_of && item('image', 'Trocar imagem', () => editLogo(a)),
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
      btn(publishLabel(a), () => publish(a), waitingTest ? 'desk-only' : main, { disabled: a.running_pipeline && !testFirst(a) }),
    can('dev') &&
      waitingTest &&
      btn('Promover para a produção', () => promote(a.id), main, {
        disabled: a.running_pipeline,
      }),
  );
  const waiting =
    pending && String(pending) !== parts[3]
      ? h(
          'div',
          { class: 'mb4' },
          alertBox(
            'warn',
            'Publicação aguardando aprovação',
            can('admin') ? 'Testes e segurança passaram. Revise para publicar.' : 'Somente um administrador pode aprovar.',
            h(
              'a',
              {
                class: 'btn sm' + (can('admin') && !own ? ' pri' : ''),
                href: `#/apps/${id}/pipelines/${pending}`,
              },
              'Abrir a publicação #' + pending,
            ),
          ),
        )
      : null;
  return {
    node: h(
      'div',
      {},
      crumbs(['#/apps', 'Aplicações'], [null, a.name]),
      header,
      waiting,
      runningNotice(a) && h('div', { class: 'mb4' }, runningNotice(a)),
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
  act(() => api('POST', `/api/apps/${appId}/rollback`, depId ? { deployment_id: depId } : {}), 'Voltando de versão').then(
    r => r && go(`#/apps/${appId}/pipelines/${r.deployment}`),
  );
}

export { doRollback, viewApp };
