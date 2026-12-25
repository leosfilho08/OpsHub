/* Aba Versões: publicadas (com as verificações antes de voltar) e commits do repositório. */
import { act, api } from '../../core/api.js';
import { h } from '../../core/dom.js';
import { ago, count, sha7, when } from '../../core/format.js';
import { go } from '../../core/router.js';
import { can } from '../../core/state.js';
import { dataTable } from '../../core/table.js';
import { alertBox, ask, badge, btn, empty, item, mark, menu, modal } from '../../core/ui.js';
import { checksList, inTest, publishId, testFirst } from './publish.js';

const RESULT = { success: ['success', 'passou'], warning: ['warning', 'com avisos'], failed: ['failed', 'falhou'] };
const COMMIT = {
  deployed: ['info', 'já publicado'],
  validated: ['info', 'validado, não publicado'],
  failed: ['failed', 'deploy falhou'],
  never: ['skipped', 'nunca publicado'],
};
const onAir = a => (inTest(a) ? 'no teste agora' : 'em produção');
const result = s => badge(...(RESULT[s] || ['skipped', 'não rodou']));

async function openRollback(a, v) {
  const plan = await act(() => api('GET', `/api/apps/${a.id}/rollback-plan?deployment=${v.id}`));
  if (!plan) return;
  const backup = h('input', { type: 'checkbox', checked: plan.checks.some(c => c.level === 'warn' && /backup|migra/.test(c.title)) });
  const body = h(
    'div',
    {},
    h(
      'p',
      { class: 'muted' },
      `Pipeline #${v.id}, commit `,
      h('span', { class: 'mono' }, sha7(v.commit_sha)),
      v.commit_msg && `: ${v.commit_msg}`,
    ),
    checksList(plan.checks),
    plan.checks.some(c => /^Banco /.test(c.title)) &&
      h('label', { class: 'opt' }, backup, 'Fazer backup dos bancos vinculados antes de voltar'),
    !plan.safe && h('div', { class: 'mt3' }, alertBox('bad', 'Não dá para voltar ainda', 'Resolva os itens marcados com erro.')),
    plan.safe &&
      plan.warnings > 0 &&
      h(
        'div',
        { class: 'mt3' },
        alertBox('warn', plan.warnings === 1 ? 'Há um aviso' : `Há ${plan.warnings} avisos`, 'Você pode voltar, mas leia antes.'),
      ),
  );
  if (!plan.safe || !can('dev')) return modal('Verificações antes de voltar', body, null);
  modal(
    'Voltar para esta versão?',
    body,
    async () => {
      const r = await act(
        () => api('POST', `/api/apps/${a.id}/rollback`, { deployment_id: v.id, backup_first: backup.checked }),
        'Voltando a versão',
      );
      if (!r) return false;
      go(`#/apps/${a.id}/pipelines/${r.deployment}`);
    },
    'Voltar para esta versão',
  );
}

const versionsTable = (a, versions) =>
  dataTable({
    key: 'versions:' + a.id,
    title: 'Versões publicadas',
    rows: versions,
    order: [0, 'desc'],
    search: v => `#${v.id} ${v.commit_sha} ${v.commit_msg} ${v.commit_author}`,
    placeholder: 'Buscar versão',
    columns: [
      {
        name: 'Versão',
        sort: v => v.id,
        cell: v => [
          h('a', { href: `#/apps/${a.id}/pipelines/${v.id}` }, h('b', {}, '#' + v.id)),
          h('div', { class: 'hint' }, ago(v.finished_at)),
        ],
      },
      {
        name: 'Commit',
        sort: v => v.commit_msg || '',
        cell: v => [
          h('div', {}, (v.commit_msg || 'sem mensagem').slice(0, 70)),
          h('div', { class: 'hint' }, h('span', { class: 'mono' }, sha7(v.commit_sha)), v.commit_author && ' · ' + v.commit_author),
        ],
      },
      { name: 'Testes', cell: v => result(v.tests) },
      { name: 'Segurança', cell: v => result(v.security) },
      {
        name: 'Dá para voltar?',
        sort: v => (v.current ? 3 : v.safe ? (v.warnings ? 1 : 2) : 0),
        cell: v =>
          v.current
            ? badge('success', onAir(a))
            : v.safe
              ? mark(v.warnings ? 'warn' : 'ok', v.warnings ? 'sim, com ' + count(v.warnings, 'aviso', 'avisos') : 'sim')
              : [
                  mark('bad', v.image_present ? 'não' : 'imagem removida'),
                  v.blocked && v.blocked[0] && h('div', { class: 'hint wrap' }, v.blocked[0]),
                ],
      },
      {
        name: '',
        cls: 'act',
        cell: v => !v.current && btn(can('dev') && v.safe ? 'Voltar' : 'Ver motivo', () => openRollback(a, v), 'sm'),
      },
    ],
    none: empty('Nenhuma versão publicada ainda', 'Quando um pipeline terminar bem, a versão aparece aqui.'),
  });

