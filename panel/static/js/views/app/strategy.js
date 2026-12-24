/* Tipo da aplicação, estratégia de deploy, execuções de cron e previews de Pull Request. */
import { act, api } from '../../core/api.js';
import { fill, h } from '../../core/dom.js';
import { dur, when } from '../../core/format.js';
import { go, render } from '../../core/router.js';
import { EXTRA, can, staff } from '../../core/state.js';
import { ask, badge, btn, chk, empty, field, modal, sel, toast } from '../../core/ui.js';

EXTRA.tabs = a => [
  ...(a.preview_of ? [] : [['deploy', 'Tipo e estratégia']]),
  ...(a.kind === 'cron' ? [['jobs', 'Execuções']] : []),
  ...(a.kind === 'web' && !a.preview_of ? [['previews', 'Previews de PR']] : []),
  ...(can('admin') && a.kind !== 'cron' ? [['terminal', 'Terminal']] : []),
];

EXTRA.handlers.deploy = async a => {
  const f = {},
    dis = !can('dev'),
    clients = can('dev') ? await api('GET', '/api/clients').catch(() => []) : [],
    ro = a.rollout || {};
  const kindInfo = {
    web: 'Aplicação com porta e health check (site, API).',
    worker: 'Processo contínuo sem porta (consumidor de fila). O painel acompanha pelo estado do container.',
    cron: 'Roda no horário agendado e termina. Histórico e alerta de falha.',
    compose: 'Vários containers descritos no docker-compose.yml do repositório. Veja a aba Serviços.',
  };
  const info = h('p', { class: 'muted' }, kindInfo[a.kind]);
  const kind = (f.kind = sel(
    [
      ['web', 'Web (porta + health check)'],
      ['worker', 'Worker (processo em segundo plano)'],
      ['cron', 'Cron job (agendado)'],
      ['compose', 'Docker Compose (vários serviços)'],
    ],
    a.kind,
    dis,
  ));
  const sched = (f.schedule = h('input', { value: a.schedule || '', class: 'mono', placeholder: '*/15 * * * *', disabled: dis })),
    schedHint = h('div', { class: 'muted', style: 'font-size:12px' });
  const run = (f.run_command = h('input', { value: a.run_command || '', class: 'mono', placeholder: 'node worker.js', disabled: dis }));
  let t;
  const prev = async () => {
    clearTimeout(t);
    t = setTimeout(async () => {
      if (!sched.value.trim()) return fill(schedHint);
      const r = await api('POST', '/api/cron/preview', { expr: sched.value }).catch(() => null);
      if (!r) return;
      fill(schedHint, r.ok ? `${r.text}. Próximas: ${r.next.join(' · ')}` : '⚠ ' + r.error);
    }, 300);
  };
  sched.oninput = prev;
  prev();
  const strat = (f.strategy = sel(
    [
      ['rolling', 'Rolling — atualiza as réplicas uma a uma (padrão)'],
      ['canary', 'Canário — a versão nova recebe tráfego aos poucos'],
      ['bluegreen', 'Blue-green — sobe a nova ao lado e troca de uma vez'],
    ],
    a.strategy,
    dis,
  ));
  const R = {};
  const rin = (k, label, v, hint, type) =>
    field(label + (hint ? ' — ' + hint : ''), (R[k] = h('input', { value: v ?? '', type: type || 'number', disabled: dis })));
  const rollBox = h(
    'div',
    { class: 'form', style: 'margin-top:10px' },
    rin('steps', 'Etapas de tráfego (%)', (ro.steps || [10, 50]).join(','), 'ex.: 10,50 = 10% depois 50% e então 100%', 'text'),
    rin('step_seconds', 'Segundos por etapa', ro.step_seconds),
    rin('probes', 'Requisições de teste por etapa', ro.probes),
    rin('max_error_pct', 'Erro máximo (%)', ro.max_error_pct, 'acima disso o deploy é cancelado'),
    rin('max_latency_ms', 'Latência máxima p95 (ms)', ro.max_latency_ms),
    rin('hold_seconds', 'Observação final (s)', ro.hold_seconds),
    rin('probe_path', 'Caminho testado', ro.probe_path || '', 'vazio = health check', 'text'),
  );
  const webOnly = h('div', {}, field('Estratégia de deploy', strat), rollBox, h('p', { class: 'muted', id: 'sinfo' }));
  const cronOnly = h('div', {}, field('Agenda (formato cron: minuto hora dia mês dia-da-semana)', sched), schedHint);
  const run_ = h('div', {}, field('Comando de execução (vazio = padrão do Dockerfile)', run));
  const refresh = () => {
    const k = kind.value;
    info.textContent = kindInfo[k];
    webOnly.style.display = k === 'web' ? '' : 'none';
    cronOnly.style.display = k === 'cron' ? '' : 'none';
    run_.style.display = k === 'web' || k === 'compose' ? 'none' : '';
    rollBox.style.display = strat.value === 'rolling' ? 'none' : '';
    webOnly.querySelector('#sinfo').textContent = {
      rolling: 'Rolling é o mais simples e usa menos recursos.',
      canary:
        'Canário sobe um container temporário, mede erros e latência a cada etapa e só então publica. Com domínio e proxy ativos o tráfego é dividido de verdade; sem eles, o painel testa a versão nova diretamente e registra isso.',
      bluegreen: 'Blue-green sobe a versão nova ao lado, valida e só então troca. Usa o dobro de recursos durante o deploy.',
    }[strat.value];
  };
  kind.onchange = strat.onchange = refresh;
  const client = (f.client_id = sel([['', '(nenhum)'], ...clients.map(c => [c.id, c.name])], a.client_id || '', dis));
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
    if (await act(() => api('PATCH', `/api/apps/${a.id}`, b), 'Salvo — vale a partir do próximo deploy')) render();
  };
  const node = h(
    'div',
    { class: 'grid g2' },
    h(
      'div',
      { class: 'card' },
      h('h2', {}, 'Tipo da aplicação'),
      field('Tipo', kind),
      info,
      webOnly,
      cronOnly,
      run_,
      can('dev') && h('div', { class: 'row', style: 'margin-top:14px' }, btn('Salvar', save, 'pri')),
    ),
    h(
      'div',
      { class: 'card' },
      h('h2', {}, 'Cliente'),
      h(
        'p',
        { class: 'muted' },
        'Associe a aplicação a um cliente para a página de status pública e o relatório de uso. Cadastre clientes no menu Clientes.',
      ),
      field('Cliente', client),
      clients.length === 0 && h('p', { class: 'muted' }, 'Nenhum cliente cadastrado ainda.'),
    ),
  );
  refresh();
  return { node };
};

