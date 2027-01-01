/* Aba Pipelines: histórico, as duas pipelines do commit (Opsteira e GitHub ou GitLab) e acompanhamento ao vivo. */
import { icon } from '../../core/icons';
import { act, api } from '../../core/api';
import { h } from '../../core/dom';
import { LABEL, ago, dur, outcomeText, sha7 } from '../../core/format';
import { go, keep, render } from '../../core/router';
import { EXTRA, can } from '../../core/state';
import { dataTable } from '../../core/table';
import { alertBox, badge, btn, chainMenu, empty, item, menu, resultBadge } from '../../core/ui';
import { doRollback } from './detail';
import { diagnosisBox } from './diagnosis';
import { needBox } from './fix';
import { idleTests } from './idle-tests';
import { inTest } from './publish';
import { providerFlow } from './provider-flow';
import { cancelDeploy, slowBox } from './slow';
import { sourceIcon, stageFlow } from './stage-flow';
import { stagePanel } from './stage-panel';

const origin = d =>
  d.trigger === 'rollback'
    ? 'volta de versão' + (d.rollback_of ? ' para #' + d.rollback_of : '')
    : {
        scale: 'escala',
        check: 'validação, sem publicar',
        manual: 'manual',
        webhook: 'commit (webhook)',
        poll: 'commit',
        promote: 'promovido do teste',
      }[d.trigger] || d.trigger;

async function tabPipelines(a, parts) {
  if (parts[3]) return pipelineDetail(a, parts[3]);
  const deps = await api('GET', `/api/apps/${a.id}/deployments`);
  const node = dataTable({
    key: 'deps:' + a.id,
    rows: deps,
    search: d => [d.id, d.commit_sha, d.commit_msg, d.commit_author, LABEL[d.status]].join(' '),
    placeholder: 'Buscar por commit, mensagem ou autor',
    filters: [
      {
        id: 'status',
        label: 'Todos os resultados',
        options: [...new Set<string>(deps.map(d => d.status))].map(x => [x, LABEL[x] || x]),
        test: (d, v) => d.status === v,
      },
    ],
    columns: [
      { name: 'Nº', sort: d => d.id, cell: d => h('a', { href: `#/apps/${a.id}/pipelines/${d.id}` }, '#' + d.id) },
      {
        name: 'Resultado',
        sort: outcomeText,
        cell: d => [resultBadge(d), d.current && badge('info', inTest(a) ? 'no teste agora' : 'em produção')],
      },
      {
        name: 'Commit',
        cell: d => [
          h('div', { class: 'clip appmsg', title: d.commit_msg }, d.commit_msg || 'sem mensagem'),
          h(
            'div',
            { class: 'hint' },
            h('span', { class: 'mono' }, sha7(d.commit_sha)),
            d.commit_author && ' · ' + d.commit_author,
            d.commit_count > 1 && ` · ${d.commit_count} commits`,
          ),
        ],
      },
      { name: 'Origem', sort: origin, cell: d => origin(d) },
      { name: 'Etapas', cell: d => chainMenu('Etapas da publicação #' + d.id, d.stages, `#/apps/${a.id}/pipelines/${d.id}`) },
      { name: 'Duração', cls: 'num', cell: d => dur(d.started_at, d.finished_at) },
      { name: 'Quando', cls: 'muted nowrap', sort: d => d.started_at || 0, cell: d => ago(d.started_at) },
      {
        name: '',
        cls: 'act',
        cell: d =>
          menu(
            'Ações da publicação #' + d.id,
            item('logs', 'Ver etapas e log', null, { href: `#/apps/${a.id}/pipelines/${d.id}` }),
            d.rollbackable && can('dev') && item('undo', 'Voltar para esta versão', () => doRollback(a.id, d.id, sha7(d.commit_sha))),
          ),
      },
    ],
    none: empty('Nenhuma publicação ainda', 'A primeira começa quando você clicar em "Publicar" ou enviar um commit.'),
  });
  const busy = deps.some(d => ['running', 'queued', 'waiting'].includes(d.status));
  return {
    node: h('div', {}, EXTRA.ciCard ? keep('ci:' + a.id, () => EXTRA.ciCard(a.id)) : null, node),
    poll: true,
    every: busy ? 3000 : 15000,
  };
}

const GROUPS = [
  ['Fonte', ['source']],
  ['Qualidade', ['test', 'lint', 'custom']],
  ['Build', ['build']],
  ['Segurança', ['security']],
  ['Registry', ['publish']],
  ['Liberação', ['ci', 'approval', 'backup', 'release']],
  ['Publicação', ['candidate', 'canary', 'bluegreen', 'deploy', 'smoke', 'verify']],
];

