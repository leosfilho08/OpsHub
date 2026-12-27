/* A página de um servidor: quanto dele está em uso agora e o que roda nele. */
import { api } from '../../core/api';
import { h } from '../../core/dom';
import { bytes } from '../../core/format';
import { render } from '../../core/router';
import { can } from '../../core/state';
import { dataTable } from '../../core/table';
import { alertBox, badge, btn, crumbs, empty, head, kpis, kv, menuBtn, section } from '../../core/ui';
import { address, isCluster, serverItems } from './actions';

const GB = 1024 ** 3,
  MB = 1024 ** 2;
const num = (n, places = 1) => n.toFixed(places).replace('.', ',');
const level = share => (share >= 0.9 ? 'bad' : share >= 0.8 ? 'warn' : '');

const onFor = seconds => {
  const days = Math.floor(seconds / 86400),
    hours = Math.floor(seconds / 3600);
  return days > 1 ? `ligado há ${days} dias` : hours > 1 ? `ligado há ${hours} horas` : 'ligado há pouco';
};

function usage(sv) {
  const u = sv.usage;
  if (!u) return null;
  const memory = u.mem_used_mb / u.mem_total_mb,
    disk = u.disk_used_gb / u.disk_total_gb;
  return kpis('Uso da máquina', [
    ['Processador', num(u.cpu) + '%', u.cores ? `de ${u.cores} núcleos` : `carga ${num(u.load1, 2)}`, level(u.cpu / 100)],
    ['Memória', bytes(u.mem_used_mb * MB), `de ${bytes(u.mem_total_mb * MB)}`, level(memory)],
    ['Disco', bytes(u.disk_used_gb * GB), `de ${bytes(u.disk_total_gb * GB)}, ${Math.round(disk * 100)}% ocupado`, level(disk)],
    ['Containers no ar', String(sv.containers.filter(c => c.state === 'running').length), `de ${sv.containers.length}`],
  ]);
}

const HOME = { app: o => '#/apps/' + o.id, database: o => '#/databases/' + o.id, service: () => '#/catalog/installed' };

const owner = o =>
  !o ? h('span', { class: 'muted' }, 'não é do OpsHub') : HOME[o.kind] ? h('a', { href: HOME[o.kind](o) }, o.name) : o.name;

const containers = sv =>
  dataTable({
    key: 'server-containers',
    rows: sv.containers,
    search: c => [c.name, c.image, c.owner && c.owner.name].join(' '),
    placeholder: 'Buscar container',
    none: empty('Nenhum container', 'O que for publicado neste servidor aparece aqui.'),
    columns: [
      { name: 'Container', sort: c => c.name, cell: c => [h('b', {}, c.name), h('div', { class: 'hint mono wrap' }, c.image)] },
      { name: 'De quem é', sort: c => (c.owner ? c.owner.name : 'zzz'), cell: c => owner(c.owner) },
      {
        name: 'Estado',
        sort: c => c.state,
        cell: c => badge(c.state === 'running' ? 'success' : 'skipped', c.state === 'running' ? 'no ar' : 'parado'),
      },
      { name: 'Processador', sort: c => c.cpu || 0, cell: c => (c.cpu == null ? '' : num(c.cpu) + '%') },
      { name: 'Memória', sort: c => c.mem_mb || 0, cell: c => (c.mem_mb == null ? '' : bytes(c.mem_mb * MB)) },
    ],
  });

async function viewServer(id) {
  const sv = await api('GET', `/api/servers/${encodeURIComponent(id)}/page`),
    on = sv.status === 'online',
    local = !sv.id,
    d = sv.docker || {};
  return {
    node: h(
      'div',
      {},
      crumbs(['#/servers', 'Servidores'], [null, sv.name]),
      head(
        [sv.name, ' ', badge(on ? 'success' : 'failed', on ? 'respondendo' : 'sem resposta')],
        local ? 'A máquina onde o painel está instalado' : isCluster(sv) ? 'Cluster Kubernetes' : 'Máquina com Docker, por SSH',
        !local && menuBtn('Ações', ...serverItems(sv)),
      ),
      !on && alertBox('bad', 'O servidor não respondeu', sv.detail, btn('Tentar de novo', render)),
      on && !isCluster(sv) && !sv.usage && alertBox('warn', 'Não deu para medir a máquina', 'O uso só é lido em servidores Linux.'),
      usage(sv),
      h(
        'div',
        { class: 'sections mt6' },
        section(
          'Cadastro',
          local ? 'Dados do Docker desta máquina.' : 'Como o painel chega até ele.',
          kv(
            Object.fromEntries(
              [
                !local && [isCluster(sv) ? 'Contexto' : 'Endereço', h('span', { class: 'mono wrap' }, address(sv))],
                d.system && ['Sistema', d.system],
                d.version && ['Docker', d.version],
                d.folder && ['Pasta do Docker', h('span', { class: 'mono wrap' }, d.folder)],
                sv.usage && sv.usage.uptime && ['Tempo', onFor(sv.usage.uptime)],
                [
                  'Aplicações',
                  sv.apps.length ? sv.apps.map((a, i) => [i > 0 && ', ', h('a', { href: '#/apps/' + a.id }, a.name)]) : 'nenhuma',
                ],
              ].filter(Boolean),
            ),
          ),
        ),
      ),
      on && h('h2', { class: 'mt6' }, 'Containers'),
      on && containers(sv),
      local &&
        can('dev') &&
        h('p', { class: 'hint mt4' }, 'Para parar, reiniciar ou limpar, abra ', h('a', { href: '#/docker' }, 'Containers'), '.'),
    ),
    poll: on,
    every: 15000,
  };
}

export { viewServer };
