/* Tipo da aplicação, estratégia de deploy, execuções de cron e previews de Pull Request. */
import { act, api } from '../../core/api.js';
import { fill, h } from '../../core/dom.js';
import { ago, count, dur, when } from '../../core/format.js';
import { linked } from '../../core/places.js';
import { go, render } from '../../core/router.js';
import { EXTRA, can, staff } from '../../core/state.js';
import { dataTable } from '../../core/table.js';
import { confirmBreaks } from '../org/network.js';
import { alertBox, ask, badge, btn, empty, ext, field, item, kpis, mark, menu, modal, section, sel, toast, toggle } from '../../core/ui.js';

EXTRA.tabs = a => [
  ...(a.kind === 'web' && !a.preview_of ? [['previews', 'Prévias']] : []),
  ...(can('admin') && a.kind !== 'cron' ? [['terminal', 'Terminal']] : []),
];

const KIND_INFO = {
  web: 'Site ou API: tem porta e health check.',
  worker: 'Processo contínuo sem porta, como um consumidor de fila. O painel acompanha o container.',
  cron: 'Roda no horário marcado e termina. Tem histórico e aviso de falha.',
  compose: 'Vários containers descritos no docker-compose.yml do repositório. Veja a aba Serviços.',
};
const STRATEGY_INFO = {
  rolling: 'O mais simples, e usa menos recursos.',
  canary:
    'Mede erros e latência a cada etapa e só então publica. Com domínio e proxy ligados o tráfego é dividido de verdade; sem eles, o painel testa a versão nova direto e registra isso.',
  bluegreen: 'Sobe a versão nova ao lado, valida e troca. Usa o dobro de recursos durante o deploy.',
};

EXTRA.handlers.deploy = async a => {
  const f = {},
    dis = !can('dev'),
    clients = can('dev') ? await api('GET', '/api/clients').catch(() => []) : [],
    ro = a.rollout || {};
  const kind = (f.kind = sel(
    [
      ['web', 'Web'],
      ['worker', 'Worker'],
      ['cron', 'Tarefa agendada (cron)'],
      ['compose', 'Docker Compose'],
    ],
    a.kind,
    dis,
  ));
  const info = h('p', { class: 'hint mt2' });
  const sched = (f.schedule = h('input', { value: a.schedule || '', class: 'mono', placeholder: '*/15 * * * *', disabled: dis })),
    schedHint = h('div', { class: 'hint mt2', role: 'status' });
  const run = (f.run_command = h('input', { value: a.run_command || '', class: 'mono', placeholder: 'node worker.js', disabled: dis }));
  let t;
  const prev = async () => {
    clearTimeout(t);
    t = setTimeout(async () => {
      if (!sched.value.trim()) return fill(schedHint);
      const r = await api('POST', '/api/cron/preview', { expr: sched.value }).catch(() => null);
      if (!r) return;
      fill(schedHint, r.ok ? `${r.text}. Próximas: ${r.next.join(' · ')}` : mark('bad', r.error));
    }, 300);
  };
  sched.oninput = prev;
  prev();
  const strat = (f.strategy = sel(
    [
      ['rolling', 'Uma réplica por vez (padrão)'],
      ['canary', 'Canário: a versão nova recebe tráfego aos poucos'],
      ['bluegreen', 'Blue-green: sobe ao lado e troca de uma vez'],
    ],
    a.strategy,
    dis,
  ));
  const R = {};
  const rin = (k, label, v, hint, type) =>
    field(label, (R[k] = h('input', { value: v ?? '', type: type || 'number', disabled: dis })), '', hint);
  const rollBox = h(
    'div',
    { class: 'form mt4' },
    rin('steps', 'Etapas de tráfego (%)', (ro.steps || [10, 50]).join(','), '10,50 leva 10%, depois 50% e então tudo.', 'text'),
    rin('step_seconds', 'Segundos por etapa', ro.step_seconds),
    rin('probes', 'Requisições de teste por etapa', ro.probes),
    rin('max_error_pct', 'Erro máximo (%)', ro.max_error_pct, 'Acima disso o deploy é cancelado.'),
    rin('max_latency_ms', 'Latência máxima p95 (ms)', ro.max_latency_ms),
    rin('hold_seconds', 'Observação final (s)', ro.hold_seconds),
    rin('probe_path', 'Caminho testado', ro.probe_path || '', 'Vazio usa o health check.', 'text'),
  );
  const stratInfo = h('p', { class: 'hint mt2' });
  const webOnly = section(
    'Estratégia de deploy',
    'Como a versão nova assume o lugar da antiga.',
    field('Estratégia', strat),
    stratInfo,
    rollBox,
  );
  const cronOnly = h(
    'div',
    { class: 'mt4' },
    field('Agenda', sched, '', 'Formato cron: minuto, hora, dia, mês e dia da semana.'),
    schedHint,
  );
  const runOnly = h('div', { class: 'mt4' }, field('Comando', run, '', 'Vazio usa o do Dockerfile.'));
  const refresh = () => {
    const k = kind.value;
    info.textContent = KIND_INFO[k];
    webOnly.hidden = k !== 'web';
    cronOnly.hidden = k !== 'cron';
    runOnly.hidden = k === 'web' || k === 'compose';
    rollBox.hidden = strat.value === 'rolling';
    stratInfo.textContent = STRATEGY_INFO[strat.value];
  };
  kind.onchange = strat.onchange = refresh;
  const client = (f.client_id = sel([['', 'Nenhuma'], ...clients.map(c => [c.id, c.name])], a.client_id || '', dis));
  const save = async () => {
    const b = {
      kind: kind.value,
      run_command: run.value,
      schedule: kind.value === 'cron' ? sched.value : '',
      client_id: client.value ? Number(client.value) : null,
    };
    if (kind.value === 'web') {
      b.strategy = strat.value;
      b.rollout = {
        steps: R.steps.value
          .split(',')
          .map(x => Number(x.trim()))
          .filter(Boolean),
        step_seconds: Number(R.step_seconds.value),
        probes: Number(R.probes.value),
        max_error_pct: Number(R.max_error_pct.value),
        max_latency_ms: Number(R.max_latency_ms.value),
        hold_seconds: Number(R.hold_seconds.value),
        ...(R.probe_path.value ? { probe_path: R.probe_path.value } : {}),
      };
    }
    await confirmBreaks(
      force => api('PATCH', `/api/apps/${a.id}`, { ...b, force }),
      () => {
        toast('Salvo. Vale a partir do próximo deploy');
        render();
      },
      'Mudar mesmo assim',
    );
  };
  const node = h(
    'div',
    { class: 'sections' },
    section('Tipo da aplicação', 'Define o que o painel espera do container.', field('Tipo', kind), info, cronOnly, runOnly),
    webOnly,
    section(
      'Organização',
      'Quem é dela passa a ver a aplicação, que também entra na página de status, no relatório de uso e na rede dela.',
      field('Organização', client),
      clients.length === 0 &&
        h('p', { class: 'hint mt2' }, 'Nenhuma cadastrada. Elas ficam em ', h('a', { href: '#/clients' }, 'Organizações'), '.'),
    ),
    can('dev') &&
      h('div', { class: 'savebar' }, h('span', { class: 'hint grow' }, 'Vale a partir do próximo deploy.'), btn('Salvar', save, 'pri')),
  );
  refresh();
  return { node };
};

