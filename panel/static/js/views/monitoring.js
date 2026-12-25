/* Monitoramento: visão central e Grafana. A aba Prometheus fica em monitoring/prometheus.js. */
import { api } from '../core/api.js';
import { bars, chart, spark } from '../core/charts.js';
import { h } from '../core/dom.js';
import { ago, bytes, count, dur, engineName, num, pct } from '../core/format.js';
import { render } from '../core/router.js';
import { S, can } from '../core/state.js';
import { dataTable } from '../core/table.js';
import { linked } from '../core/places.js';
import { alertBox, badge, empty, ext, head, kpis, mark, segments, sel, tabsNav } from '../core/ui.js';
import { prometheus } from './monitoring/prometheus.js';

const muted = text => h('span', { class: 'muted' }, text);
const SITUATION = {
  ok: ['success', 'no ar'],
  warn: ['warning', 'parte fora do ar'],
  bad: ['failed', 'fora do ar'],
  wait: ['info', 'aguardando leitura'],
  off: ['skipped', 'sem monitoramento'],
};
const orDash = (value, text) => (value != null ? text(value) : muted('—'));

const BOARDS = [
  ['terabits-overview', 'Aplicações'],
  ['terabits-panel', 'Operação'],
  ['terabits-seguranca-entrega', 'Segurança e entregas'],
];

/** Endereço do dashboard sem os menus do Grafana, no tema do painel. Se o cadastro já aponta para um dashboard, vale o cadastro. */
function boardUrl(base, uid) {
  if (new URL(base).pathname.includes('/d/')) return base;
  const dark = getComputedStyle(document.documentElement).colorScheme !== 'light';
  return `${base.replace(/\/+$/, '')}/d/${uid}?kiosk&theme=${dark ? 'dark' : 'light'}`;
}

async function grafana() {
  const url = S.settings.grafana_url;
  if (!url)
    return empty(
      'Conecte o Grafana',
      'Informe o endereço em Configurações, Plataforma. Para subir Prometheus e Grafana já ligados ao painel, rode `make monitoring-up` na pasta do projeto.',
      can('admin') && h('a', { class: 'btn pri', href: '#/settings/plataforma' }, 'Abrir configurações'),
    );
  const { programs, scrapes } = await api('GET', '/api/monitoring/stack');
  const off = programs.find(p => p.name === 'Grafana' && p.state === 'down'),
    failing = (scrapes || []).filter(s => s.state === 'down'),
    blind = programs.find(p => p.name === 'Prometheus' && p.state === 'down');
  if (off) return alertBox('bad', 'O Grafana não está respondendo', `${off.why} ${off.fix}`);
  const board = BOARDS.some(([id]) => id === sessionStorage.getItem('tb_board')) ? sessionStorage.getItem('tb_board') : BOARDS[0][0];
  const frame = h('iframe', { class: 'graf', src: boardUrl(url, board), title: 'Grafana', referrerpolicy: 'no-referrer' });
  const pick = id => {
    sessionStorage.setItem('tb_board', id);
    frame.src = boardUrl(url, id);
  };
  return h(
    'div',
    { class: 'stack' },
    (blind || failing.length > 0) &&
      alertBox(
        'warn',
        'Parte dos gráficos pode aparecer vazia',
        blind
          ? 'O Prometheus não está respondendo, e é ele que alimenta o Grafana.'
          : `O Prometheus não consegue ler: ${failing.map(f => f.name).join(', ')}.`,
        h('a', { class: 'btn', href: '#/monitoring/prometheus' }, 'Ver o motivo'),
      ),
    h('div', { class: 'row between' }, segments('Dashboard', BOARDS, board, pick), ext(url, 'Abrir no Grafana', 'btn')),
    frame,
    h(
      'p',
      { class: 'hint' },
      linked('Se o Grafana pedir login, o usuário é admin e a senha aparece com `./scripts/terabits.sh password`.'),
    ),
  );
}

