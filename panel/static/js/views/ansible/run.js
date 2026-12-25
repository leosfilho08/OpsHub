/* Ansible: aba Executar (validar, simular, aplicar e acompanhar). */
import { act, api, saveText } from '../../core/api.js';
import { h } from '../../core/dom.js';
import { ago, dur } from '../../core/format.js';
import { render } from '../../core/router.js';
import { can } from '../../core/state.js';
import { dataTable } from '../../core/table.js';
import { alertBox, badge, btn, chk, copy, empty, field, iconBtn, section, sel as pickOne } from '../../core/ui.js';
import { AS, dirty } from './common.js';

const TAGLAB = {
  common: 'Base e segurança',
  docker: 'Docker',
  panel: 'OpsHub',
  caddy: 'HTTPS (Caddy)',
  monitoring: 'Monitoramento',
  backup: 'Backup',
  worker: 'Workers',
  k3s: 'Kubernetes',
  register: 'Cadastro dos workers',
};

const MODES = [
  ['syntax', 'Só validar sintaxe', 'Não toca em servidor nenhum.'],
  ['ping', 'Testar conexão', 'Confere SSH e Python em cada servidor.'],
  ['check', 'Simular', 'Mostra o que mudaria, sem mudar nada.'],
  ['apply', 'Aplicar', 'Executa de verdade. Somente administrador.'],
];

const BADGE = { running: 'running', success: 'success', failed: 'failed', cancelled: 'skipped', timeout: 'failed', drift: 'warning' };
const LABEL = {
  running: 'rodando',
  success: 'ok',
  failed: 'falhou',
  cancelled: 'cancelada',
  timeout: 'tempo esgotado',
  drift: 'mudanças pendentes',
};
const jobBadge = j => badge(BADGE[j.status] || 'skipped', LABEL[j.status] || j.status);
const modeName = k => (MODES.find(m => m[0] === k) || [k, k])[1];

function logView(job) {
  const pre = h('pre', { class: 'log tall' }, job.log || '(sem saída ainda)');
  if (job.status === 'running') requestAnimationFrame(() => (pre.scrollTop = pre.scrollHeight));
  return pre;
}

// caixas de seleção que ligam e desligam um valor numa lista do formulário
const picks = (options, key) =>
  h(
    'div',
    { class: 'row' },
    options.map(([v, label]) =>
      h(
        'label',
        { class: 'chipcheck' },
        h('input', {
          type: 'checkbox',
          checked: AS.apply[key].includes(v),
          onchange: e => (AS.apply[key] = e.target.checked ? [...AS.apply[key], v] : AS.apply[key].filter(x => x !== v)),
        }),
        label,
      ),
    ),
  );

export async function tabExecutar(cfg) {
  const A = AS.apply;
  const list = await api('GET', '/api/ansible/jobs');
  const sel = AS.job || (list.jobs[0] && list.jobs[0].id);
  let job = null;
  if (sel) {
    job = await api('GET', `/api/ansible/jobs/${sel}`);
  }
  const running = list.running || (job && job.status === 'running');
  const modeBox = h(
    'div',
    { class: 'grid g2' },
    MODES.filter(m => m[0] !== 'apply' || can('admin')).map(([k, l, d]) =>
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
  const upd = A.playbook === 'update';
  const start = async () => {
    const r = await act(
      () =>
        api('POST', '/api/ansible/start', {
          mode: A.mode,
          playbook: A.playbook,
          tags: upd ? [] : A.tags,
          limit: upd ? [] : A.limit,
          ...(upd && { version: A.version || cfg.values.panel_repo_version, restore_db: A.restore_db }),
        }),
      'Execução iniciada',
    );
    if (!r) return;
    AS.job = r.id;
    A.confirm = false;
    render();
  };
  const cancel = async () => {
    if (await act(() => api('POST', `/api/ansible/jobs/${job.id}/cancel`), 'Cancelando')) render();
  };
  const playbook = pickOne(
    [
      ['site', 'Configurar tudo (site.yml)'],
      ['update', 'Atualizar o OpsHub, com volta automática (update.yml)'],
    ],
    A.playbook,
  );
  playbook.onchange = () => {
    A.playbook = playbook.value;
    render();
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
        alertBox('bad', 'O Ansible não está instalado na máquina do painel', 'Instale com sudo apt install -y ansible e recarregue.'),
      ),
    dirty() &&
      h('div', { class: 'mb4' }, alertBox('warn', 'Há mudanças não salvas na configuração', 'A execução usa a última versão salva.')),
    field('O que rodar', playbook),
    h('div', { class: 'fld' }, h('label', {}, 'Como rodar'), modeBox),
    upd && [
      field(
        'Versão (tag, branch ou commit)',
        h('input', { value: A.version || cfg.values.panel_repo_version, oninput: e => (A.version = e.target.value.trim()), class: 'mono' }),
      ),
      restoreRow,
    ],
    !upd &&
      ['check', 'apply'].includes(A.mode) &&
      h(
        'details',
        { class: 'adv', open: A.tags.length + A.limit.length > 0 },
        h('summary', {}, 'Limitar a partes ou servidores', h('span', { class: 'hint' }, 'opcional')),
        h(
          'div',
          { class: 'fld' },
          h('label', {}, 'Só estas partes'),
          picks(
            cfg.tags.map(t => [t, TAGLAB[t] || t]),
            'tags',
          ),
        ),
        cfg.inventory.length > 0 &&
          h(
            'div',
            { class: 'fld' },
            h('label', {}, 'Só estes servidores'),
            picks(
              cfg.inventory.map(s => [s.name, s.name]),
              'limit',
            ),
          ),
      ),
    A.mode === 'apply' && confirmRow,
    can('dev') &&
      h(
        'div',
        { class: 'row mt4' },
        btn(modeName(A.mode), start, 'pri', { icon: 'play', disabled: running || (A.mode === 'apply' && (!A.confirm || !can('admin'))) }),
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
              modeName(job.mode),
              'por ' + job.actor,
              dur(job.started_at, job.finished_at),
              sum && sum.changed != null && `${sum.ok || 0} ok, ${sum.changed} alterado(s), ${sum.failed || 0} falha(s)`,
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
    search: j => ['#' + j.id, j.playbook, modeName(j.mode), j.actor, ...j.tags].join(' '),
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
          h('b', { class: 'block' }, modeName(j.mode)),
          h('span', { class: 'hint' }, [j.playbook + '.yml', ...j.tags].join(', ')),
        ],
      },
      { name: 'Resultado', sort: j => j.status, cell: jobBadge },
      { name: 'Por', sort: j => j.actor, cell: j => j.actor },
      { name: 'Quando', sort: j => j.started_at, cell: j => h('span', { class: 'muted' }, ago(j.started_at)) },
      {
        name: '',
        cls: 'act',
        cell: j =>
          btn(
            'Ver log',
            () => {
              AS.job = j.id;
              render();
            },
            'sm',
          ),
      },
    ],
  });
  return { node: h('div', { class: 'sections' }, form, logCard, hist), poll: !!running, every: 2000 };
}
