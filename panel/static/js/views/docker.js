/* Containers da máquina. */
import { act, api } from '../core/api.js';
import { h } from '../core/dom.js';
import { can } from '../core/state.js';
import { ask, badge, decorateTables, empty, field, head, menu, modal, toast } from '../core/ui.js';

const DCK = { data: null, busy: new Set(), timer: null };

async function viewDocker() {
  const first = await api('GET', '/api/docker');
  DCK.data = first;
  if (!first.available)
    return {
      node: h(
        'div',
        {},
        head('Containers', 'Docker da máquina'),
        h(
          'div',
          { class: 'card' },
          h('h2', {}, 'Docker indisponível'),
          h('p', {}, first.detail),
          h('p', { class: 'muted' }, 'O usuário que roda o painel precisa estar no grupo docker.'),
        ),
      ),
    };
  const root = h('div', {}),
    listBox = h('div', { class: 'card' }),
    stats = h('section', { class: 'card kpis', style: 'margin-bottom:14px', 'aria-label': 'Resumo dos containers' }),
    chips = h('div', { class: 'tabs', style: 'margin:0' });
  const st = () => ({ filter: sessionStorage.getItem('tb_dfilter') || 'all', q: (sessionStorage.getItem('tb_dq') || '').toLowerCase() });
  const stBadge = c =>
    badge(
      c.state === 'running' ? 'success' : c.state === 'paused' ? 'warning' : 'skipped',
      { running: 'rodando', paused: 'pausado', exited: 'parado', created: 'criado', restarting: 'reiniciando' }[c.state] || c.state,
    );
  const ownerBadge = c =>
    c.managed
      ? h(
          'span',
          { class: 'badge b-info' },
          { app: 'app', database: 'banco', proxy: 'proxy', monitoring: 'monitoramento' }[c.managed.kind] + ' · ' + c.managed.name,
        )
      : h('span', { class: 'badge' }, 'externo');
  // ação com resposta imediata: o botão mostra "…" e o estado muda na hora; o servidor confirma em seguida
  const NEXT = { pause: 'paused', unpause: 'running', stop: 'exited', start: 'running', restart: 'running' };
  const go2 = async (c, action, msg) => {
    if (DCK.busy.has(c.name)) return;
    if (action === 'remove' && !(await ask(`Remover o container ${c.name}? Os volumes são preservados.`))) return;
    if (action === 'stop' && c.managed && !(await ask(`${c.name} é gerenciado pelo painel (${c.managed.name}). Parar mesmo assim?`)))
      return;
    DCK.busy.add(c.name);
    const old = c.state;
    if (NEXT[action]) c.state = NEXT[action];
    if (action === 'remove') c.removing = true;
    draw();
    try {
      await api('POST', `/api/docker/${encodeURIComponent(c.name)}/action`, { action });
      toast(msg);
    } catch (e) {
      c.state = old;
      c.removing = false;
      toast(e.message, true);
    }
    DCK.busy.delete(c.name);
    await refresh(true);
  };
  const logs = async c => {
    const r = await act(() => api('GET', `/api/docker/${encodeURIComponent(c.name)}/logs`));
    if (r) modal('Logs de ' + c.name, h('pre', { class: 'log' }, r.logs || '(vazio)'));
  };
  const limits = async c => {
    const l = await act(() => api('GET', `/api/docker/${encodeURIComponent(c.name)}/limits`));
    if (!l) return;
    const mem = h('input', { type: 'number', min: 32, value: l.memory_mb || '', placeholder: 'sem limite' }),
      cpu = h('input', { type: 'number', step: '0.1', min: 0.1, value: l.cpus || '', placeholder: 'sem limite' }),
      rst = h(
        'select',
        {},
        ['no', 'on-failure', 'unless-stopped', 'always'].map(x => h('option', { selected: x === l.restart }, x)),
      );
    modal(
      'Configurar ' + c.name,
      h(
        'div',
        {},
        h('p', { class: 'muted' }, 'Vale já, sem recriar o container. Deixe vazio para não alterar.'),
        field('Memória máxima (MB)', mem),
        field('CPUs máximas', cpu),
        field('Reiniciar automaticamente', rst),
      ),
      async () => {
        if (!can('admin')) {
          toast('Só administradores alteram limites', true);
          return false;
        }
        const r = await act(
          () =>
            api('PUT', `/api/docker/${encodeURIComponent(c.name)}/limits`, { memory_mb: mem.value, cpus: cpu.value, restart: rst.value }),
          'Configuração aplicada',
        );
        if (!r) return false;
        refresh(true);
      },
    );
  };
  const btn = (c, label, action, msg, cls) =>
    h(
      'button',
      { class: 'btn sm ' + (cls || ''), disabled: DCK.busy.has(c.name), onclick: () => go2(c, action, msg) },
      DCK.busy.has(c.name) ? '…' : label,
    );
  function draw() {
    const o = DCK.data,
      { filter, q } = st(),
      c = o.counts;
    stats.replaceChildren(
      ...[
        ['Total', c.total],
        ['Rodando', c.running],
        ['Parados', c.stopped],
        ['Fora do painel', c.external],
      ].map(([t, v]) => h('div', { class: 'k' }, h('b', {}, v), h('span', {}, t))),
    );
    chips.replaceChildren(
      ...[
        ['all', 'Todos'],
        ['run', 'Rodando'],
        ['stop', 'Parados'],
        ['ext', 'Externos'],
      ].map(([k, t]) =>
        h(
          'a',
          {
            href: '#',
            class: k === filter ? 'on' : '',
            onclick: e => {
              e.preventDefault();
              sessionStorage.setItem('tb_dfilter', k);
              draw();
            },
          },
          t,
        ),
      ),
    );
    const list = o.containers.filter(
      x =>
        !x.removing &&
        (filter === 'all' || (filter === 'ext' ? !x.managed : filter === 'run' ? x.state === 'running' : x.state !== 'running')) &&
        (!q || (x.name + x.image).toLowerCase().includes(q)),
    );
    listBox.replaceChildren(
      list.length
        ? h(
            'table',
            {},
            h(
              'thead',
              {},
              h(
                'tr',
                {},
                ['Container', 'Estado', 'Origem', 'Portas', 'CPU', 'Memória', ''].map(x => h('th', {}, x)),
              ),
            ),
            h(
              'tbody',
              {},
              list.map(x =>
                h(
                  'tr',
                  { class: DCK.busy.has(x.name) ? 'busy' : '' },
                  h('td', {}, h('b', {}, x.name), h('div', { class: 'hint mono' }, x.image)),
                  h('td', {}, stBadge(x), h('div', { class: 'hint' }, x.status)),
                  h('td', {}, ownerBadge(x)),
                  h('td', { class: 'mono' }, x.ports ? x.ports.split(', ').map(p => h('div', {}, p)) : '—'),
                  h('td', {}, x.cpu == null ? '—' : x.cpu.toFixed(1) + '%'),
                  h('td', {}, x.mem_mb == null ? '—' : Math.round(x.mem_mb) + ' MB'),
                  h(
                    'td',
                    {},
                    h(
                      'div',
                      { class: 'row', style: 'gap:4px;flex-wrap:nowrap' },
                      can('dev') &&
                        (x.state === 'running'
                          ? [
                              btn(x, 'Reiniciar', 'restart', 'Reiniciado'),
                              menu('Mais ações para ' + x.name, btn(x, 'Pausar', 'pause', 'Pausado'), btn(x, 'Parar', 'stop', 'Parado')),
                            ]
                          : x.state === 'paused'
                            ? btn(x, 'Retomar', 'unpause', 'Retomado', 'pri')
                            : btn(x, 'Iniciar', 'start', 'Iniciado', 'pri')),
                      can('dev') && h('button', { class: 'btn sm', onclick: () => logs(x) }, 'Logs'),
                      h('button', { class: 'btn sm', onclick: () => limits(x) }, 'Config.'),
                      can('admin') && !x.managed && btn(x, '✕', 'remove', 'Removido', 'dan'),
                    ),
                  ),
                ),
              ),
            ),
          )
        : empty('Nenhum container neste filtro.'),
    );
    decorateTables(listBox);
  }
  // atualização em segundo plano: só redesenha se algo mudou e nada está sendo usado; nunca troca a tela inteira
  async function refresh(force) {
    if (!location.hash.startsWith('#/docker')) return;
    try {
      const n = await api('GET', '/api/docker');
      if (force || JSON.stringify(n.containers) !== JSON.stringify(DCK.data.containers)) {
        DCK.data = n;
        if (!document.querySelector('.modal')) draw();
      }
    } catch {
      /* tenta de novo no próximo ciclo */
    }
  }
  clearInterval(DCK.timer);
  DCK.timer = setInterval(() => {
    if (!location.hash.startsWith('#/docker')) return clearInterval(DCK.timer);
    if (!document.hidden && !DCK.busy.size) refresh(false);
  }, 8000);
  const search = h('input', {
    value: sessionStorage.getItem('tb_dq') || '',
    placeholder: 'buscar por nome ou imagem',
    style: 'max-width:280px',
    oninput: e => {
      sessionStorage.setItem('tb_dq', e.target.value);
      draw();
    },
  });
  root.append(
    head('Containers', `Docker ${first.version} · tudo o que roda nesta máquina, do painel ou não`),
    stats,
    h('div', { class: 'row', style: 'margin-bottom:12px' }, chips, search),
    listBox,
  );
  draw();
  return { node: root };
}

export { viewDocker };