/** Uso da máquina do painel: valor atual e curva do período. */
function hostCharts({ latest, series }, limits) {
  if (!latest) return empty('Sem dados do servidor ainda', 'A coleta roda a cada 15 segundos e só funciona com o painel em Linux.');
  const mem = r => (100 * r.mem_used_mb) / Math.max(1, r.mem_total_mb),
    disk = r => (100 * r.disk_used_gb) / Math.max(0.01, r.disk_total_gb);
  const points = series.map(r => ({ ...r, mem: mem(r), disk: disk(r) }));
  const box = (name, key, value, detail, unit, bad) =>
    h(
      'div',
      { class: 'metric' },
      h('div', { class: 'row between' }, h('span', { class: 'muted' }, name), h('span', { class: 'hint' }, detail)),
      h('b', { class: bad ? 't-bad' : '' }, value),
      chart(points, key, { unit, max: unit === '%' ? 100 : undefined }),
    );
  return h(
    'div',
    { class: 'metrics' },
    box(
      'CPU',
      'cpu',
      pct(latest.cpu, 0),
      limits.alert_cpu ? `avisa acima de ${limits.alert_cpu}%` : '',
      '%',
      latest.cpu > (limits.alert_cpu || 101),
    ),
    box('Memória', 'mem', pct(mem(latest), 0), `de ${num(latest.mem_total_mb / 1024)} GB`, '%'),
    box('Disco', 'disk', pct(disk(latest), 0), `de ${Math.round(latest.disk_total_gb)} GB`, '%'),
    box('Carga', 'load1', num(latest.load1, 2), 'último minuto', ''),
  );
}

const apps = list =>
  dataTable({
    key: 'mon-apps',
    title: 'Aplicações',
    rows: list,
    search: a => a.name + ' ' + (a.domain || ''),
    placeholder: 'Buscar aplicação',
    none: empty('Nenhuma aplicação ainda'),
    columns: [
      {
        name: 'Nome',
        sort: a => a.name,
        cell: a => [h('a', { class: 'block', href: `#/apps/${a.id}/metrics` }, a.name), a.domain && h('span', { class: 'hint' }, a.domain)],
      },
      {
        name: 'Situação',
        sort: a => ['bad', 'warn', 'wait', 'ok', 'off'].indexOf(a.state),
        cell: a => [badge(...SITUATION[a.state]), a.why && h('span', { class: 'hint block mt1' }, a.why)],
      },
      { name: 'Réplicas', cell: a => orDash(a.up, up => `${up} de ${a.total}`) },
      { name: 'CPU', sort: a => a.cpu ?? -1, cell: a => orDash(a.cpu, v => pct(v)) },
      { name: 'Memória', sort: a => a.mem_mb ?? -1, cell: a => orDash(a.mem_mb, v => Math.round(v) + ' MB') },
      { name: 'Latência', sort: a => a.latency_ms ?? -1, cell: a => orDash(a.latency_ms, v => Math.round(v) + ' ms') },
      { name: 'No ar em 24 h', sort: a => a.uptime_24h ?? -1, cell: a => orDash(a.uptime_24h, v => pct(v)) },
      { name: 'CPU no período', cls: 'spk', cell: a => a.series.length > 0 && spark(a.series, 'cpu') },
    ],
  });

const services = list =>
  list.length > 0 &&
  dataTable({
    key: 'mon-services',
    title: 'Serviços do catálogo',
    rows: list,
    search: s => s.name,
    placeholder: 'Buscar serviço',
    columns: [
      { name: 'Nome', sort: s => s.name, cell: s => h('b', {}, s.name) },
      {
        name: 'Situação',
        sort: s => s.up ?? 2,
        cell: s => [
          badge(...SITUATION[s.up == null ? 'wait' : s.up ? 'ok' : 'bad']),
          s.up === 0 && h('span', { class: 'hint block mt1' }, linked('O container parou. Ligue de novo em Catálogo, Instalados.')),
        ],
      },
      { name: 'CPU', sort: s => s.cpu ?? -1, cell: s => orDash(s.cpu, v => pct(v)) },
      { name: 'Memória', sort: s => s.mem_mb ?? -1, cell: s => orDash(s.mem_mb, v => Math.round(v) + ' MB') },
    ],
  });

const servers = list =>
  dataTable({
    key: 'mon-servers',
    title: 'Servidores',
    rows: list,
    search: s => s.name + ' ' + s.host,
    placeholder: 'Buscar servidor',
    columns: [
      { name: 'Nome', sort: s => s.name, cell: s => h('b', {}, s.name) },
      { name: 'Endereço', cell: s => h('span', { class: 'mono' }, s.host) },
      { name: 'Estado', sort: s => s.status, cell: s => badge(s.status === 'online' ? 'success' : 'failed', s.status) },
      { name: 'Réplicas', sort: s => s.replicas, cell: s => String(s.replicas) },
    ],
  });