const groupOf = n => {
  const g = GROUPS.find(g => g[1].includes(n));
  return g ? g[0] : 'Qualidade';
};

const columnsOf = stages => GROUPS.map(([name]) => [name, stages.filter(x => groupOf(x.name) === name)]);

/** Desenho parado, para a prévia em Configurar */
function flow(stages) {
  const f = stageFlow(null);
  f.update(columnsOf(stages), '');
  return f.el;
}

/** Publicações que usam uma imagem pronta: o que aconteceu, para as etapas puladas não parecerem erro */
const REUSED = {
  rollback: d =>
    d.rollback_of ? `Esta publicação voltou para a versão da #${d.rollback_of}` : 'Esta publicação voltou para uma versão anterior',
  scale: () => 'Esta publicação só mudou o número de réplicas da mesma versão',
};

const iconLink = (href, label) => h('a', { class: 'btn icon sm ghost', href, 'aria-label': label, title: label }, icon('back'));

async function pipelineDetail(a, did) {
  const d = await api('GET', '/api/deployments/' + did),
    key = 'tb_stage_' + did;
  const pick =
    d.stages.find(s => s.status === 'failed') ||
    d.stages.find(s => s.status === 'running') ||
    [...d.stages].reverse().find(s => !['skipped', 'pending'].includes(s.status)) ||
    d.stages[0];
  let chosen = sessionStorage.getItem(key);
  const panel = stagePanel(a, d);
  const own = stageFlow(s => choose(s));
  const ci = d.commit_sha ? providerFlow(a, d, { onPick: s => choose(s), onData: () => sync() }) : null;
  // a etapa aberta pode ser da Opsteira ou do GitHub/GitLab; sem escolha da pessoa, vale a mais importante da Opsteira
  const current = () =>
    d.stages.find(s => s.name === chosen) || (ci && chosen && ci.find(chosen)) || d.stages.find(s => s.name === pick.name) || pick;
  const sync = () => {
    const cur = current();
    own.update(columnsOf(d.stages), cur.name);
    if (ci) ci.select(cur.name);
    panel.show(cur);
  };
  const choose = s => {
    chosen = s.name;
    sessionStorage.setItem(key, chosen!);
    sync();
    // desenho comprido ou celular: sem isto o clique parecia não fazer nada
    if (panel.el.getBoundingClientRect().top > innerHeight - 160) panel.el.scrollIntoView({ block: 'nearest' });
  };
  const showLog = () => {
    const s = d.stages.find(x => x.status === 'failed');
    if (s) choose(s);
    panel.el.scrollIntoView({ block: 'start' });
    panel.el.querySelector<HTMLElement>('.log')?.focus({ preventScroll: true });
  };
  const old = d.stages.filter(s => s.status === 'warning' && s.known);
  const running = ['running', 'queued', 'waiting'].includes(d.status);
  const durEl = h('span', {}, dur(d.started_at, d.finished_at));
  const decide = async (path, ok) => {
    if (await act(() => api('POST', `/api/deployments/${did}/${path}`), ok)) render();
  };
  const cancel = () => cancelDeploy(a.id, d.id, !!a.current_deployment_id),
    cancelBtn = running && !d.cancelling && can('dev') && btn('Cancelar', cancel, 'sm', { icon: 'x' }),
    slow = slowBox(cancel, on => cancelBtn && (cancelBtn.hidden = on)); // no aviso o botão já aparece
  slow.update(d.slow);
  const gate =
    d.approval === 'pending' &&
    h(
      'div',
      { class: 'mb4' },
      alertBox(
        'warn',
        'Aguardando aprovação',
        'Testes e segurança passaram. Nada mudou em produção ainda. ' +
          (can('admin') ? 'Aprove para publicar este commit.' : 'Um administrador precisa aprovar para publicar.'),
        can('admin') && btn('Rejeitar', () => decide('reject', 'Publicação rejeitada'), 'sm dan'),
        can('admin') && btn('Aprovar e publicar', () => decide('approve', 'Publicação aprovada'), 'sm pri'),
      ),
    );
  // a etapa Registry só avisa (não derruba a publicação), e o selo "sucesso" sozinho escondia a falha
  const unsent =
    d.stages.some(s => s.name === 'publish' && s.status === 'warning') &&
    h(
      'div',
      { class: 'mb4' },
      alertBox(
        'warn',
        'A imagem não foi para o registry',
        'Esta versão existe só neste computador. Se a imagem for apagada, não dá para buscá-la de volta. Veja o motivo no log da etapa Registry.',
        can('admin') && h('a', { class: 'btn sm', href: '#/integrations/registries' }, 'Conferir o login do registry'),
      ),
    );
  const node = h(
    'div',
    {},
    h(
      'div',
      { class: 'row mb4' },
      iconLink(`#/apps/${a.id}/pipelines`, 'Voltar para a lista de publicações'),
      h('h2', {}, 'Publicação #' + d.id),
      resultBadge(d),
      ['rollback', 'scale', 'check', 'promote'].includes(d.trigger) && badge('info', origin(d)),
      h(
        'span',
        { class: 'muted grow clip' },
        h('span', { class: 'mono' }, sha7(d.commit_sha)),
        ` ${d.commit_msg || ''} · ${d.commit_author || d.created_by || ''} · `,
        durEl,
      ),
      d.rollbackable !== false &&
        d.status === 'success' &&
        d.id !== a.current_deployment_id &&
        can('dev') &&
        btn('Voltar para esta versão', () => doRollback(a.id, d.id, sha7(d.commit_sha)), 'sm'),
      cancelBtn,
    ),
    slow.el,
    gate,
    unsent,
    d.approved_by &&
      d.approval !== 'pending' &&
      h('div', { class: 'muted mb2' }, (d.approval === 'approved' ? 'Aprovado por ' : 'Rejeitado por ') + d.approved_by),
    d.note && h('div', { class: d.cancelling || ['queued', 'cancelled'].includes(d.status) ? 'note mb4' : 'note bad mb4' }, d.note),
    d.need &&
      h(
        'div',
        { class: 'mb4' },
        needBox(a.id, d.need, r => (r.deployment ? go(`#/apps/${a.id}/pipelines/${r.deployment}`) : render())),
      ),
    diagnosisBox(a, d, showLog),
    d.idle_tests && idleTests(a.id, d.idle_tests.names),
    d.status === 'success' &&
      old.length > 0 &&
      h(
        'p',
        { class: 'hint mt0 mb4' },
        `${old.length === 1 ? 'A etapa' : 'As etapas'} ${old.map(s => s.label).join(', ')} ${old.length === 1 ? 'repetiu avisos' : 'repetiram avisos'} que a versão anterior já tinha. Eles ficam em Notificações até alguém resolver.`,
      ),
    REUSED[d.trigger] &&
      h(
        'div',
        { class: 'mb4' },
        alertBox(
          'info',
          REUSED[d.trigger](d),
          'A imagem dela já estava pronta. Por isso código, testes e build foram pulados, e nada foi construído de novo.',
        ),
      ),
    h(
      'div',
      { class: 'pls' },
      ci && ci.phrase,
      ci && ci.box,
      h(
        'section',
        { class: 'card pl src-own', 'aria-label': 'Pipeline da Opsteira' },
        h(
          'div',
          { class: 'row pl-h' },
          sourceIcon('opsteira'),
          h('h2', {}, 'Opsteira'),
          resultBadge(d),
          h('span', { class: 'muted' }, 'Etapas da publicação #' + d.id),
        ),
        own.el,
        ci && ci.gate,
      ),
    ),
    panel.el,
    EXTRA.pipelineExtras(d, a),
  );
  sync();
  if (running)
    liveDeployment(d, did, node, nd => {
      d.stages = nd.stages;
      d.finished_at = nd.finished_at;
      if (ci) ci.deployment(nd);
      slow.update(nd.slow);
      sync();
      durEl.textContent = dur(nd.started_at, nd.finished_at);
    });
  // quem resolve uma falha é o bloco da causa: o botão do alto da página fica neutro
  return { node, live: running, own: ['failed', 'check_failed'].includes(d.status) };
}

// Acompanha um pipeline em execução sem redesenhar a tela: busca só o pipeline, atualiza no lugar e, quando o estado
// muda (terminou, aguardando aprovação), redesenha uma única vez para mostrar diagnóstico, botões etc.
function liveDeployment(d, did, node, onData) {
  const sig = x => x.status + '|' + (x.approval || '');
  const was = sig(d),
    hash = location.hash;
  let busy = false;
  const tick = async () => {
    if (!document.body.contains(node) || location.hash !== hash) return; // saiu da tela: para
    if (document.hidden || busy) {
      setTimeout(tick, 4000);
      return;
    }
    busy = true;
    try {
      const nd = await api('GET', '/api/deployments/' + did);
      if (!document.body.contains(node)) return;
      if (sig(nd) !== was) return render();
      onData(nd);
    } catch {
      /* rede instável: tenta de novo no próximo ciclo */
    } finally {
      busy = false;
    }
    setTimeout(tick, 2500);
  };
  setTimeout(tick, 2500);
}

export { flow, tabPipelines };
