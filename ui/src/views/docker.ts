/* Containers da máquina. */
import { asError } from '../core/errors';
import { act, api } from '../core/api';
import { fill, h } from '../core/dom';
import { dockerStatus, pct } from '../core/format';
import { can } from '../core/state';
import { dataTable } from '../core/table';
import { alertBox, ask, badge, btn, divider, empty, head, item, kpis, menu, modal, toast } from '../core/ui';
import { editLimits } from './container-limits';

const DCK: { data: any; busy: Set<string>; timer?: number } = { data: null, busy: new Set() };
const STATE = { running: 'no ar', paused: 'pausado', exited: 'parado', created: 'criado', restarting: 'reiniciando' };
const OWNER = { app: 'Aplicação', database: 'Banco', service: 'Catálogo', proxy: 'Proxy', monitoring: 'Monitoramento' };
// o estado muda na hora; o servidor confirma em seguida
const NEXT = { pause: 'paused', unpause: 'running', stop: 'exited', start: 'running', restart: 'running' };
const path = (c, more) => `/api/docker/${encodeURIComponent(c.name)}/${more}`;

const stateBadge = c =>
  badge(
    c.state === 'running' ? 'success' : c.state === 'paused' || c.state === 'restarting' ? 'warning' : 'skipped',
    STATE[c.state] || c.state,
  );

async function showLogs(c) {
  const r = await act(() => api('GET', path(c, 'logs')));
  if (r) modal('Logs de ' + c.name, h('pre', { class: 'log' }, r.logs || '(vazio)'), null, null, 'wide');
}

async function limits(c, onDone) {
  const l = await act(() => api('GET', path(c, 'limits')));
  if (l) editLimits({ name: c.name, note: 'Vale já, sem recriar o container.', limits: l, url: path(c, 'limits'), onDone });
}

