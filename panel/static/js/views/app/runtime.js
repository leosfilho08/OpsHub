/* Abas Métricas e Logs. */
import { api } from '../../core/api.js';
import { chart } from '../../core/charts.js';
import { h } from '../../core/dom.js';
import { keep, render } from '../../core/router.js';
import { EXTRA, can } from '../../core/state.js';
import { empty } from '../../core/ui.js';

async function tabMetrics(a) {
  const hrs = Number(sessionStorage.getItem('tb_hours') || 6),
    m = await api('GET', `/api/apps/${a.id}/metrics?hours=${hrs}`);
  const sel = h(
    'select',
    {
      'aria-label': 'Período dos gráficos',
      style: 'width:auto',
      onchange: e => {
        sessionStorage.setItem('tb_hours', e.target.value);
        render();
      },
    },
    [1, 6, 24].map(v => h('option', { value: v, selected: v === hrs }, 'últimas ' + v + ' h')),
  );
  const up = m.length ? Math.round((m.filter(x => x.healthy).length / m.length) * 1000) / 10 : null;
  const node = h(
    'div',
    {},
    h(
      'div',
      { class: 'row', style: 'margin-bottom:12px' },
      sel,
      h('span', { class: 'muted' }, 'Disponibilidade no período: ', h('b', {}, up == null ? '—' : up + '%'), ' (coleta a cada ~15 s)'),
    ),
    EXTRA.usageCard && keep('usage:' + a.id, () => EXTRA.usageCard(a)),
    h(
      'div',
      { class: 'grid g2' },
      h('div', { class: 'card' }, h('h3', {}, 'CPU (%)'), chart(m, 'cpu', { color: '#3B82F6', unit: '%' })),
      h('div', { class: 'card' }, h('h3', {}, 'Memória (MB)'), chart(m, 'mem_mb', { color: '#8B5CF6', unit: '' })),
      h('div', { class: 'card' }, h('h3', {}, 'Latência do health check (ms)'), chart(m, 'latency_ms', { color: '#F59E0B', unit: '' })),
      h('div', { class: 'card' }, h('h3', {}, 'Saudável (1 = sim)'), chart(m, 'healthy', { color: '#1FBFA8', max: 1.2 })),
    ),
    h('p', { class: 'muted' }, 'Para painéis completos do Grafana e alertas, veja a aba Monitoramento no menu.'),
  );
  return { node, poll: true, every: 15000 }; // as métricas são coletadas a cada ~15 s: atualizar a cada 3 s só redesenhava
}

async function tabLogs(a) {
  if (!can('dev')) return { node: h('div', { class: 'card' }, empty('Logs são visíveis para os perfis dev e admin.')) };
  const r = await api('GET', `/api/apps/${a.id}/logs`);
  const pre = h('pre', { class: 'log' }, r.logs || '(vazio)'),
    node = h('div', { class: 'card' }, pre),
    hash = location.hash;
  // Atualiza só o texto, sem redesenhar a aba: mantém a rolagem (e acompanha o fim quando você já está no fim).
  const tick = async () => {
    if (!document.body.contains(node) || location.hash !== hash) return;
    if (!document.hidden && !window.getSelection().toString()) {
      try {
        const x = await api('GET', `/api/apps/${a.id}/logs`),
          txt = x.logs || '(vazio)';
        if (pre.textContent !== txt) {
          const end = pre.scrollHeight - pre.scrollTop - pre.clientHeight < 24,
            top = pre.scrollTop;
          pre.textContent = txt;
          pre.scrollTop = end ? pre.scrollHeight : top;
        }
      } catch {
        /* tenta de novo no próximo ciclo */
      }
    }
    setTimeout(tick, 3000);
  };
  setTimeout(tick, 3000);
  return { node, live: true };
}

export { tabLogs, tabMetrics };