EXTRA.handlers.jobs = async a => {
  const j = await api('GET', `/api/apps/${a.id}/jobs`);
  const showLog = async rid => {
    const r = await api('GET', '/api/jobs/runs/' + rid);
    modal(`Execução #${rid}`, h('pre', { class: 'log' }, r.log || '(sem saída)'), null, null, 'wide');
  };
  const start = async () => {
    if (await act(() => api('POST', `/api/apps/${a.id}/jobs/run`), 'Execução iniciada')) setTimeout(render, 800);
  };
  const node = h(
    'div',
    {},
    kpis('Agenda', [
      ['Agenda', j.text || '—', j.schedule],
      ['Próxima execução', j.next || '—'],
      ['Última', j.runs.length ? ago(j.runs[0].started_at) : 'nunca'],
    ]),
    dataTable({
      key: 'jobs:' + a.id,
      title: 'Execuções',
      rows: j.runs,
      order: [0, 'desc'],
      actions: can('dev') && btn('Executar agora', start, 'pri sm'),
      columns: [
        {
          name: 'Execução',
          sort: r => r.id,
          cell: r => [h('b', {}, '#' + r.id), h('div', { class: 'hint' }, r.trigger === 'schedule' ? 'pela agenda' : r.trigger)],
        },
        { name: 'Resultado', sort: r => r.status, cell: r => badge(r.status) },
        { name: 'Início', sort: r => r.started_at, cell: r => when(r.started_at) },
        { name: 'Duração', cell: r => dur(r.started_at, r.finished_at) },
        { name: '', cls: 'act', cell: r => btn('Ver log', () => showLog(r.id), 'sm') },
      ],
      none: empty('Nenhuma execução ainda', 'Aguarde a agenda ou execute agora.', can('dev') && btn('Executar agora', start, 'pri')),
    }),
    h('p', { class: 'hint mt3' }, 'Uma falha gera alerta e aviso.'),
  );
  return { node, poll: j.runs.some(r => r.status === 'running') };
};