async function viewDocker() {
  const first = await api('GET', '/api/docker');
  DCK.data = first;
  if (!first.available)
    return {
      node: h(
        'div',
        {},
        head('Containers', 'Docker desta máquina'),
        alertBox(
          'bad',
          'Docker indisponível',
          'O painel não conseguiu falar com o Docker. Confira se ele está ligado e se o usuário do painel está no grupo docker.',
          h('a', { class: 'btn sm', href: '#/doctor' }, 'Abrir diagnóstico'),
        ),
        first.detail &&
          h('details', { class: 'adv' }, h('summary', {}, 'Mensagem do Docker'), h('p', { class: 'mono wrap small' }, first.detail)),
      ),
    };

  const summary = h('div', { class: 'mb5' }),
    list = h('div', {});

  const run = async (c, action, msg) => {
    if (DCK.busy.has(c.name)) return;
    if (action === 'remove' && !(await ask(`Remover o container ${c.name}? Os volumes são preservados.`))) return;
    if (action === 'stop' && c.managed && !(await ask(`Parar ${c.name}? Ele é gerenciado pelo painel (${c.managed.name}).`))) return;
    DCK.busy.add(c.name);
    const old = c.state;
    if (NEXT[action]) c.state = NEXT[action];
    if (action === 'remove') c.removing = true;
    draw();
    try {
      await api('POST', path(c, 'action'), { action });
      toast(msg);
    } catch (e) {
      Object.assign(c, { state: old, removing: false });
      toast(asError(e).message, true);
    }
    DCK.busy.delete(c.name);
    await refresh(true);
  };

  const actions = c => {
    if (DCK.busy.has(c.name)) return h('span', { class: 'spin', role: 'status', 'aria-label': 'Aplicando em ' + c.name });
    const on = c.state === 'running',
      paused = c.state === 'paused';
    return menu(
      'Ações de ' + c.name,
      can('dev') && item('logs', 'Ver logs', () => showLogs(c)),
      can('admin') && item('settings', 'Limites', () => limits(c, () => refresh(true))),
      can('dev') && divider(),
      can('dev') && !on && !paused && item('play', 'Iniciar', () => run(c, 'start', 'Iniciado')),
      can('dev') && paused && item('play', 'Retomar', () => run(c, 'unpause', 'Retomado')),
      can('dev') && on && item('refresh', 'Reiniciar', () => run(c, 'restart', 'Reiniciado')),
      can('dev') && on && item('pause', 'Pausar', () => run(c, 'pause', 'Pausado')),
      can('dev') && on && item('stop', 'Parar', () => run(c, 'stop', 'Parado'), { danger: true }),
      can('admin') && !c.managed && item('trash', 'Remover', () => run(c, 'remove', 'Removido'), { danger: true }),
    );
  };

  const COLUMNS = [
    {
      name: 'Container',
      sort: c => c.name,
      cell: c => [h('b', {}, c.name), h('div', { class: 'hint mono' }, c.image)],
    },
    {
      name: 'Estado',
      sort: c => STATE[c.state] || c.state,
      cell: c => [stateBadge(c), h('div', { class: 'hint' }, dockerStatus(c.status))],
    },
    {
      name: 'Origem',
      sort: c => (c.managed ? c.managed.kind + c.managed.name : 'z'),
      cell: c =>
        c.managed
          ? [c.managed.name, h('div', { class: 'hint' }, OWNER[c.managed.kind] || c.managed.kind)]
          : h('span', { class: 'muted' }, 'Fora do painel'),
    },
    { name: 'Portas', cls: 'mono', cell: c => (c.ports ? c.ports.split(', ').map(p => h('div', {}, p)) : '—') },
    { name: 'CPU', sort: c => c.cpu ?? -1, cell: c => (c.cpu == null ? '—' : pct(c.cpu)) },
    { name: 'Memória', sort: c => c.mem_mb ?? -1, cell: c => (c.mem_mb == null ? '—' : Math.round(c.mem_mb) + ' MB') },
    { name: '', cls: 'act', cell: actions },
  ];

  function draw() {
    const { counts, containers } = DCK.data;
    fill(
      summary,
      kpis('Resumo dos containers', [
        ['Total', counts.total],
        ['No ar', counts.running],
        ['Parados', counts.stopped],
        ['Fora do painel', counts.external],
      ]),
    );
    fill(
      list,
      dataTable({
        key: 'docker',
        rows: containers.filter(c => !c.removing),
        order: [0, 'asc'],
        search: c => `${c.name} ${c.image} ${c.managed ? c.managed.name : ''}`,
        placeholder: 'Buscar por nome ou imagem',
        filters: [
          {
            id: 'state',
            label: 'Todos os estados',
            options: [
              ['on', 'No ar'],
              ['off', 'Parados ou pausados'],
            ],
            test: (c, v) => (c.state === 'running') === (v === 'on'),
          },
          {
            id: 'owner',
            label: 'Todas as origens',
            options: [
              ['in', 'Do painel'],
              ['out', 'Fora do painel'],
            ],
            test: (c, v) => !!c.managed === (v === 'in'),
          },
        ],
        columns: COLUMNS,
        none: empty(
          'Nenhum container nesta máquina',
          'Publique uma aplicação ou instale algo do catálogo.',
          h('a', { class: 'btn', href: '#/catalog' }, 'Abrir catálogo'),
        ),
      }),
    );
  }

  // atualização em segundo plano: só redesenha se algo mudou e nada está sendo usado; nunca troca a tela inteira
  async function refresh(force) {
    if (!location.hash.startsWith('#/docker')) return;
    try {
      const n = await api('GET', '/api/docker');
      const using = document.querySelector('.modal') || list.querySelector('.menu[open]') || list.contains(document.activeElement);
      if (force || (!using && JSON.stringify(n.containers) !== JSON.stringify(DCK.data!.containers))) {
        DCK.data = n;
        draw();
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
  draw();
  return {
    node: h(
      'div',
      {},
      head(
        'Containers',
        `Docker ${first.version}. Tudo o que roda nesta máquina, do painel ou não`,
        btn('Atualizar', () => refresh(true), '', { icon: 'refresh' }),
      ),
      summary,
      list,
    ),
  };
}

export { showLogs, viewDocker };
