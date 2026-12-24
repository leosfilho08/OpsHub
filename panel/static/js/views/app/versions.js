/* Aba Versões e rollback. */
import { act, api } from '../../core/api.js';
import { h } from '../../core/dom.js';
import { ago, sha7 } from '../../core/format.js';
import { go } from '../../core/router.js';
import { can } from '../../core/state.js';
import { ask, badge, empty, modal } from '../../core/ui.js';

const LV = { ok: ['success', '✓'], warn: ['warning', '!'], fail: ['failed', '✕'] };

function checksList(checks) {
  return h(
    'div',
    {},
    checks.map(c =>
      h(
        'div',
        { class: 'check' },
        badge(LV[c.level][0], LV[c.level][1]),
        h('div', { style: 'flex:1;min-width:0' }, h('b', {}, c.title), c.detail && h('div', { class: 'hint' }, c.detail)),
      ),
    ),
  );
}

async function openRollback(a, v) {
  const plan = await act(() => api('GET', `/api/apps/${a.id}/rollback-plan?deployment=${v.id}`));
  if (!plan) return;
  const bk = h('input', { type: 'checkbox', checked: plan.checks.some(c => c.level === 'warn' && /backup|migra/.test(c.title)) });
  const hasDb = plan.checks.some(c => /^Banco /.test(c.title));
  const body = h(
    'div',
    {},
    h('p', { class: 'muted' }, `Voltar para o pipeline #${v.id} · commit ${sha7(v.commit_sha)} · ${v.commit_msg || ''}`),
    checksList(plan.checks),
    hasDb && h('label', { class: 'opt' }, bk, 'Fazer backup dos bancos vinculados antes de voltar'),
    plan.safe
      ? plan.warnings
        ? h('div', { class: 'warnbox', style: 'margin-top:12px' }, `${plan.warnings} aviso(s): você pode voltar, mas leia antes.`)
        : null
      : h('div', { class: 'badbox', style: 'margin-top:12px' }, 'Rollback bloqueado até resolver os itens com ✘.'),
  );
  if (!plan.safe || !can('dev')) {
    modal('Verificações do rollback', body);
    return;
  }
  modal(
    'Voltar para esta versão?',
    body,
    async () => {
      const r = await act(
        () => api('POST', `/api/apps/${a.id}/rollback`, { deployment_id: v.id, backup_first: bk.checked }),
        'Rollback iniciado',
      );
      if (!r) return false;
      go(`#/apps/${a.id}/pipelines/${r.deployment}`);
    },
    'Voltar para esta versão',
  );
}

