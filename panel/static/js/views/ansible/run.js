/* Ansible: aba Executar (validar, simular, aplicar e acompanhar). */
import { act, api, saveText } from '../../core/api.js';
import { h } from '../../core/dom.js';
import { ago, dur } from '../../core/format.js';
import { render } from '../../core/router.js';
import { can } from '../../core/state.js';
import { badge, btn, copy, empty, field } from '../../core/ui.js';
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
  ['check', 'Simular (--check)', 'Mostra o que MUDARIA, sem mudar nada.'],
  ['apply', 'Aplicar', 'Executa de verdade. Somente administrador.'],
];

function logView(job) {
  const pre = h('pre', { class: 'log', style: 'max-height:460px' });
  pre.textContent = job.log || '(sem saída ainda)';
  if (job.status === 'running')
    requestAnimationFrame(() => {
      pre.scrollTop = pre.scrollHeight;
    });
  return pre;
}

export async function tabExecutar(cfg) {
  const A = AS.apply;
  const list = await api('GET', '/api/ansible/jobs');
  const sel = AS.job || (list.jobs[0] && list.jobs[0].id);
  let job = null;
  if (sel) {
    job = await api('GET', `/api/ansible/jobs/${sel}`);
  }
  const running = list.running || (job && job.status === 'running');
  const SB = { running: 'running', success: 'success', failed: 'failed', cancelled: 'skipped', timeout: 'failed', drift: 'warning' },
    SL = {
      running: 'rodando',
      success: 'ok',
      failed: 'falhou',
      cancelled: 'cancelada',
      timeout: 'tempo esgotado',
      drift: 'mudanças pendentes',
    };
  const modeBox = h(
    'div',
    { class: 'grid g2' },
    MODES.filter(m => m[0] !== 'apply' || can('admin')).map(([k, l, d]) =>
      h(
        'label',
        { class: 'card opt' + (A.mode === k ? ' on' : '') },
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
  const form = h(
    'div',
    { class: 'card' },
    h('h2', {}, 'Executar o Ansible'),
    h(
      'div',
      { class: 'row' },
      h('label', { class: 'muted' }, 'Playbook'),
      h(
        'select',
        {
          onchange: e => {
            A.playbook = e.target.value;
            render();
          },
        },
        [
          ['site', 'site.yml — configurar tudo'],
          ['update', 'update.yml — atualizar o OpsHub (com rollback)'],
        ].map(([k, l]) => h('option', { value: k, selected: A.playbook === k }, l)),
      ),
    ),
    modeBox,
    upd &&
      h(
        'div',
        { class: 'form', style: 'margin-top:8px' },
        field(
          'Versão (tag, branch ou commit)',
          h('input', {
            value: A.version || cfg.values.panel_repo_version,
            oninput: e => {
              A.version = e.target.value.trim();
            },
            class: 'mono',
          }),
        ),
        h(
          'label',
          { class: 'opt' },
          h('input', {
            type: 'checkbox',
            checked: A.restore_db,
            style: 'width:auto',
            onchange: e => {
              A.restore_db = e.target.checked;
            },
          }),
          'Se falhar, restaurar também o banco do painel do backup feito antes (padrão: só o código)',
        ),
      ),
    !upd &&
      A.mode !== 'ping' &&
      A.mode !== 'syntax' &&
      h(
        'details',
        {},
        h('summary', { class: 'muted' }, 'Limitar a partes (opcional)'),
        h(
          'div',
          { class: 'row', style: 'flex-wrap:wrap;margin:8px 0' },
          cfg.tags.map(t =>
            h(
              'label',
              { class: 'chipcheck' },
              h('input', {
                type: 'checkbox',
                checked: A.tags.includes(t),
                onchange: e => {
                  A.tags = e.target.checked ? [...A.tags, t] : A.tags.filter(x => x !== t);
                },
              }),
              TAGLAB[t] || t,
            ),
          ),
        ),
        cfg.inventory.length
          ? h(
              'div',
              { class: 'row', style: 'flex-wrap:wrap' },
              h('span', { class: 'muted' }, 'Só nos servidores:'),
              cfg.inventory.map(s =>
                h(
                  'label',
                  { class: 'chipcheck' },
                  h('input', {
                    type: 'checkbox',
                    checked: A.limit.includes(s.name),
                    onchange: e => {
                      A.limit = e.target.checked ? [...A.limit, s.name] : A.limit.filter(x => x !== s.name);
                    },
                  }),
                  s.name,
                ),
              ),
            )
          : null,
      ),
    dirty() &&
      h(
        'div',
        { class: 'card warnbox', style: 'margin-top:10px' },
        'Há alterações NÃO salvas na configuração — a execução usa a última versão salva.',
      ),
    A.mode === 'apply' &&
      h(
        'label',
        { class: 'row warnbox card', style: 'color:inherit;margin-top:10px' },
        h('input', {
          type: 'checkbox',
          checked: A.confirm,
          style: 'width:auto',
          onchange: e => {
            A.confirm = e.target.checked;
            render();
          },
        }),
        h('span', {}, 'Entendo que isto muda os servidores de verdade. Já simulei antes e revisei o resultado.'),
      ),
    !cfg.binary &&
      h(
        'div',
        { class: 'card badbox', style: 'margin-top:10px' },
        'O Ansible não está instalado na máquina do painel. Instale com ',
        h('code', {}, 'sudo apt install -y ansible'),
        ' e recarregue.',
      ),
    h(
      'div',
      { class: 'row', style: 'margin-top:12px' },
      can('dev') &&
        btn(
          running ? 'Já há uma execução em andamento' : MODES.find(m => m[0] === A.mode)[1],
          async e => {
            const b = e.target;
            b.disabled = true;
            const r = await act(
              () =>
                api('POST', '/api/ansible/start', {
                  mode: A.mode,
                  playbook: A.playbook,
                  tags: A.playbook === 'site' ? A.tags : [],
                  limit: A.playbook === 'site' ? A.limit : [],
                  ...(upd ? { version: A.version || cfg.values.panel_repo_version, restore_db: A.restore_db } : {}),
                }),
              'Execução iniciada',
            );
            b.disabled = false;
            if (r) {
              AS.job = r.id;
              A.confirm = false;
              render();
            }
          },
          'pri',
          { disabled: running || (A.mode === 'apply' && !A.confirm) || (A.mode === 'apply' && !can('admin')) },
        ),
      running &&
        can('dev') &&
        job &&
        btn(
          'Cancelar execução',
          async () => {
            if (await act(() => api('POST', `/api/ansible/jobs/${job.id}/cancel`), 'Cancelando…')) render();
          },
          'dan',
        ),
    ),
  );
  const logCard =
    job &&
    h(
      'div',
      { class: 'card' },
      h(
        'div',
        { class: 'row' },
        h('b', {}, `Execução #${job.id}`),
        badge(SB[job.status] || 'skipped', SL[job.status] || job.status),
        h('span', { class: 'muted' }, `${job.playbook}.yml · ${job.mode} · por ${job.actor} · ${dur(job.started_at, job.finished_at)}`),
        job.summary &&
          job.summary.changed != null &&
          h(
            'span',
            { class: 'muted' },
            `· ${job.summary.ok || 0} ok, ${job.summary.changed} alterado(s), ${job.summary.failed || 0} falha(s)`,
          ),
      ),
      logView(job),
      h(
        'div',
        { class: 'row logtools', style: 'margin-top:8px' },
        btn('Copiar', () => copy(job.log || ''), 'sm'),
        btn('Baixar', () => saveText(`ansible-${job.id}.log`, job.log || ''), 'sm'),
      ),
    );
  const hist = h(
    'div',
    { class: 'card' },
    h('h3', {}, 'Histórico'),
    list.jobs.length
      ? h(
          'table',
          {},
          h(
            'thead',
            {},
            h(
              'tr',
              {},
              ['#', 'Quando', 'O quê', 'Por', 'Resultado'].map(x => h('th', {}, x)),
            ),
          ),
          h(
            'tbody',
            {},
            list.jobs.map(j =>
              h(
                'tr',
                {
                  class: j.id === sel ? 'selrow' : '',
                  style: 'cursor:pointer',
                  onclick: () => {
                    AS.job = j.id;
                    render();
                  },
                },
                h('td', {}, '#' + j.id),
                h('td', {}, ago(j.started_at)),
                h('td', {}, `${j.playbook} · ${j.mode}` + (j.tags.length ? ' · ' + j.tags.join(',') : '')),
                h('td', {}, j.actor),
                h('td', {}, badge(SB[j.status] || 'skipped', SL[j.status] || j.status)),
              ),
            ),
          ),
        )
      : empty('Nenhuma execução ainda.'),
  );
  return { node: h('div', {}, form, logCard, hist), poll: !!running, every: 2000 };
}