const databases = list =>
  dataTable({
    key: 'mon-dbs',
    title: 'Bancos de dados',
    rows: list,
    search: b => b.name + ' ' + b.engine,
    placeholder: 'Buscar banco',
    none: empty('Nenhum banco ainda'),
    columns: [
      {
        name: 'Nome',
        sort: b => b.name,
        cell: b => [h('b', { class: 'block' }, b.name), h('span', { class: 'hint' }, engineName(b.engine))],
      },
      { name: 'Estado', cell: b => orDash(b.up, up => badge(up ? 'success' : 'failed', up ? 'no ar' : 'parado')) },
      { name: 'Memória', sort: b => b.mem_mb ?? -1, cell: b => orDash(b.mem_mb, v => Math.round(v) + ' MB') },
      { name: 'Último backup', cell: b => (b.last_backup ? muted(ago(b.last_backup.created_at)) : badge('warning', 'nunca')) },
    ],
  });

const deploys = (d, backups) =>
  h(
    'section',
    { class: 'mt5' },
    h('h2', { class: 'mb3' }, 'Deploys em 14 dias'),
    bars(d.per_day),
    h('div', { class: 'row mt2 hint' }, mark('ok', 'sucesso'), mark('bad', 'falha')),
    h(
      'p',
      { class: 'hint mt3' },
      `Os backups ocupam ${bytes(backups.total_bytes)}` + (backups.failed_24h ? `, ${backups.failed_24h} com falha nas últimas 24 h` : ''),
    ),
  );

async function central(hours) {
  const m = await api('GET', '/api/monitoring?hours=' + hours);
  const fixed = m.apps.filter(a => a.published && a.kind !== 'cron'), // cron não tem container permanente para estar "no ar"
    up = fixed.filter(a => a.up > 0).length + m.services.filter(s => s.up).length,
    total = fixed.length + m.services.length,
    d = m.deploys,
    active = m.alerts.active;
  return h(
    'div',
    {},
    kpis('Resumo do monitoramento', [
      ['Alertas ativos', active.length, active.length ? 'veja abaixo' : 'tudo certo', active.length ? 'bad' : 'ok'],
      [
        'No ar',
        `${up} de ${total}`,
        [
          count(fixed.length, 'aplicação', 'aplicações'),
          m.services.length && count(m.services.length, 'serviço do catálogo', 'serviços do catálogo'),
        ]
          .filter(Boolean)
          .join(' e '),
        up < total ? 'warn' : '',
      ],
      ['Deploys por dia', num(d.frequency_per_day, 2), `${d.total} em 14 dias, ${pct(d.failure_rate ?? 0)} com falha`],
      [
        'Pipeline médio',
        d.avg_pipeline_s ? num(d.avg_pipeline_s) + ' s' : '—',
        d.mttr_s ? `recuperação média de ${dur(1, 1 + d.mttr_s)}` : count(d.rollbacks, 'rollback', 'rollbacks'),
      ],
    ]),
    active.length > 0 &&
      h(
        'div',
        { class: 'stack' },
        active.map(a =>
          alertBox(a.severity === 'critical' ? 'bad' : 'warn', a.title, [a.detail, 'aberto ' + ago(a.since)].filter(Boolean).join(' · ')),
        ),
      ),
    h('section', { class: 'mt5 mb5' }, h('h2', { class: 'mb3' }, 'Máquina do painel'), hostCharts(m.host, m.thresholds)),
    apps(m.apps),
    services(m.services),
    servers(m.servers),
    databases(m.databases),
    deploys(d, m.backups),
  );
}

async function viewMonitoring(parts) {
  const tab = ['grafana', 'prometheus'].includes(parts[1]) ? parts[1] : '';
  const hours = Number(sessionStorage.getItem('tb_range') || 6);
  const period = sel(
    [
      [1, 'Última hora'],
      [6, 'Últimas 6 horas'],
      [24, 'Último dia'],
      [72, 'Últimos 3 dias'],
    ],
    hours,
    false,
    'Período mostrado',
  );
  period.className = 'w-auto';
  period.onchange = () => {
    sessionStorage.setItem('tb_range', period.value);
    render();
  };
  return {
    node: h(
      'div',
      {},
      head(
        'Monitoramento',
        'Servidores, aplicações, bancos, backups e alertas',
        tab ? tab === 'prometheus' && S.settings.prometheus_url && ext(S.settings.prometheus_url, 'Abrir Prometheus', 'btn') : period,
      ),
      tabsNav(
        'Monitoramento',
        [
          ['#/monitoring', 'Visão central'],
          ['#/monitoring/grafana', 'Grafana'],
          ['#/monitoring/prometheus', 'Prometheus'],
        ],
        '#/monitoring' + (tab && '/' + tab),
      ),
      await (tab === 'grafana' ? grafana() : tab ? prometheus() : central(hours)),
    ),
    ...(tab !== 'grafana' && { poll: true, every: 15000 }),
  };
}

export { viewMonitoring };
