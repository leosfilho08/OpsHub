/* Aba Pipelines: histórico, desenho das etapas, log e acompanhamento ao vivo. */
import { icon, stateIcon } from '../../core/icons.js';
import { act, api } from '../../core/api.js';
import { h } from '../../core/dom.js';
import { LABEL, ago, dur, sha7 } from '../../core/format.js';
import { keep, render } from '../../core/router.js';
import { EXTRA, can } from '../../core/state.js';
import { dataTable } from '../../core/table.js';
import { alertBox, badge, btn, chain, empty, item, menu } from '../../core/ui.js';
import { doRollback } from './detail.js';

const origin = d =>
  d.trigger === 'rollback'
    ? 'rollback' + (d.rollback_of ? ' para #' + d.rollback_of : '')
    : { scale: 'escala', check: 'validação, sem deploy', manual: 'manual', webhook: 'commit (webhook)', poll: 'commit' }[d.trigger] ||
      d.trigger;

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
        options: [...new Set(deps.map(d => d.status))].map(x => [x, LABEL[x] || x]),
        test: (d, v) => d.status === v,
      },
    ],
    columns: [
      { name: 'Pipeline', sort: d => d.id, cell: d => h('a', { href: `#/apps/${a.id}/pipelines/${d.id}` }, '#' + d.id) },
      {
        name: 'Resultado',
        sort: d => LABEL[d.status] || d.status,
        cell: d => [badge(d.status), d.current && badge('info', 'em produção')],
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
      { name: 'Etapas', cell: d => h('a', { href: `#/apps/${a.id}/pipelines/${d.id}`, class: 'plain' }, chain(d.stages)) },
      { name: 'Duração', cls: 'num', cell: d => dur(d.started_at, d.finished_at) },
      { name: 'Quando', cls: 'muted nowrap', sort: d => d.started_at || 0, cell: d => ago(d.started_at) },
      {
        name: '',
        cls: 'act',
        cell: d =>
          menu(
            'Ações do pipeline #' + d.id,
            item('logs', 'Ver etapas e log', null, { href: `#/apps/${a.id}/pipelines/${d.id}` }),
            d.rollbackable && can('dev') && item('undo', 'Voltar para esta versão', () => doRollback(a.id, d.id, sha7(d.commit_sha))),
          ),
      },
    ],
    none: empty('Nenhum pipeline ainda', 'O primeiro começa quando você clicar em "Deploy agora" ou enviar um commit.'),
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
  ['Publicação', ['candidate', 'deploy', 'smoke']],
];

const groupOf = n => {
  const g = GROUPS.find(g => g[1].includes(n));
  return g ? g[0] : 'Qualidade';
};

function stageNode(s, sel, onsel) {
  return h(
    'button',
    { type: 'button', class: `node s-${s.status} ${sel ? 'sel' : ''}`, 'data-stage': s.name, onclick: onsel, title: LABEL[s.status] },
    h('div', { class: 'ic', 'data-st': s.status }, stateIcon(s.status)),
    h(
      'div',
      {},
      h('div', { class: 'nm' }, s.label),
      h('div', { class: 'du' }, s.started_at ? dur(s.started_at, s.finished_at) : LABEL[s.status]),
    ),
  );
}

function flow(stages, cur, onsel) {
  const cols = GROUPS.map(([name]) => [name, stages.filter(x => groupOf(x.name) === name)]).filter(c => c[1].length);
  return h(
    'div',
    { class: 'flow' },
    cols.map(([name, list]) =>
      h(
        'div',
        { class: 'col' },
        h('h4', {}, name),
        list.map(x => stageNode(x, x === cur, () => onsel(x))),
      ),
    ),
  );
}

const iconLink = (href, label) => h('a', { class: 'btn icon sm ghost', href, 'aria-label': label, title: label }, icon('back'));

