/* Ansible: aba Executar (validar, simular, aplicar e acompanhar). */
import { act, api, saveText } from '../../core/api';
import { h } from '../../core/dom';
import { ago, count, dur } from '../../core/format';
import { render } from '../../core/router';
import { can } from '../../core/state';
import { dataTable } from '../../core/table';
import { alertBox, btn, chk, copy, empty, field, iconBtn, section } from '../../core/ui';
import { AS, dirty, openJob } from './common';
import { MODES, externalScope, jobBadge, jobBy, limits, modeName, playbookPicker } from './target';
import { taskForm } from './task-form';
import { tasksTable } from './tasks';

function logView(job) {
  const pre = h('pre', { class: 'log tall' }, job.log || '(sem saída ainda)');
  if (job.status === 'running') requestAnimationFrame(() => (pre.scrollTop = pre.scrollHeight));
  return pre;
}

export async function tabExecutar(cfg) {
  const A = AS.apply;
  const [list, repos, saved] = await Promise.all(['jobs', 'repos', 'tasks'].map(x => api('GET', '/api/ansible/' + x)));
  if (A.repo && !repos.some(r => r.id === A.repo)) Object.assign(A, { repo: null, playbook: 'site' });
  if (A.repo && A.mode !== 'apply') A.mode = A.mode === 'syntax' || !can('admin') ? 'syntax' : 'check';
  const sel = AS.job || (list.jobs[0] && list.jobs[0].id);
  let job: any = null;
  if (sel) {
    job = await api('GET', `/api/ansible/jobs/${sel}`);
  }
  const running = list.running || (job && job.status === 'running');
  const modeBox = h(
    'div',
    { class: 'grid g2' },
    MODES.filter(
      m => !(A.repo && m[0] === 'ping') && (m[0] !== 'apply' || can('admin')) && (m[0] !== 'check' || !A.repo || can('admin')),
    ).map(([k, l, d]) =>
      h(
        'label',
        { class: 'card opt m0' + (A.mode === k ? ' on' : '') },
        h('input', {
          type: 'radio',
          name: 'am',
          checked: A.mode === k,
          onchange: () => {
            A.mode = k;
            A.confirm = false;
            render();
          },
        }),
        h('div', {}, h('b', {}, l), h('div', { class: 'muted' }, d)),
      ),
    ),
  );
  const upd = !A.repo && A.playbook === 'update';
  const start = async () => {
    const r = await act(
      () =>
        api('POST', '/api/ansible/start', {
          mode: A.mode,
          repo: A.repo,
          playbook: A.playbook,
          groups: A.groups,
          tags: upd ? [] : A.tags,
          limit: upd ? [] : A.limit,
          ...(upd && { version: A.version || cfg.values.panel_repo_version, restore_db: A.restore_db }),
        }),
      'Execução iniciada',
    );
    if (!r) return;
    A.confirm = false;
    openJob(r.id);
  };
  const cancel = async () => {
    if (await act(() => api('POST', `/api/ansible/jobs/${job!.id}/cancel`), 'Cancelando')) render();
  };
  const playbook = playbookPicker(A, repos, () => {
    A.confirm = false;
    render();
  });
  const saveAsTask = () => {
    const { mode, repo, tags, limit, groups } = A;
    const options = upd ? { version: A.version, restore_db: A.restore_db } : {};
    taskForm(
      { mode: mode === 'ping' ? 'check' : mode, repo, playbook: A.playbook, tags, limit, groups, options },
      { cfg, repos, tasks: saved.tasks },
    );
  };
  const [restoreRow, restoreDb] = chk(
    'Se falhar, restaurar também o banco do painel do backup feito antes (o padrão é só o código)',
    A.restore_db,
  );
  restoreDb.onchange = () => (A.restore_db = restoreDb.checked);
  const [confirmRow, confirmBox] = chk(
    'Entendo que isto muda os servidores de verdade. Já simulei antes e revisei o resultado.',
    A.confirm,
  );
  confirmBox.onchange = () => {
    A.confirm = confirmBox.checked;
    render();
  };
  const form = section(
    'Executar o Ansible',
    'Simule antes de aplicar: a simulação mostra o que mudaria, sem mexer nos servidores.',
    !cfg.binary &&
      h(
        'div',
        { class: 'mb4' },
        alertBox('bad', 'O Ansible não está instalado na máquina do painel', 'Um administrador instala com um botão em Diagnóstico.'),
      ),
    dirty() &&
      h('div', { class: 'mb4' }, alertBox('warn', 'Há mudanças não salvas na configuração', 'A execução usa a última versão salva.')),
    field('O que rodar', playbook),
    A.repo && externalScope(A, repos, cfg),
    h('div', { class: 'fld' }, h('label', {}, 'Como rodar'), modeBox),
    upd && [
      field(
        'Versão (tag, branch ou commit)',
        h('input', {
          value: A.version || cfg.values.panel_repo_version,
          oninput: e => (A.version = e.target.value.trim()),
          class: 'mono',
        }),
      ),
      restoreRow,
    ],
    !upd && ['check', 'apply'].includes(A.mode) && limits(A, cfg),
    A.mode === 'apply' && confirmRow,
    can('dev') &&
      h(
        'div',
        { class: 'row mt4' },
        btn(modeName(A.mode), start, 'pri', { icon: 'play', disabled: running || (A.mode === 'apply' && (!A.confirm || !can('admin'))) }),
        can('admin') && btn('Salvar como modelo', saveAsTask),
        running && job && btn('Cancelar execução', cancel, 'dan'),
        running && h('span', { class: 'muted' }, 'Já há uma execução em andamento.'),
      ),
  );
  const sum = job && job.summary;
  const logCard =
    job &&
    h(
      'div',
      { class: 'mt4 mb5' },
      h(
        'div',
        { class: 'row between mb3' },
        h(
          'div',
          { class: 'row' },
          h('h2', {}, 'Execução #' + job.id),
          jobBadge(job),
          h(
            'span',
            { class: 'muted' },
            [
              job.task || modeName(job.mode),
              job.repo && `${job.repo} (${job.sha.slice(0, 7)})`,
              'por ' + jobBy(job),
              dur(job.started_at, job.finished_at),
              sum &&
                sum.changed != null &&
                `${sum.ok || 0} ok, ${count(sum.changed, 'alterado', 'alterados')}, ${count(sum.failed || 0, 'falha', 'falhas')}`,
            ]
              .filter(Boolean)
              .join(' · '),
          ),
        ),
        h(
          'div',
          { class: 'row' },
          iconBtn('copy', 'Copiar log', () => copy(job.log || '')),
          iconBtn('download', 'Baixar log', () => saveText(`ansible-${job.id}.log`, job.log || '')),
        ),
      ),
      logView(job),
    );
  const hist = dataTable({
    key: 'ansible-jobs',
    title: 'Histórico',
    rows: list.jobs,
    search: j => ['#' + j.id, j.playbook, modeName(j.mode), j.actor, j.task, j.repo, ...j.tags].join(' '),
    placeholder: 'Buscar execução',
    size: 10,
    rowCls: j => (j.id === sel ? 'selrow' : ''),
    none: empty('Nenhuma execução ainda', 'Comece por Testar conexão ou Simular.'),
    columns: [
      { name: 'Execução', sort: j => j.id, cell: j => '#' + j.id },
      {
        name: 'O quê',
        sort: j => j.mode,
        cell: j => [
          h('b', { class: 'block' }, j.task || modeName(j.mode)),
          h(
            'span',
            { class: 'hint' },
            [j.task && modeName(j.mode), j.repo ? `${j.repo}: ${j.playbook}` : j.playbook + '.yml', ...j.tags].filter(Boolean).join(', '),
          ),
        ],
      },
      { name: 'Resultado', sort: j => j.status, cell: jobBadge },
      { name: 'Por', sort: jobBy, cell: jobBy },
      { name: 'Quando', sort: j => j.started_at, cell: j => h('span', { class: 'muted' }, ago(j.started_at)) },
      {
        name: '',
        cls: 'act',
        cell: j => btn('Ver log', () => openJob(j.id), 'sm'),
      },
    ],
  });
  if (AS.follow && logCard) logCard.dataset.land = '';
  AS.follow = false;
  const models = tasksTable(cfg, repos, saved),
    ready = saved.tasks.length > 0; // quem já tem modelos quase sempre veio rodar um deles
  return {
    node: h('div', { class: 'sections' }, ready && models, form, logCard, !ready && models, hist),
    poll: !!running || saved.tasks.some(t => t.queued || t.schedule_on),
    every: running ? 2000 : 20000,
  };
}
