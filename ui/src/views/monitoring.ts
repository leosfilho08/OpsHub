/* Monitoramento: visão central e Grafana. As abas Logs e Prometheus ficam em monitoring/. */
import { api } from '../core/api';
import { bars, chart, spark } from '../core/charts';
import { h } from '../core/dom';
import { ago, bytes, count, dur, engineName, num, pct } from '../core/format';
import { render } from '../core/router';
import { S, can } from '../core/state';
import { dataTable } from '../core/table';
import { alertBox, badge, btn, copy, empty, ext, iconBtn, head, kpis, mark, segments, sel, tabsNav } from '../core/ui';
import { servicesKpi, servicesTable } from './catalog/on-air';
import { logs } from './monitoring/logs';
import { password, powerCard, turnOn } from './monitoring/power';
import { prometheus } from './monitoring/prometheus';
import { visits } from './monitoring/visits';

const muted = text => h('span', { class: 'muted' }, text);
const SITUATION = {
  ok: ['success', 'no ar'],
  warn: ['warning', 'parte fora do ar'],
  bad: ['failed', 'fora do ar'],
  wait: ['info', 'verificando'],
  off: ['skipped', 'sem monitoramento'],
};
const orDash = (value, text) => (value != null ? text(value) : muted('—'));

const BOARDS = [
  ['opsteira-overview', 'Aplicações'],
  ['opsteira-panel', 'Operação'],
  ['opsteira-seguranca-entrega', 'Segurança e entregas'],
];

/** Endereço do dashboard sem os menus do Grafana, no tema do painel. Se o cadastro já aponta para um dashboard, vale o cadastro. */
function boardUrl(base, uid) {
  if (new URL(base).pathname.includes('/d/')) return base;
  const dark = getComputedStyle(document.documentElement).colorScheme !== 'light';
  return `${base.replace(/\/+$/, '')}/d/${uid}?kiosk&theme=${dark ? 'dark' : 'light'}`;
}

const isLocal = url => ['127.0.0.1', 'localhost', '[::1]'].includes(new URL(url).hostname);

/** De outro aparelho, o Grafana desta máquina abre pelo mesmo IP do painel, quando ele está aberto na rede local. */
const grafanaUrl = () => {
  const { grafana_url: url, lan } = S.settings;
  return url && isLocal(url) && lan && lan.grafana && location.hostname === lan.ip ? lan.grafana : url;
};

/** O Prometheus não tem senha, então só abre na máquina do painel. */
const prometheusHere = () => {
  const url = S.settings.prometheus_url;
  return url && (!isLocal(url) || isLocal(location.href));
};

/** Os programas estão no ar, mas o cadastro foi apagado. */
const addressMissing = () =>
  empty(
    'Falta o endereço do Grafana',
    'Ele está ligado, mas o painel não sabe onde.',
    can('admin') && h('a', { class: 'btn pri', href: '#/integrations/monitoramento' }, 'Informar o endereço'),
  );

/** O Grafana só escuta na máquina do painel, de propósito. De outro computador, chega-se nele por um túnel. */
function onlyThere(url) {
  const port = new URL(url).port || '80',
    line = `ssh -L ${port}:127.0.0.1:${port} usuario@${location.hostname}`;
  return h(
    'div',
    {},
    alertBox(
      'info',
      'O Grafana só abre na máquina do painel',
      'Ele não fica exposto na internet. Para ver daqui, rode este comando no seu computador, deixe a janela aberta e abra o Grafana.',
    ),
    h(
      'div',
      { class: 'row nw mt4' },
      h('code', { class: 'grow' }, line),
      iconBtn('copy', 'Copiar comando', () => copy(line)),
    ),
    h('div', { class: 'row mt4' }, ext(url, 'Abrir no Grafana', 'btn'), can('admin') && btn('Ver usuário e senha', password)),
  );
}

async function grafana() {
  const url = grafanaUrl();
  const power = await powerCard(url);
  if (power) return power;
  if (!url) return addressMissing();
  const { programs, scrapes } = await api('GET', '/api/monitoring/stack');
  const off = programs.find(p => p.name === 'Grafana' && p.state === 'down'),
    failing = (scrapes || []).filter(s => s.state === 'down'),
    blind = programs.find(p => p.name === 'Prometheus' && p.state === 'down');
  if (off)
    return alertBox(
      'bad',
      'O Grafana não está respondendo',
      `${off.why} ${off.fix}`,
      can('admin') && isLocal(S.settings.grafana_url) && btn('Ligar', turnOn, 'pri', { icon: 'play' }),
    );
  if (isLocal(url) && !isLocal(location.href)) return onlyThere(url);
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
    // o navegador confia no certificado do painel e do Grafana em separado, e dentro da página ele não pergunta
    url !== S.settings.grafana_url &&
      h('p', { class: 'hint' }, 'Se o quadro aparecer vazio, clique em Abrir no Grafana uma vez e aceite o certificado.'),
    frame,
    can('admin') &&
      h(
        'p',
        { class: 'hint' },
        'Se o Grafana pedir login: ',
        h('button', { type: 'button', class: 'linkish a', onclick: password }, 'ver usuário e senha'),
      ),
  );
}

