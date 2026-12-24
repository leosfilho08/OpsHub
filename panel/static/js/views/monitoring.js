/* Monitoramento central e Grafana. */
import { api } from '../core/api.js';
import { bars, chart, spark } from '../core/charts.js';
import { h } from '../core/dom.js';
import { ago, bytes } from '../core/format.js';
import { render } from '../core/router.js';
import { S } from '../core/state.js';
import { badge, empty, head } from '../core/ui.js';

async function viewMonitoring(parts) {
  const g = S.settings.grafana_url,
    p = S.settings.prometheus_url,
    tab = parts[1] || 'central';
  const tabs = h(
    'div',
    { class: 'tabs' },
    [
      ['central', 'Visão central'],
      ['grafana', 'Grafana'],
    ].map(([k, l]) => h('a', { href: '#/monitoring/' + (k === 'central' ? '' : k), class: k === tab ? 'on' : '' }, l)),
  );
  if (tab === 'grafana')
    return {
      node: h(
        'div',
        {},
        head(
          'Monitoramento',
          'Dashboards do Grafana',
          p && h('a', { class: 'btn', href: p, target: '_blank', rel: 'noopener' }, 'Abrir Prometheus'),
        ),
        tabs,
        g
          ? h('iframe', { class: 'graf', src: g, title: 'Grafana', referrerpolicy: 'no-referrer' })
          : h(
              'div',
              { class: 'card' },
              h('h2', {}, 'Conecte o Grafana'),
              h(
                'p',
                {},
                'Informe o endereço do Grafana em Configurações (por exemplo http://localhost:3001). Rode "make monitoring-up" para subir Prometheus + Grafana já ligados ao painel.',
              ),
            ),
      ),
    };
  const hours = Number(sessionStorage.getItem('tb_range') || 6);
  const m = await api('GET', '/api/monitoring?hours=' + hours);
  const sel = h(
    'select',
    {
      'aria-label': 'Período mostrado',
      style: 'width:auto',
      onchange: e => {
        sessionStorage.setItem('tb_range', e.target.value);
        render();
      },
    },
    [1, 6, 24, 72].map(x => h('option', { value: x, selected: x === hours }, x < 24 ? x + ' h' : x / 24 + ' d')),
  );
  const hl = m.host.latest,
    memp = r => (100 * r.mem_used_mb) / Math.max(1, r.mem_total_mb),
    diskp = r => (100 * r.disk_used_gb) / Math.max(0.01, r.disk_total_gb);
  const series = m.host.series.map(r => ({ ...r, memp: memp(r), diskp: diskp(r) }));
  const kpi = (t, v, sub, cls) =>
    h(
      'div',
      { class: 'card kpi ' + (cls || '') },
      h('div', { class: 'muted' }, t),
      h('div', { class: 'big' }, v),
      sub && h('div', { class: 'muted' }, sub),
    );
  const fixed = m.apps.filter(a => a.published && a.kind !== 'cron'), // cron não tem container permanente para estar "no ar"
    appsUp = fixed.filter(a => a.up > 0).length,
    appsPub = fixed.length,
    d = m.deploys;
  const act_ = m.alerts.active;
  const node = h(
    'div',
    {},
    head(
      'Monitoramento central',
      'Servidores, aplicações, bancos, backups e alertas',
      sel,
      g && h('a', { class: 'btn', href: '#/monitoring/grafana' }, 'Grafana'),
    ),
    tabs,
    h(
      'div',
      { class: 'grid g4', style: 'margin-bottom:14px' },
      kpi('Alertas ativos', act_.length, act_.length ? act_[0].title : 'tudo certo', act_.length ? 'bad' : 'good'),
      kpi('Aplicações no ar', `${appsUp}/${appsPub}`, `${m.apps.length} cadastradas`),
      kpi('Deploys por dia', d.frequency_per_day, `${d.total} em 14 dias · ${d.failure_rate ?? 0}% com falha`),
      kpi(
        'Pipeline médio',
        d.avg_pipeline_s ? d.avg_pipeline_s + ' s' : '—',
        d.mttr_s ? 'recuperação média ' + Math.round(d.mttr_s / 60) + ' min' : `${d.rollbacks} rollbacks`,
      ),
    ),
    act_.length
      ? h(
          'div',
          { class: 'card badbox', style: 'margin-bottom:14px' },
          h('h2', {}, 'Alertas ativos'),
          h(
            'table',
            {},
            h(
              'tbody',
              {},
              act_.map(a =>
                h(
                  'tr',
                  {},
                  h('td', {}, badge(a.severity === 'critical' ? 'failed' : 'warning', a.severity === 'critical' ? 'crítico' : 'atenção')),
                  h('td', {}, h('b', {}, a.title)),
                  h('td', { class: 'muted' }, a.detail),
                  h('td', { class: 'muted' }, ago(a.since)),
                ),
              ),
            ),
          ),
        )
      : null,
    h('h2', { style: 'margin:6px 0 10px' }, 'Servidor do painel'),
    hl
      ? h(
          'div',
          { class: 'grid g4', style: 'margin-bottom:14px' },
          [
            ['CPU', series, 'cpu', hl.cpu.toFixed(0) + '%', '%', m.thresholds.alert_cpu],
            ['Memória', series, 'memp', memp(hl).toFixed(0) + '% de ' + Math.round((hl.mem_total_mb / 1024) * 10) / 10 + ' GB', '%'],
            ['Disco', series, 'diskp', diskp(hl).toFixed(0) + '% de ' + Math.round(hl.disk_total_gb) + ' GB', '%'],
            ['Carga (1 min)', series, 'load1', hl.load1, ''],
          ].map(([t, pts, k, val, u]) =>
            h(
              'div',
              { class: 'card' },
              h('div', { class: 'muted' }, t),
              h('div', { class: 'big' }, val),
              chart(pts, k, { unit: u, max: u === '%' ? 100 : undefined }),
            ),
          ),
        )
      : h(
          'div',
          { class: 'card', style: 'margin-bottom:14px' },
          empty('Sem dados do servidor ainda (a coleta roda a cada ~15 s; só funciona quando o painel roda em Linux).'),
        ),
    h('h2', { style: 'margin:6px 0 10px' }, 'Servidores'),
    h(
      'div',
      { class: 'card', style: 'margin-bottom:14px' },
      h(
        'table',
        {},
        h(
          'thead',
          {},
          h(
            'tr',
            {},
            ['Servidor', 'Endereço', 'Estado', 'Réplicas'].map(x => h('th', {}, x)),
          ),
        ),
        h(
          'tbody',
          {},
          m.servers.map(sv =>
            h(
              'tr',
              {},
              h('td', {}, h('b', {}, sv.name)),
              h('td', { class: 'mono' }, sv.host),
              h('td', {}, badge(sv.status === 'online' ? 'success' : 'failed', sv.status)),
              h('td', {}, sv.replicas),
            ),
          ),
        ),
      ),
    ),
    h('h2', { style: 'margin:6px 0 10px' }, 'Aplicações'),
    h(
      'div',
      { class: 'card', style: 'margin-bottom:14px' },
      m.apps.length
        ? h(
            'table',
            {},
            h(
              'thead',
              {},
              h(
                'tr',
                {},
                ['Aplicação', 'Réplicas', 'CPU', 'Memória', 'Latência', 'Disponib. 24 h', 'Tendência de CPU'].map(x => h('th', {}, x)),
              ),
            ),
            h(
              'tbody',
              {},
              m.apps.map(a =>
                h(
                  'tr',
                  {},
                  h('td', {}, h('a', { href: `#/apps/${a.id}/metrics` }, a.name), a.domain ? h('div', { class: 'muted' }, a.domain) : ''),
                  h('td', {}, a.up == null ? '—' : badge(a.up === a.total ? 'success' : a.up ? 'warning' : 'failed', `${a.up}/${a.total}`)),
                  h('td', {}, a.cpu != null ? a.cpu.toFixed(1) + '%' : '—'),
                  h('td', {}, a.mem_mb != null ? Math.round(a.mem_mb) + ' MB' : '—'),
                  h('td', {}, a.latency_ms != null ? Math.round(a.latency_ms) + ' ms' : '—'),
                  h('td', {}, a.uptime_24h != null ? a.uptime_24h + '%' : '—'),
                  h('td', {}, a.series.length ? spark(a.series, 'cpu', '#1FBFA8') : ''),
                ),
              ),
            ),
          )
        : empty('Sem aplicações.'),
    ),
    h(
      'div',
      { class: 'grid g2' },
      h(
        'div',
        {},
        h('h2', { style: 'margin:6px 0 10px' }, 'Bancos de dados'),
        h(
          'div',
          { class: 'card' },
          m.databases.length
            ? h(
                'table',
                {},
                h(
                  'thead',
                  {},
                  h(
                    'tr',
                    {},
                    ['Banco', 'Estado', 'Memória', 'Último backup'].map(x => h('th', {}, x)),
                  ),
                ),
                h(
                  'tbody',
                  {},
                  m.databases.map(b =>
                    h(
                      'tr',
                      {},
                      h('td', {}, h('b', {}, b.name), ' ', badge('skipped', b.engine)),
                      h('td', {}, b.up == null ? '—' : badge(b.up ? 'success' : 'failed', b.up ? 'no ar' : 'parado')),
                      h('td', {}, b.mem_mb != null ? Math.round(b.mem_mb) + ' MB' : '—'),
                      h('td', {}, b.last_backup ? ago(b.last_backup.created_at) : badge('warning', 'nunca')),
                    ),
                  ),
                ),
              )
            : empty('Nenhum banco.'),
        ),
      ),
      h(
        'div',
        {},
        h('h2', { style: 'margin:6px 0 10px' }, 'Deploys (14 dias)'),
        h(
          'div',
          { class: 'card' },
          bars(d.per_day),
          h(
            'div',
            { class: 'muted', style: 'margin-top:6px' },
            'verde = sucesso · vermelho = falha · backups: ',
            bytes(m.backups.total_bytes),
            m.backups.failed_24h ? ' · ' + m.backups.failed_24h + ' com falha nas últimas 24 h' : '',
          ),
        ),
      ),
    ),
  );
  return { node, poll: true, every: 15000 };
}

export { viewMonitoring };