async function pipelineDetail(a, did) {
  const d = await api('GET', '/api/deployments/' + did);
  const pick =
    d.stages.find(s => s.status === 'failed') ||
    d.stages.find(s => s.status === 'running') ||
    [...d.stages].reverse().find(s => !['skipped', 'pending'].includes(s.status)) ||
    d.stages[0];
  const chosen = sessionStorage.getItem('tb_stage_' + did);
  let cur = d.stages.find(s => s.name === chosen) || pick;
  const logEl = h('pre', { class: 'log' }),
    title = h('h3', {});
  const show = s => {
    cur = s;
    sessionStorage.setItem('tb_stage_' + did, s.name);
    title.textContent = `${s.label}: ${LABEL[s.status]}`;
    logEl.textContent = s.log || '(sem saída)';
    row.querySelectorAll('.node').forEach(n => n.classList.toggle('sel', n.dataset.stage === s.name));
  };
  let row = flow(d.stages, cur, show);
  const running = ['running', 'queued', 'waiting'].includes(d.status);
  const durEl = h('span', {}, dur(d.started_at, d.finished_at));
  const decide = async (path, ok) => {
    if (await act(() => api('POST', `/api/deployments/${did}/${path}`), ok)) render();
  };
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
        can('admin') && btn('Rejeitar', () => decide('reject', 'Deploy rejeitado'), 'sm dan'),
        can('admin') && btn('Aprovar e publicar', () => decide('approve', 'Deploy aprovado'), 'sm pri'),
      ),
    );
  const node = h(
    'div',
    {},
    h(
      'div',
      { class: 'row mb4' },
      iconLink(`#/apps/${a.id}/pipelines`, 'Voltar para a lista de pipelines'),
      h('h2', {}, 'Pipeline #' + d.id),
      badge(d.status),
      ['rollback', 'scale', 'check'].includes(d.trigger) && badge('info', origin(d)),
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
    ),
    gate,
    d.approved_by &&
      d.approval !== 'pending' &&
      h('div', { class: 'muted mb2' }, (d.approval === 'approved' ? 'Aprovado por ' : 'Rejeitado por ') + d.approved_by),
    d.note && h('div', { class: 'note bad mb4' }, d.note),
    h(
      'div',
      { class: 'card' },
      row,
      title,
      logEl,
      EXTRA.logTools(d, () => cur, logEl),
    ),
    EXTRA.pipelineExtras(d, a),
    EXTRA.sideBySide && d.commit_sha && d.trigger !== 'rollback'
      ? keep('sbs:' + d.id, () => EXTRA.sideBySide(a, d.id, d.commit_sha))
      : EXTRA.ciCard && d.commit_sha
        ? keep('ci:' + a.id + ':' + d.commit_sha, () => EXTRA.ciCard(a.id, d.commit_sha))
        : null,
  );
  show(cur);
  if (running)
    liveDeployment(d, did, node, {
      stages: nd => {
        // troca só a fileira de etapas e o log da etapa aberta, preservando a rolagem
        const keepName = cur.name,
          stuck = logEl.scrollHeight - logEl.scrollTop - logEl.clientHeight < 24;
        d.stages = nd.stages;
        d.finished_at = nd.finished_at;
        const next = nd.stages.find(s => s.name === keepName) || cur;
        const nodes = [...row.querySelectorAll('.node')];
        if (nodes.length === nd.stages.length && nodes.every((n, i) => n.dataset.stage === nd.stages[i].name)) {
          nodes.forEach((n, i) => {
            // mesmas etapas: só troca classe, ícone e duração (sem recriar elementos)
            const st = nd.stages[i],
              cls = `node s-${st.status} ${st.name === next.name ? 'sel' : ''}`;
            if (n.className !== cls) n.className = cls;
            n.title = LABEL[st.status];
            const ic = n.querySelector('.ic'),
              du = n.querySelector('.du'),
              dt = st.started_at ? dur(st.started_at, st.finished_at) : LABEL[st.status];
            if (ic.dataset.st !== st.status) {
              ic.dataset.st = st.status;
              ic.replaceChildren(stateIcon(st.status));
            }
            if (du.textContent !== dt) du.textContent = dt;
            n.onclick = () => show(st);
          });
        } else {
          const nr = flow(nd.stages, next, show);
          row.replaceWith(nr);
          row = nr;
        }
        cur = next;
        title.textContent = `${next.label}: ${LABEL[next.status]}`;
        const txt = next.log || '(sem saída)';
        if (!logEl.dataset.filtered && logEl.textContent !== txt) {
          const top = logEl.scrollTop;
          logEl.textContent = txt;
          logEl.scrollTop = stuck ? logEl.scrollHeight : top;
        }
        durEl.textContent = dur(nd.started_at, nd.finished_at);
      },
    });
  return { node, live: running };
}

// Acompanha um pipeline em execução sem redesenhar a tela: busca só o pipeline, atualiza no lugar e, quando o estado
// muda (terminou, aguardando aprovação), redesenha uma única vez para mostrar diagnóstico, botões etc.
function liveDeployment(d, did, node, ui) {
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
      ui.stages(nd);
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