EXTRA.handlers.previews = async a => {
  const d = await api('GET', `/api/apps/${a.id}/previews`),
    s = d.settings,
    f = {},
    dis = !can('dev');
  const [enRow, en] = toggle('Criar uma prévia para cada Pull Request', 'Atualizada a cada push e removida quando o PR fecha.', s.enabled, {
      disabled: dis,
    }),
    [cmtRow, cmt] = toggle('Comentar o endereço no Pull Request', null, s.comment, { disabled: dis });
  const I = (k, value, more) => (f[k] = h('input', { value: value ?? '', disabled: dis, ...more }));
  f.db = sel(
    [
      ['', 'Não ligar nenhum banco'],
      ['postgres', 'PostgreSQL novo e vazio'],
      ['mysql', 'MySQL novo e vazio'],
      ['mariadb', 'MariaDB novo e vazio'],
      ['mongo', 'MongoDB novo e vazio'],
      ['redis', 'Redis novo'],
    ],
    s.db,
    dis,
  );
  const save = async () => {
    const b = {
      enabled: en.checked,
      max: Number(f.max.value),
      memory: f.memory.value,
      cpus: f.cpus.value,
      db: f.db.value,
      comment: cmt.checked,
    };
    if (f.base) b.base_domain = f.base.value;
    if (await act(() => api('PUT', `/api/apps/${a.id}/previews`, b), 'Salvo')) render();
  };
  const sync = async () => {
    const r = await act(() => api('POST', `/api/apps/${a.id}/previews/sync`));
    if (!r) return;
    toast(
      [
        count(r.created.length, 'criada', 'criadas'),
        count(r.updated.length, 'atualizada', 'atualizadas'),
        count(r.removed.length, 'removida', 'removidas'),
      ].join(', ') + (r.skipped.length ? ', ' + count(r.skipped.length, 'ignorada', 'ignoradas') : ''),
    );
    setTimeout(render, 500);
  };
  const remove = async p => {
    if ((await ask(`Remover a prévia do PR #${p.pr}?`)) && (await act(() => api('DELETE', '/api/previews/' + p.id), 'Prévia removida')))
      render();
  };
  const list = dataTable({
    key: 'previews:' + a.id,
    title: 'Prévias no ar',
    rows: d.previews,
    actions: can('dev') && btn('Sincronizar', sync, 'sm', { icon: 'refresh' }),
    columns: [
      {
        name: 'Pull Request',
        sort: p => p.pr,
        cell: p => [
          h('a', { href: '#/apps/' + p.id }, h('b', {}, `#${p.pr} ${p.title}`)),
          p.commit && h('div', { class: 'hint mono' }, p.commit),
        ],
      },
      { name: 'Situação', cell: p => (p.running ? badge('running') : p.last ? badge(p.last.status) : badge('pending', 'aguardando')) },
      { name: 'Endereço', cell: p => (p.published ? ext(p.url, p.url) : '—') },
      {
        name: '',
        cls: 'act',
        cell: p =>
          can('dev') &&
          menu(
            'Ações da prévia #' + p.pr,
            item('trash', 'Remover prévia', () => remove(p), { danger: true }),
          ),
      },
    ],
    none: empty('Nenhuma prévia no ar', 'Abra um Pull Request no repositório ou sincronize agora.', can('dev') && btn('Sincronizar', sync)),
  });
  const node = h(
    'div',
    {},
    !s.github_ok &&
      h(
        'div',
        { class: 'mb4' },
        alertBox(
          'warn',
          'Falta conectar o GitHub',
          'As prévias precisam de um repositório do GitHub e do token.',
          h('a', { class: 'btn sm', href: '#/github' }, 'Abrir GitHub e GitLab'),
        ),
      ),
    list,
    h(
      'div',
      { class: 'sections mt6' },
      section('Quando criar', 'PRs vindos de forks são ignorados por segurança.', enRow, cmtRow),
      section(
        'Recursos',
        'Limites de cada cópia temporária.',
        h(
          'div',
          { class: 'form' },
          field('Prévias ao mesmo tempo', I('max', s.max, { type: 'number', min: 1, max: 20 })),
          field('Memória', I('memory', s.memory)),
          field('CPUs', I('cpus', s.cpus)),
        ),
      ),
      section(
        'Dados e endereço',
        'As variáveis com endereço de banco não são copiadas: a prévia nunca fala com o banco de produção.',
        field('Banco próprio', f.db),
        can('admin') &&
          field(
            'Domínio base',
            I('base', s.base_domain, { placeholder: 'preview.empresa.com.br' }),
            '',
            'Vazio usa uma porta local. O DNS curinga (*.dominio) deve apontar para este servidor.',
          ),
      ),
      can('dev') && h('div', { class: 'savebar' }, h('span', { class: 'grow' }), btn('Salvar', save, 'pri')),
    ),
  );
  return { node, poll: d.previews.some(p => p.running) };
};

