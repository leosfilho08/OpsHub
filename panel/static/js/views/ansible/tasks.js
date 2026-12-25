/* Ansible: aba Modelos (tarefas prontas, com horário e sequência). */
import { act, api } from '../../core/api.js';
import { h } from '../../core/dom.js';
import { ago } from '../../core/format.js';
import { go, render } from '../../core/router.js';
import { can } from '../../core/state.js';
import { dataTable } from '../../core/table.js';
import { ask, btn, divider, empty, item, mark, menu } from '../../core/ui.js';
import { AS } from './common.js';
import { taskForm } from './task-form.js';
import { jobBadge, modeName } from './target.js';

function openJob(id) {
  AS.job = id;
  go('#/ansible/executar');
}

async function run(t) {
  if (t.applies) {
    const after = t.sequence.length ? ` Depois dela: ${t.sequence.join(', ')}.` : '';
    if (!(await ask(`Aplicar "${t.name}" agora? Isto muda os servidores de verdade.${after}`))) return;
  }
  const r = await act(() => api('POST', `/api/ansible/tasks/${t.id}/run`), 'Execução iniciada');
  if (r) openJob(r.id);
}

async function remove(t, tasks) {
  const before = tasks.filter(x => x.next_id === t.id).map(x => x.name);
  const note = before.length ? ` A sequência de ${before.join(', ')} passa a terminar antes dela.` : ' O histórico das execuções continua.';
  if (!(await ask(`Remover o modelo "${t.name}"?${note}`))) return;
  if (await act(() => api('DELETE', '/api/ansible/tasks/' + t.id), 'Modelo removido')) render();
}

const toggleSchedule = async t => {
  const on = !t.schedule_on;
  if (await act(() => api('POST', `/api/ansible/tasks/${t.id}/schedule`, { on }), on ? 'Agenda ligada' : 'Agenda pausada')) render();
};

const muted = text => h('span', { class: 'muted' }, text);

export async function tabModelos(cfg) {
  const [{ tasks, running }, repos] = await Promise.all([api('GET', '/api/ansible/tasks'), api('GET', '/api/ansible/repos')]);
  const ctx = { cfg, repos, tasks },
    admin = can('admin');
  const create = () => taskForm({}, ctx);
  const table = dataTable({
    key: 'ansible-tasks',
    rows: tasks,
    search: t => [t.name, t.description, t.playbook, t.repo_name, modeName(t.mode)].join(' '),
    placeholder: 'Buscar modelo',
    order: [0, 'asc'],
    actions: admin && tasks.length > 0 && btn('Novo modelo', create, 'pri', { icon: 'plus' }),
    none: empty(
      'Nenhum modelo ainda',
      'Salve uma execução pronta, como “Atualizar servidores”, para rodar com um clique ou num horário.',
      admin && btn('Novo modelo', create, 'pri', { icon: 'plus' }),
    ),
    columns: [
      {
        name: 'Modelo',
        sort: t => t.name,
        cell: t => [
          h('b', { class: 'block' }, t.name),
          h('span', { class: 'hint block' }, t.description || (t.repo_name ? `${t.repo_name}: ${t.playbook}` : t.playbook + '.yml')),
          t.problem && h('span', { class: 'hint block' }, mark('warn', t.problem)),
        ],
      },
      { name: 'Como roda', sort: t => modeName(t.mode), cell: t => modeName(t.mode) },
      {
        name: 'Quando',
        sort: t => t.next_run || Infinity,
        cell: t =>
          t.schedule
            ? [
                h('span', { class: 'block' }, t.schedule_text),
                h('span', { class: 'hint' }, t.schedule_on ? 'próxima: ' + t.next_run_text : 'agenda pausada'),
              ]
            : muted('com um clique'),
      },
      { name: 'Depois', cell: t => (t.sequence.length ? t.sequence.join(', ') : muted('nada')) },
      {
        name: 'Última execução',
        sort: t => (t.last ? t.last.started_at : 0),
        cell: t =>
          t.queued
            ? muted('na fila')
            : t.last
              ? h('div', { class: 'row' }, jobBadge(t.last), muted(ago(t.last.started_at)))
              : muted('nunca'),
      },
      {
        name: '',
        cls: 'act',
        cell: t => {
          const allowed = can(t.applies ? 'admin' : 'dev');
          return [
            can('dev') &&
              btn('Rodar', () => run(t), 'sm', {
                icon: 'play',
                'aria-label': 'Rodar ' + t.name,
                disabled: running || !allowed || !!t.problem,
                title:
                  t.problem || (allowed ? (running ? 'Já há uma execução em andamento' : null) : 'Só um administrador aplica mudanças'),
              }),
            menu(
              'Mais ações de ' + t.name,
              t.last && item('logs', 'Ver último log', () => openJob(t.last.id)),
              admin && item('edit', 'Editar', () => taskForm(t, ctx)),
              admin && item('copy', 'Duplicar', () => taskForm({ ...t, id: null, name: t.name + ' (cópia)', schedule: '' }, ctx)),
              admin && t.schedule && item('clock', t.schedule_on ? 'Pausar agenda' : 'Ligar agenda', () => toggleSchedule(t)),
              admin && divider(),
              admin && item('trash', 'Remover', () => remove(t, tasks), { danger: true }),
            ),
          ];
        },
      },
    ],
  });
  return { node: table, poll: running || tasks.some(t => t.queued || t.schedule_on), every: running ? 3000 : 20000 };
}