EXTRA.handlers.jobs = async a => {
  const j = await api('GET', `/api/apps/${a.id}/jobs`);
  const showLog = async rid => {
    const r = await api('GET', '/api/jobs/runs/' + rid);
    modal(
      `Execução #${rid} — ${r.status}`,
      h('pre', { class: 'log', style: 'max-height:60vh;overflow:auto' }, r.log || '(sem saída)'),
      null,
    );
  };
  const node = h(
    'div',
    {},
    h(
      'div',
      { class: 'card', style: 'margin-bottom:14px' },
      h(
        'div',
        { class: 'row', style: 'flex-wrap:wrap;gap:18px' },
        h(
          'div',
          {},
          h('div', { class: 'muted' }, 'Agenda'),
          h('b', { class: 'mono' }, j.schedule || '—'),
          h('div', { class: 'muted' }, j.text),
        ),
        h('div', {}, h('div', { class: 'muted' }, 'Próxima execução'), h('b', {}, j.next || '—')),
        h('div', {}, h('div', { class: 'muted' }, 'Comando'), h('b', { class: 'mono' }, j.command || '(padrão da imagem)')),
        can('dev') &&
          btn(
            '▶ Executar agora',
            async () => {
              if (await act(() => api('POST', `/api/apps/${a.id}/jobs/run`), 'Execução iniciada')) setTimeout(render, 800);
            },
            'pri right',
          ),
      ),
    ),
    h(
      'div',
      { class: 'card' },
      h('h2', {}, 'Execuções'),
      j.runs.length
        ? h(
            'table',
            {},
            h(
              'thead',
              {},
              h(
                'tr',
                {},
                ['#', 'Origem', 'Resultado', 'Início', 'Duração', ''].map(x => h('th', {}, x)),
              ),
            ),
            h(
              'tbody',
              {},
              j.runs.map(r =>
                h(
                  'tr',
                  {},
                  h('td', {}, r.id),
                  h('td', {}, r.trigger === 'schedule' ? 'agenda' : r.trigger),
                  h('td', {}, badge(r.status)),
                  h('td', { class: 'muted' }, when(r.started_at)),
                  h('td', {}, dur(r.started_at, r.finished_at)),
                  h('td', {}, h('button', { class: 'btn sm', onclick: () => showLog(r.id) }, 'Ver log')),
                ),
              ),
            ),
          )
        : empty('Nenhuma execução ainda. Faça um deploy e aguarde a agenda, ou clique em Executar agora.'),
      h('p', { class: 'muted' }, 'Falhas geram alerta e notificação (evento job.failed).'),
    ),
  );
  return { node, poll: j.runs.some(r => r.status === 'running') };
};