/** Uso da máquina do painel: valor atual e curva do período. */
function hostCharts({ latest, series }, limits) {
  if (!latest) return empty('Sem dados do servidor ainda', 'A coleta roda a cada 15 segundos e só funciona com o painel em Linux.');
  const mem = r => (100 * r.mem_used_mb) / Math.max(1, r.mem_total_mb),
    disk = r => (100 * r.disk_used_gb) / Math.max(0.01, r.disk_total_gb);
  const points = series.map(r => ({ ...r, mem: mem(r), disk: disk(r) }));
  const box = (name, key, value, detail, unit, bad?) =>
    h(
      'div',
      { class: 'metric' },
      h('div', { class: 'row between' }, h('span', { class: 'muted' }, name), h('span', { class: 'hint' }, detail)),
      h('b', { class: bad ? 't-bad' : '' }, value),
      chart(points, key, { low: true, unit, max: unit === '%' ? 100 : undefined }),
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
    h('h2', { class: 'mb3' }, 'Publicações em 14 dias'),
    bars(d.per_day),
    h('div', { class: 'row mt2 hint' }, mark('ok', 'sucesso'), mark('bad', 'falha')),
    h(
      'p',
      { class: 'hint mt3' },
      `Os backups ocupam ${bytes(backups.total_bytes)}` + (backups.failed_24h ? `, ${backups.failed_24h} com falha nas últimas 24 h` : ''),
    ),
  );

const onAirNote = (total, up, waiting) => {
  const silent = total - up - waiting;
  if (!total) return 'nenhuma publicada';
  return [silent > 0 && `${silent} sem resposta`, waiting > 0 && `${waiting} verificando`].filter(Boolean).join(', ') || 'todas no ar';
};

async function central(hours) {
  const m = await api('GET', '/api/monitoring?hours=' + hours);
  const fixed = m.apps.filter(a => a.published && a.kind !== 'cron'), // cron não tem container permanente para estar "no ar"
    timed = m.apps.filter(a => a.published && a.kind === 'cron').length,
    up = fixed.filter(a => a.up > 0).length,
    waiting = fixed.filter(a => a.state === 'wait').length,
    d = m.deploys,
    active = m.alerts.active;
  return h(
    'div',
    {},
    kpis('Resumo do monitoramento', [
      ['Alertas ativos', active.length, active.length ? 'veja abaixo' : 'tudo certo', active.length ? 'bad' : 'ok'],
      [
        'Aplicações no ar',
        `${up} de ${fixed.length}`,
        onAirNote(fixed.length, up, waiting) + (timed ? `, e ${count(timed, 'agendada', 'agendadas')} à parte` : ''),
        up + waiting < fixed.length ? 'warn' : up ? 'ok' : '',
      ],
      servicesKpi(m.services),
      ['Publicações por dia', num(d.frequency_per_day, 2), `${d.total} em 14 dias, ${pct(d.failure_rate ?? 0)} com falha`],
      [
        'Tempo para publicar',
        d.avg_pipeline_s ? num(d.avg_pipeline_s) + ' s' : '—',
        d.mttr_s ? `recuperação média de ${dur(1, 1 + d.mttr_s)}` : count(d.rollbacks, 'volta de versão', 'voltas de versão'),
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
    servicesTable(m.services, 'mon-services'),
    servers(m.servers),
    databases(m.databases),
    deploys(d, m.backups),
  );
}

const TABS: any[][] = [
  ['acessos', 'Acessos', visits],
  ['logs', 'Logs', logs],
  ['grafana', 'Grafana', grafana],
  ['prometheus', 'Prometheus', prometheus],
];

async function viewMonitoring(parts) {
  const [tab, , show] = TABS.find(([id]) => id === parts[1]) || [''];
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
        !tab && period,
        tab === 'prometheus' && prometheusHere() && ext(S.settings.prometheus_url, 'Abrir Prometheus', 'btn'),
      ),
      tabsNav(
        'Monitoramento',
        [['#/monitoring', 'Visão central'], ...TABS.map(([id, name]) => ['#/monitoring/' + id, name])],
        '#/monitoring' + (tab && '/' + tab),
      ),
      await (show ? show(parts[2]) : central(hours)),
    ),
    ...(['', 'prometheus'].includes(tab) && { poll: true, every: 15000 }),
  };
}

export { viewMonitoring };