function commitMenu(a, c) {
  if (c.state === 'current') return null;
  const start = async (body, msg) => {
    const r = await act(
      () => api('POST', `/api/apps/${body.validate_only ? a.id : publishId(a)}/commit-deploy`, { sha: c.sha, ...body }),
      msg,
    );
    if (r) go(`#/apps/${body.validate_only ? a.id : publishId(a)}/pipelines/${r.deployment}`);
  };
  return menu(
    'Ações do commit ' + sha7(c.sha),
    c.state === 'deployed' &&
      c.image_present &&
      c.deployment &&
      item('undo', 'Voltar para ele (imagem pronta)', () =>
        openRollback(a, { id: c.deployment, commit_sha: c.sha, commit_msg: c.message }),
      ),
    can('dev') &&
      item('check', 'Validar sem publicar', () => start({ validate_only: true }, 'Validação iniciada'), {
        disabled: a.running_pipeline,
        title: 'Roda testes, build e segurança deste commit',
      }),
    can('dev') &&
      item(
        'play',
        'Publicar este commit',
        async () =>
          (await ask(
            `Publicar o commit ${sha7(c.sha)} ${inTest(a) || testFirst(a) ? 'no ambiente de teste' : 'em produção'}? Ele passa por todo o pipeline.`,
          )) && start({}, 'Pipeline iniciado'),
        { disabled: a.running_pipeline },
      ),
  );
}

const commitsTable = (a, commits) =>
  dataTable({
    key: 'commits:' + a.id,
    title: 'Commits do repositório',
    rows: commits,
    search: c => `${c.sha} ${c.message} ${c.author}`,
    placeholder: 'Buscar commit',
    columns: [
      {
        name: 'Commit',
        cell: c => [
          h('div', {}, c.message.slice(0, 80)),
          h('div', { class: 'hint' }, h('span', { class: 'mono' }, sha7(c.sha)), ' · ' + c.author),
        ],
      },
      { name: 'Quando', cell: c => when(new Date(c.date).getTime() / 1000) },
      {
        name: 'Situação',
        cell: c => [
          c.state === 'current' ? badge('success', onAir(a)) : badge(...COMMIT[c.state]),
          c.last_check === 'check_failed' && h('div', { class: 'hint' }, 'a última validação falhou'),
        ],
      },
      { name: '', cls: 'act', cell: c => commitMenu(a, c) },
    ],
    none: empty('Sem commits ainda', 'Rode um pipeline para o painel buscar o repositório.'),
  });

async function tabVersions(a) {
  const o = await api('GET', `/api/apps/${a.id}/versions`);
  return {
    node: h(
      'div',
      {},
      versionsTable(a, o.versions),
      h(
        'p',
        { class: 'hint mt3 mb6' },
        'Antes de voltar, o painel confere imagem, porta, health check, variáveis, migrações e backup. A troca é réplica a réplica e se desfaz sozinha se falhar.',
      ),
      commitsTable(a, o.commits),
      h(
        'p',
        { class: 'hint mt3' },
        'Um commit que nunca foi publicado passa pelo pipeline inteiro. “Validar” faz tudo isso sem tocar na produção.',
      ),
    ),
    poll: a.running_pipeline,
  };
}

export { tabVersions };