async function tabVersions(a) {
  const o = await api('GET', `/api/apps/${a.id}/versions`);
  const q = st =>
    st === 'success'
      ? badge('success', 'passou')
      : st === 'warning'
        ? badge('warning', 'com avisos')
        : st === 'failed'
          ? badge('failed', 'falhou')
          : badge('skipped', 'não rodou');
  const verTable = o.versions.length
    ? h(
        'table',
        {},
        h(
          'thead',
          {},
          h(
            'tr',
            {},
            ['Versão', 'Commit', 'Testes', 'Segurança', 'Imagem', 'Rollback', ''].map(x => h('th', {}, x)),
          ),
        ),
        h(
          'tbody',
          {},
          o.versions.map(v =>
            h(
              'tr',
              {},
              h(
                'td',
                {},
                h('a', { href: `#/apps/${a.id}/pipelines/${v.id}` }, '#' + v.id),
                ' ',
                v.current && badge('success', 'em produção'),
                h('div', { class: 'muted' }, ago(v.finished_at)),
              ),
              h(
                'td',
                {},
                h('span', { class: 'mono' }, sha7(v.commit_sha)),
                h('div', { class: 'muted' }, (v.commit_msg || '').slice(0, 52), v.commit_author ? ' · ' + v.commit_author : ''),
              ),
              h('td', {}, q(v.tests)),
              h('td', {}, q(v.security)),
              h('td', {}, v.image_present ? badge('success', 'disponível') : badge('failed', 'removida')),
              h(
                'td',
                {},
                v.current
                  ? h('span', { class: 'muted' }, '—')
                  : v.safe
                    ? v.warnings
                      ? badge('warning', v.warnings + ' aviso(s)')
                      : badge('success', 'seguro')
                    : badge('failed', 'bloqueado'),
                v.blocked && v.blocked.length ? h('div', { class: 'hint' }, v.blocked[0]) : '',
              ),
              h(
                'td',
                {},
                !v.current &&
                  h(
                    'div',
                    { class: 'row', style: 'gap:6px;justify-content:flex-end' },
                    h('button', { class: 'btn sm', onclick: () => openRollback(a, v) }, 'Ver verificações'),
                    can('dev') && v.safe && h('button', { class: 'btn sm pri', onclick: () => openRollback(a, v) }, 'Voltar'),
                  ),
              ),
            ),
          ),
        ),
      )
    : empty('Ainda não há versões publicadas com sucesso.');
  const ST = {
    current: ['success', 'em produção'],
    deployed: ['success', 'já publicado'],
    validated: ['info', 'validado, não publicado'],
    failed: ['failed', 'deploy falhou'],
    never: ['skipped', 'nunca publicado'],
  };
  const cmTable = o.commits.length
    ? h(
        'table',
        {},
        h(
          'thead',
          {},
          h(
            'tr',
            {},
            ['Commit', 'Quem / quando', 'Situação', 'Ações'].map(x => h('th', {}, x)),
          ),
        ),
        h(
          'tbody',
          {},
          o.commits.map(c =>
            h(
              'tr',
              {},
              h('td', {}, h('span', { class: 'mono' }, sha7(c.sha)), h('div', {}, c.message.slice(0, 70))),
              h('td', { class: 'muted' }, c.author, h('div', {}, new Date(c.date).toLocaleString('pt-BR'))),
              h(
                'td',
                {},
                badge(ST[c.state][0], ST[c.state][1]),
                c.last_check === 'check_failed' && h('div', { class: 'hint' }, 'última validação falhou'),
              ),
              h(
                'td',
                {},
                c.state !== 'current' &&
                  h(
                    'div',
                    { class: 'row', style: 'gap:6px;justify-content:flex-end' },
                    c.state === 'deployed' &&
                      c.image_present &&
                      c.deployment &&
                      h(
                        'button',
                        { class: 'btn sm', onclick: () => openRollback(a, { id: c.deployment, commit_sha: c.sha, commit_msg: c.message }) },
                        'Voltar (imagem pronta)',
                      ),
                    can('dev') &&
                      h(
                        'button',
                        {
                          class: 'btn sm',
                          title: 'Roda testes, build e segurança deste commit sem publicar',
                          disabled: a.running_pipeline,
                          onclick: async () => {
                            const r = await act(
                              () => api('POST', `/api/apps/${a.id}/commit-deploy`, { sha: c.sha, validate_only: true }),
                              'Validação iniciada',
                            );
                            if (r) go(`#/apps/${a.id}/pipelines/${r.deployment}`);
                          },
                        },
                        'Validar',
                      ),
                    can('dev') &&
                      h(
                        'button',
                        {
                          class: 'btn sm pri',
                          title: 'Pipeline completo (testes, segurança, health check) e publica este commit',
                          disabled: a.running_pipeline,
                          onclick: async () => {
                            if (!(await ask(`Publicar o commit ${sha7(c.sha)} em produção, passando por todo o pipeline?`))) return;
                            const r = await act(() => api('POST', `/api/apps/${a.id}/commit-deploy`, { sha: c.sha }), 'Pipeline iniciado');
                            if (r) go(`#/apps/${a.id}/pipelines/${r.deployment}`);
                          },
                        },
                        'Deploy deste commit',
                      ),
                  ),
              ),
            ),
          ),
        ),
      )
    : empty('Sem commits: rode um pipeline para o painel clonar o repositório.');
  const node = h(
    'div',
    {},
    h(
      'div',
      { class: 'card', style: 'margin-bottom:16px' },
      h('h2', {}, 'Como o rollback protege você'),
      h(
        'div',
        { class: 'trail' },
        ['checagens antes', 'container candidato', 'health check', 'troca réplica a réplica', 'smoke test', 'volta sozinho se falhar'].map(
          (t, i, arr) => [h('span', { class: 'step' }, t), i < arr.length - 1 && h('span', { class: 'arrow' }, '→')],
        ),
      ),
      h(
        'p',
        { class: 'muted' },
        'Só aparecem versões que já rodaram em produção. Antes de voltar, o painel confere se a imagem existe, se porta e health check continuam compatíveis, se variáveis foram removidas, se houve migração de banco depois daquela versão e se há backup recente.',
      ),
    ),
    h('div', { class: 'card', style: 'margin-bottom:16px' }, h('h2', {}, 'Versões disponíveis para rollback'), verTable),
    h(
      'div',
      { class: 'card' },
      h('h2', {}, 'Commits'),
      h(
        'p',
        { class: 'muted' },
        'Voltar para um commit que nunca foi publicado (ou cuja imagem foi removida) roda o pipeline inteiro: testes, build, segurança e portões. "Validar" faz tudo isso sem tocar na produção.',
      ),
      cmTable,
    ),
  );
  return { node, poll: a.running_pipeline };
}

export { tabVersions };