EXTRA.pipelineExtras = (d, a) => {
  const out = [];
  if (d.rollout && d.rollout.length)
    out.push(
      h(
        'div',
        { class: 'card mb3' },
        h('h3', {}, 'Troca gradual de tráfego'),
        h(
          'table',
          {},
          h(
            'thead',
            {},
            h(
              'tr',
              {},
              ['Etapa', 'Tráfego da versão nova', 'Requisições', 'Erros', 'Latência média', 'p95', 'Resultado'].map(x => h('th', {}, x)),
            ),
          ),
          h(
            'tbody',
            {},
            d.rollout.map(r =>
              h(
                'tr',
                {},
                h('td', {}, r.step),
                h('td', {}, r.weight + '%'),
                h('td', {}, r.probes),
                h('td', {}, `${r.errors} (${r.probes ? Math.round((100 * r.errors) / r.probes) : 0}%)`),
                h('td', {}, Math.round(r.avg_ms) + ' ms'),
                h('td', {}, Math.round(r.p95_ms) + ' ms'),
                h('td', {}, badge(r.ok ? 'success' : 'failed', r.ok ? 'ok' : 'reprovou')),
              ),
            ),
          ),
        ),
      ),
    );
  const g = d.diagnosis;
  if (g && d.status === 'failed') {
    const box = h('div', { class: 'card diag mb3' });
    const paint = g =>
      fill(
        box,
        h(
          'div',
          { class: 'row' },
          h('b', {}, 'Causa provável'),
          h(
            'span',
            { class: 'badge b-' + (g.confidence === 'alta' ? 'success' : g.confidence === 'média' ? 'warning' : 'skipped') },
            'confiança ' + g.confidence,
          ),
          g.stage && h('span', { class: 'muted' }, 'estágio: ' + g.stage),
          g.category && h('span', { class: 'badge b-info' }, g.category),
          g.transient &&
            h(
              'span',
              { class: 'badge b-warning', title: 'Erros de rede costumam ser passageiros; o painel já repete o clone até 3 vezes.' },
              'pode ser passageira',
            ),
        ),
        g.summary && h('p', { class: 'diag-sum' }, g.summary),
        g.first_error &&
          h('div', { class: 'diag-first' }, h('span', { class: 'muted' }, 'Primeira linha de erro'), h('code', {}, g.first_error)),
        h('p', {}, g.cause),
        g.fix && g.fix.length
          ? h(
              'div',
              {},
              h('b', {}, 'Como corrigir'),
              h(
                'ol',
                {},
                g.fix.map(x => h('li', {}, linked(x))),
              ),
            )
          : null,
        g.evidence && g.evidence.length
          ? h(
              'details',
              { class: 'plain' },
              h('summary', { class: 'muted' }, 'Trechos do log que levaram a esta conclusão'),
              h('pre', { class: 'log' }, g.evidence.join('\n')),
            )
          : null,
        g.hint && h('p', { class: 'muted' }, linked(g.hint)),
        g.category === 'rede' &&
          staff('dev') &&
          h('button', { class: 'btn sm', onclick: () => EXTRA.netCheck(a) }, 'Testar conexão do repositório'),
        g.last_good &&
          staff('dev') &&
          h('button', { class: 'btn sm', onclick: () => go(`#/apps/${a.id}/versions`) }, 'Ver versões para rollback'),
        g.ai
          ? h(
              'div',
              { class: 'card mt3' },
              h('b', {}, 'Análise assistida ' + (g.ai.model ? `(${g.ai.model})` : '')),
              h('p', { class: 'pre' }, g.ai.text),
              h('div', { class: 'muted small' }, 'Segredos foram removidos do log antes do envio.'),
            )
          : staff('dev') &&
              h(
                'button',
                {
                  class: 'btn sm ml2',
                  onclick: async e => {
                    const b = e.target;
                    b.disabled = true;
                    b.textContent = 'Consultando IA…';
                    const r = await act(() => api('POST', `/api/deployments/${d.id}/diagnosis`));
                    if (r && r.diagnosis) paint(r.diagnosis);
                    else {
                      b.disabled = false;
                      b.textContent = 'Analisar com IA';
                    }
                  },
                },
                'Analisar com IA',
              ),
      );
    paint(g);
    out.push(box);
  }
  return out.length ? h('div', {}, out) : null;
};
