/* Abas Métricas e Logs. */
import { api, saveText } from '../../core/api';
import { chart } from '../../core/charts';
import { h } from '../../core/dom';
import { icon } from '../../core/icons';
import { keep, render } from '../../core/router';
import { EXTRA, can, isClient } from '../../core/state';
import { logView } from '../../core/logview';
import { btn, copy, empty, item, menuBtn, segments } from '../../core/ui';
import { visitsCard } from './visits';

async function tabMetrics(a) {
  const hrs = Number(sessionStorage.getItem('tb_hours') || 6),
    [m, visits] = await Promise.all([api('GET', `/api/apps/${a.id}/metrics?hours=${hrs}`), a.domain_url && visitsCard(a)]);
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
    visits,
  );
  return { node, poll: true, every: 15000 }; // as métricas são coletadas a cada ~15 s: atualizar a cada 3 s só redesenhava
}

async function tabLogs(a) {
  if (!can('dev')) return { node: empty('Sem acesso aos logs', 'Só desenvolvedores e administradores veem os logs.') };
  const view = logView('Logs de ' + a.name, { cls: 'tall', empty: 'A aplicação ainda não escreveu nada.' }),
    word = h('input', { type: 'search', placeholder: 'Filtrar por palavra', 'aria-label': 'Filtrar por palavra' });
  let level = 'all',
    paused = false;
  const apply = () => view.show(level, word.value.trim());
  word.oninput = apply;
  const levels = segments(
    'Quais linhas mostrar',
    [
      ['all', 'Tudo'],
      ['warn', 'Avisos e erros'],
      ['bad', 'Só erros'],
    ],
    level,
    v => {
      level = v;
      apply();
    },
  );
  const say = h('p', { class: 'hint mt2', role: 'status' });
  const pause = btn(
    'Pausar',
    () => {
      paused = !paused;
      pause.lastChild.textContent = paused ? 'Continuar' : 'Pausar';
      pause.setAttribute('aria-pressed', String(paused));
      note();
      if (!paused) load();
    },
    'sm',
  );
  const note = () => {
    say.textContent = paused
      ? 'Parado nesta leitura. As linhas novas aparecem ao continuar.'
      : `Hora deste computador. Atualiza a cada 3 segundos; role até o fim para acompanhar.`;
  };
  const load = async () => view.set((await api('GET', `/api/apps/${a.id}/logs`)).logs || '');
  await load();
  note();
  const node = h(
      'div',
      {},
      h(
        'div',
        { class: 'dt-bar log-bar' },
        levels,
        h('div', { class: 'search' }, icon('search'), word),
        h('span', { class: 'grow' }),
        pause,
        menuBtn(
          'Mais',
          !isClient() && item('search', 'Buscar nos logs de dias anteriores', null, { href: '#/monitoring/logs/' + a.id }),
          item('copy', 'Copiar o que está na tela', () => copy(view.text())),
          item('download', 'Baixar o que está na tela', () => saveText(`${a.name}.log`, view.text())),
        ),
      ),
      view.node,
      say,
    ),
    hash = location.hash;
  // Atualiza só as linhas, sem redesenhar a aba: mantém a rolagem (e acompanha o fim quando você já está no fim).
  const tick = async () => {
    if (!document.body.contains(node) || location.hash !== hash) return;
    if (!paused && !document.hidden && !window.getSelection().toString())
      try {
        await load();
      } catch {
        /* tenta de novo no próximo ciclo */
      }
    setTimeout(tick, 3000);
  };
  setTimeout(tick, 3000);
  setTimeout(view.toEnd);
  return { node, live: true };
}

export { tabLogs, tabMetrics };
