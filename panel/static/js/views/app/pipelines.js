/* Aba Pipelines: histórico, desenho das etapas, log e acompanhamento ao vivo. */
import { act, api } from '../../core/api.js';
import { h } from '../../core/dom.js';
import { ICON, LABEL, ago, dur, sha7 } from '../../core/format.js';
import { keep, render } from '../../core/router.js';
import { EXTRA, can } from '../../core/state.js';
import { badge, chain, empty } from '../../core/ui.js';
import { doRollback } from './detail.js';

async function tabPipelines(a, parts) {
  if (parts[3]) return pipelineDetail(a, parts[3]);
  const deps = await api('GET', `/api/apps/${a.id}/deployments`);
  const node = h(
    'div',
    { class: 'card' },
    deps.length
      ? h(
          'table',
          {},
          h(
            'thead',
            {},
            h(
              'tr',
              {},
              ['#', 'Status', 'Commit', 'Origem', 'Estágios', 'Duração', 'Quando', ''].map(x => h('th', {}, x)),
            ),
          ),
          h(
            'tbody',
            {},
            deps.map(d =>
              h(
                'tr',
                {},
                h('td', {}, h('a', { href: `#/apps/${a.id}/pipelines/${d.id}` }, '#' + d.id)),
                h('td', {}, badge(d.status), d.current ? [' ', badge('success', 'em produção')] : ''),
                h(
                  'td',
                  {},
                  h('span', { class: 'mono' }, sha7(d.commit_sha)),
                  ' ',
                  h('span', { class: 'muted' }, (d.commit_msg || '').slice(0, 48), d.commit_author ? ' · ' + d.commit_author : ''),
                  d.commit_count
                    ? [
                        ' ',
                        h(
                          'a',
                          { class: 'badge b-info', href: `#/apps/${a.id}/pipelines/${d.id}`, title: 'commits incluídos neste deploy' },
                          d.commit_count + (d.commit_count === 1 ? ' commit' : ' commits'),
                        ),
                      ]
                    : '',
                ),
                h(
                  'td',
                  {},
                  d.trigger === 'rollback'
                    ? badge('warning', 'rollback' + (d.rollback_of ? ' → #' + d.rollback_of : ''))
                    : d.trigger === 'scale'
                      ? badge('warning', 'escala')
                      : d.trigger === 'check'
                        ? badge('info', '✓ validação (sem deploy)')
                        : badge(
                            'skipped',
                            { manual: 'manual', webhook: 'commit (webhook)', poll: 'commit (auto)' }[d.trigger] || d.trigger,
                          ),
                ),
                h('td', {}, h('a', { href: `#/apps/${a.id}/pipelines/${d.id}`, class: 'plain' }, chain(d.stages))),
                h('td', {}, dur(d.started_at, d.finished_at)),
                h('td', { class: 'muted' }, ago(d.started_at)),
                h(
                  'td',
                  {},
                  d.rollbackable &&
                    can('dev') &&
                    h('button', { class: 'btn sm', onclick: () => doRollback(a.id, d.id, sha7(d.commit_sha)) }, 'Voltar para esta'),
                ),
              ),
            ),
          ),
        )
      : empty('Nenhum pipeline ainda. Clique em "Deploy agora".'),
  );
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
    'div',
    { class: `node s-${s.status} ${sel ? 'sel' : ''}`, 'data-stage': s.name, onclick: onsel, title: LABEL[s.status] },
    h('div', { class: 'ic' }, ICON[s.status] || '○'),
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

function trail(d) {
  const ci = d.stages.find(x => x.name === 'ci'),
    prod = d.status === 'success';
  const step = (t, st) => h('span', { class: 'step' }, h('span', { class: 'badge b-' + st }, ICON[st] || '○'), t);
  const arrow = h('span', { class: 'arrow' }, '→');
  return h(
    'div',
    { class: 'trail' },
    step('commit ' + sha7(d.commit_sha), 'success'),
    arrow,
    step('CI (GitHub/GitLab)', ci ? ci.status : 'skipped'),
    arrow,
    step('pipeline #' + d.id, d.status === 'waiting' ? 'warning' : d.status),
    arrow,
    step(d.trigger === 'rollback' ? 'rollback em produção' : 'produção', prod ? 'success' : d.status === 'failed' ? 'failed' : 'pending'),
  );
}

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
    title.textContent = `${s.label} — ${LABEL[s.status]}`;
    logEl.textContent = s.log || '(sem saída)';
    row.querySelectorAll('.node').forEach(n => n.classList.toggle('sel', n.dataset.stage === s.name));
  };
  let row = flow(d.stages, cur, show);
  const running = ['running', 'queued', 'waiting'].includes(d.status);
  const durEl = h('span', {}, dur(d.started_at, d.finished_at));
  const gate =
    d.approval === 'pending'
      ? h(
          'div',
          { class: 'card warnbox', style: 'margin-bottom:12px' },
          h('b', {}, '⏸ Aguardando aprovação'),
          h(
            'p',
            { class: 'muted' },
            'Testes e segurança passaram. Nada foi alterado em produção ainda. Um administrador precisa aprovar para publicar este commit.',
          ),
          can('admin')
            ? h(
                'div',
                { class: 'row' },
                h(
                  'button',
                  {
                    class: 'btn pri',
                    onclick: async () => {
                      if (await act(() => api('POST', `/api/deployments/${did}/approve`), 'Deploy aprovado')) render();
                    },
                  },
                  'Aprovar e publicar',
                ),
                h(
                  'button',
                  {
                    class: 'btn dan',
                    onclick: async () => {
                      if (await act(() => api('POST', `/api/deployments/${did}/reject`), 'Deploy rejeitado')) render();
                    },
                  },
                  'Rejeitar',
                ),
              )
            : h('span', { class: 'muted' }, 'Você não tem permissão de administrador.'),
        )
      : null;
  const node = h(
    'div',
    {},
    h(
      'div',
      { class: 'row', style: 'margin-bottom:12px' },
      h('a', { href: `#/apps/${a.id}/pipelines` }, '← pipelines'),
      h('b', {}, 'Pipeline #' + d.id),
      badge(d.status),
      d.trigger === 'rollback' && badge('warning', 'rollback → #' + d.rollback_of),
      d.trigger === 'scale' && badge('warning', 'escala'),
      h(
        'span',
        { class: 'muted' },
        'commit ',
        h('span', { class: 'mono' }, sha7(d.commit_sha)),
        ' · ',
        d.commit_msg || '',
        ' · ',
        d.commit_author || d.created_by || '',
        ' · ',
        durEl,
      ),
      d.rollbackable !== false &&
        d.status === 'success' &&
        d.id !== a.current_deployment_id &&
        can('dev') &&
        h('button', { class: 'btn sm right', onclick: () => doRollback(a.id, d.id, sha7(d.commit_sha)) }, 'Voltar para esta versão'),
    ),
    gate,
    d.approved_by &&
      d.approval !== 'pending' &&
      h(
        'div',
        { class: 'muted', style: 'margin-bottom:8px' },
        (d.approval === 'approved' ? 'Aprovado por ' : 'Rejeitado por ') + d.approved_by,
      ),
    d.note && h('div', { class: 'card badbox', style: 'margin-bottom:12px' }, d.note),
    EXTRA.pipelineExtras(d, a),
    EXTRA.sideBySide && d.commit_sha && d.trigger !== 'rollback'
      ? keep('sbs:' + d.id, () => EXTRA.sideBySide(a, d.id, d.commit_sha))
      : EXTRA.ciCard && d.commit_sha
        ? keep('ci:' + a.id + ':' + d.commit_sha, () => EXTRA.ciCard(a.id, d.commit_sha))
        : null,
    trail(d),
    h(
      'div',
      { class: 'card' },
      row,
      title,
      logEl,
      EXTRA.logTools(d, () => cur, logEl),
    ),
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
            if (ic.textContent !== (ICON[st.status] || '○')) ic.textContent = ICON[st.status] || '○';
            if (du.textContent !== dt) du.textContent = dt;
            n.onclick = () => show(st);
          });
        } else {
          const nr = flow(nd.stages, next, show);
          row.replaceWith(nr);
          row = nr;
        }
        cur = next;
        title.textContent = `${next.label} — ${LABEL[next.status]}`;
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