EXTRA.handlers.previews = async a => {
  const d = await api('GET', `/api/apps/${a.id}/previews`),
    s = d.settings,
    f = {},
    dis = !can('dev');
  const [cmt, cmtI] = chk('Comentar a URL no Pull Request', s.comment, dis),
    [en, enI] = chk('Criar um preview para cada Pull Request aberto', s.enabled, dis);
  const cfg = h(
    'div',
    { class: 'card' },
    h('h2', {}, 'Ambientes de preview'),
    h(
      'p',
      { class: 'muted' },
      'Cada Pull Request aberto ganha uma cópia temporária da aplicação, com URL própria, atualizada a cada push e removida quando o PR fecha. PRs de forks são ignorados por segurança.',
    ),
    !s.github_ok &&
      h(
        'div',
        { class: 'card warnbox' },
        'Precisa de um repositório do GitHub e do token (menu GitHub). Para resposta instantânea, marque o evento “Pull requests” no webhook (veja Configuração).',
      ),
    en,
    h(
      'div',
      { class: 'form', style: 'margin-top:10px' },
      field('Máximo de previews simultâneos', (f.max = h('input', { type: 'number', min: 1, max: 20, value: s.max, disabled: dis }))),
      field('Memória de cada preview', (f.memory = h('input', { value: s.memory, disabled: dis }))),
      field('CPUs de cada preview', (f.cpus = h('input', { value: s.cpus, disabled: dis }))),
      field(
        'Banco próprio por preview',
        (f.db = sel(
          [
            ['', 'Não (não liga o banco de produção)'],
            ['postgres', 'PostgreSQL novo e vazio'],
            ['mysql', 'MySQL novo e vazio'],
            ['mariadb', 'MariaDB novo e vazio'],
            ['mongo', 'MongoDB novo e vazio'],
            ['redis', 'Redis novo'],
          ],
          s.db,
          dis,
        )),
      ),
      can('admin') &&
        field(
          'Domínio base (opcional, ex.: preview.empresa.com.br)',
          (f.base = h('input', { value: s.base_domain || '', placeholder: 'sem domínio = porta local' })),
        ),
    ),
    cmt,
    h(
      'p',
      { class: 'muted' },
      'Variáveis com endereço de banco (postgres://…) NÃO são copiadas para o preview: ele nunca fala com o banco de produção. Com domínio base, o DNS curinga (*.dominio) deve apontar para este servidor.',
    ),
    can('dev') &&
      h(
        'div',
        { class: 'row', style: 'margin-top:12px' },
        btn(
          'Salvar',
          async () => {
            const b = {
              enabled: enI.checked,
              max: Number(f.max.value),
              memory: f.memory.value,
              cpus: f.cpus.value,
              db: f.db.value,
              comment: cmtI.checked,
            };
            if (f.base) b.base_domain = f.base.value;
            if (await act(() => api('PUT', `/api/apps/${a.id}/previews`, b), 'Salvo')) render();
          },
          'pri',
        ),
        btn('Sincronizar agora', async () => {
          const r = await act(() => api('POST', `/api/apps/${a.id}/previews/sync`));
          if (r) {
            toast(
              `${r.created.length} criado(s), ${r.updated.length} atualizado(s), ${r.removed.length} removido(s)` +
                (r.skipped.length ? `, ${r.skipped.length} ignorado(s)` : ''),
            );
            setTimeout(render, 500);
          }
        }),
      ),
  );
  const list = h(
    'div',
    { class: 'card' },
    h('h2', {}, 'Previews ativos'),
    d.previews.length
      ? h(
          'table',
          {},
          h(
            'thead',
            {},
            h(
              'tr',
              {},
              ['PR', 'Título', 'Estado', 'URL', ''].map(x => h('th', {}, x)),
            ),
          ),
          h(
            'tbody',
            {},
            d.previews.map(p =>
              h(
                'tr',
                {},
                h('td', {}, '#' + p.pr),
                h('td', {}, p.title),
                h(
                  'td',
                  {},
                  p.running ? badge('running') : p.last ? badge(p.last.status) : badge('pending', 'aguardando'),
                  p.commit && h('span', { class: 'muted mono' }, ' ' + p.commit),
                ),
                h('td', {}, p.published ? h('a', { href: p.url, target: '_blank', rel: 'noopener' }, p.url) : '—'),
                h(
                  'td',
                  {},
                  h('a', { class: 'btn sm', href: '#/apps/' + p.id }, 'Abrir'),
                  ' ',
                  can('dev') &&
                    h(
                      'button',
                      {
                        class: 'btn sm dan',
                        onclick: async () => {
                          if ((await ask('Remover este preview?')) && (await act(() => api('DELETE', '/api/previews/' + p.id), 'Removido')))
                            render();
                        },
                      },
                      'Remover',
                    ),
                ),
              ),
            ),
          ),
        )
      : empty('Nenhum preview. Abra um Pull Request no repositório ou clique em Sincronizar agora.'),
  );
  return { node: h('div', { class: 'grid' }, cfg, list), poll: d.previews.some(p => p.running) };
};

