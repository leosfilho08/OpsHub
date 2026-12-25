/* Monitoramento central e Grafana. */
import { api } from '../core/api.js';
import { bars, chart, spark } from '../core/charts.js';
import { h } from '../core/dom.js';
import { ago, bytes, count, dur, engineName, num, pct } from '../core/format.js';
import { render } from '../core/router.js';
import { S, can } from '../core/state.js';
import { dataTable } from '../core/table.js';
import { alertBox, badge, empty, ext, head, kpis, mark, sel, tabsNav } from '../core/ui.js';

const muted = text => h('span', { class: 'muted' }, text);
const orDash = (value, text) => (value != null ? text(value) : muted('—'));

function grafana() {
  const url = S.settings.grafana_url;
  return url
    ? h('iframe', { class: 'graf', src: url, title: 'Grafana', referrerpolicy: 'no-referrer' })
    : empty(
        'Conecte o Grafana',
        'Informe o endereço em Configurações, Plataforma. Para subir Prometheus e Grafana já ligados ao painel, rode `make monitoring-up` na pasta do projeto.',
        can('admin') && h('a', { class: 'btn pri', href: '#/settings/plataforma' }, 'Abrir configurações'),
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
        name: 'Réplicas',
        cell: a => orDash(a.up, up => badge(up === a.total ? 'success' : up ? 'warning' : 'failed', `${up} de ${a.total}`)),
      },
      { name: 'CPU', sort: a => a.cpu ?? -1, cell: a => orDash(a.cpu, v => pct(v)) },
      { name: 'Memória', sort: a => a.mem_mb ?? -1, cell: a => orDash(a.mem_mb, v => Math.round(v) + ' MB') },
      { name: 'Latência', sort: a => a.latency_ms ?? -1, cell: a => orDash(a.latency_ms, v => Math.round(v) + ' ms') },
      { name: 'No ar em 24 h', sort: a => a.uptime_24h ?? -1, cell: a => orDash(a.uptime_24h, v => pct(v)) },
      { name: 'CPU no período', cls: 'spk', cell: a => a.series.length > 0 && spark(a.series, 'cpu') },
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
    up = fixed.filter(a => a.up > 0).length,
    d = m.deploys,
    active = m.alerts.active;
  return h(
    'div',
    {},
    kpis('Resumo do monitoramento', [
      ['Alertas ativos', active.length, active.length ? 'veja abaixo' : 'tudo certo', active.length ? 'bad' : 'ok'],
      ['Aplicações no ar', `${up} de ${fixed.length}`, `${m.apps.length} cadastradas`, up < fixed.length ? 'warn' : ''],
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
    servers(m.servers),
    databases(m.databases),
    deploys(d, m.backups),
  );
}

async function viewMonitoring(parts) {
  const tab = parts[1] === 'grafana' ? 'grafana' : '';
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
        tab ? S.settings.prometheus_url && ext(S.settings.prometheus_url, 'Abrir Prometheus', 'btn') : period,
      ),
      tabsNav(
        'Monitoramento',
        [
          ['#/monitoring', 'Visão central'],
          ['#/monitoring/grafana', 'Grafana'],
        ],
        '#/monitoring' + (tab && '/' + tab),
      ),
      tab ? grafana() : await central(hours),
    ),
    ...(!tab && { poll: true, every: 15000 }),
  };
}

export { viewMonitoring };
