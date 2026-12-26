/* Abas Métricas e Logs. */
import { api, saveText } from '../../core/api.js';
import { chart } from '../../core/charts.js';
import { h } from '../../core/dom.js';
import { icon } from '../../core/icons.js';
import { keep, render } from '../../core/router.js';
import { EXTRA, can, isClient } from '../../core/state.js';
import { btn, copy, empty } from '../../core/ui.js';

async function tabMetrics(a) {
  const hrs = Number(sessionStorage.getItem('tb_hours') || 6),
    m = await api('GET', `/api/apps/${a.id}/metrics?hours=${hrs}`);
  const sel = h(
    'select',
    {
      'aria-label': 'Período dos gráficos',
      class: 'w-auto',
      onchange: e => {
        sessionStorage.setItem('tb_hours', e.target.value);
        render();
      },
    },
    [1, 6, 24].map(v => h('option', { value: v, selected: v === hrs }, 'últimas ' + v + ' h')),
  );
  const total = key => m.reduce((sum, p) => sum + p[key], 0);
  const up = m.length ? Math.round((total('ok') / total('n')) * 1000) / 10 : null;
  const node = h(
    'div',
    {},
    h(
      'div',
      { class: 'row mb4' },
      sel,
      h(
        'span',
        { class: 'muted' },
        'Disponibilidade no período: ',
        h('b', {}, up == null ? '—' : up + '%'),
        '. Leitura a cada 15 s; em períodos longos, cada ponto é o pico do intervalo.',
      ),
    ),
    EXTRA.usageCard && keep('usage:' + a.id, () => EXTRA.usageCard(a)),
    h(
      'div',
      { class: 'grid g2' },
      h('div', { class: 'card' }, h('h3', {}, 'CPU (%)'), chart(m, 'cpu', { unit: '%' })),
      h('div', { class: 'card' }, h('h3', {}, 'Memória (MB)'), chart(m, 'mem_mb', { unit: '' })),
      h('div', { class: 'card' }, h('h3', {}, 'Latência do health check (ms)'), chart(m, 'latency_ms', { unit: '' })),
      h('div', { class: 'card' }, h('h3', {}, 'Saudável (1 = sim)'), chart(m, 'healthy', { max: 1.2 })),
    ),
  );
  return { node, poll: true, every: 15000 }; // as métricas são coletadas a cada ~15 s: atualizar a cada 3 s só redesenhava
}

async function tabLogs(a) {
  if (!can('dev')) return { node: empty('Sem acesso aos logs', 'Só desenvolvedores e administradores veem os logs.') };
  const r = await api('GET', `/api/apps/${a.id}/logs`);
  const pre = h('pre', { class: 'log tall', tabindex: 0, 'aria-label': 'Logs de ' + a.name }, r.logs || '(vazio)'),
    node = h(
      'div',
      {},
      h(
        'div',
        { class: 'dt-bar' },
        h('p', { class: 'hint m0 grow' }, 'Atualiza a cada 3 segundos. Role até o fim para acompanhar.'),
        !isClient() && h('a', { class: 'btn sm', href: '#/monitoring/logs/' + a.id }, icon('search'), 'Buscar'),
        btn('Copiar', () => copy(pre.textContent), 'sm', { icon: 'copy' }),
        btn('Baixar', () => saveText(`${a.name}.log`, pre.textContent), 'sm', { icon: 'download' }),
      ),
      pre,
    ),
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