EXTRA.pipelineExtras = (d, a) => {
  const out = [];
  if (d.rollout && d.rollout.length)
    out.push(
      h(
        'div',
        { class: 'card', style: 'margin-bottom:12px' },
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
    const box = h('div', { class: 'card diag', style: 'margin-bottom:12px' });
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
                g.fix.map(x => h('li', {}, x)),
              ),
            )
          : null,
        g.evidence && g.evidence.length
          ? h(
              'details',
              {},
              h('summary', { class: 'muted' }, 'Trechos do log que levaram a esta conclusão'),
              h('pre', { class: 'log' }, g.evidence.join('\n')),
            )
          : null,
        g.hint && h('p', { class: 'muted' }, g.hint),
        g.category === 'rede' &&
          staff('dev') &&
          h('button', { class: 'btn sm', onclick: e => EXTRA.netCheck(a, e.target) }, '⌁ Testar conexão do repositório'),
        g.last_good &&
          staff('dev') &&
          h('button', { class: 'btn sm', onclick: () => go(`#/apps/${a.id}/versions`) }, '↶ Ver versões para rollback'),
        g.ai
          ? h(
              'div',
              { class: 'card', style: 'margin-top:10px' },
              h('b', {}, 'Análise assistida ' + (g.ai.model ? `(${g.ai.model})` : '')),
              h('p', { style: 'white-space:pre-wrap' }, g.ai.text),
              h('div', { class: 'muted', style: 'font-size:12px' }, 'Segredos foram removidos do log antes do envio.'),
            )
          : staff('dev') &&
              h(
                'button',
                {
                  class: 'btn sm',
                  style: 'margin-left:6px',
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
