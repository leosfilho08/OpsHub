/* Portas: quem usa cada uma, quais estão abertas para fora e quais estão em disputa. */
import { act, api } from '../../core/api.js';
import { h } from '../../core/dom.js';
import { go, render } from '../../core/router.js';
import { can } from '../../core/state.js';
import { dataTable, showOnly } from '../../core/table.js';
import { alertBox, ask, badge, btn, empty, field, item, kpis, menu, modal } from '../../core/ui.js';
import { setExpose } from '../catalog/access.js';

const KIND = {
  app: 'Aplicação',
  database: 'Banco de dados',
  service: 'Instalado pelo catálogo',
  proxy: 'Recebe os domínios',
  monitoring: 'Monitoramento',
  panel: 'O próprio painel',
  container: 'Container de fora do painel',
  process: 'Programa deste computador',
};
const OURS = ['app', 'database', 'service', 'proxy', 'monitoring', 'panel'];

function changePort(s, port, proto) {
  const to = h('input', { type: 'number', min: 1, max: 65535, inputmode: 'numeric', placeholder: String(port + 1) });
  modal(
    'Trocar a porta de ' + s.name,
    h(
      'div',
      {},
      field('Porta nova neste computador', to, '', `Hoje é a ${port}. O endereço para abrir muda junto.`),
      h('p', { class: 'mt4' }, 'O serviço reinicia agora, com os mesmos dados. Se não ligar na porta nova, volta para a atual.'),
    ),
    async () => {
      const body = { from: port, to: Number(to.value), proto };
      if (!(await act(() => api('POST', `/api/services/${s.id}/port`, body), 'Porta trocada'))) return false;
      render();
    },
    'Trocar a porta',
  );
}

async function expose(p) {
  const text = p.service_open
    ? `Fechar ${p.name} para a rede? Só este computador vai conseguir abrir. O serviço reinicia agora.`
    : `Liberar ${p.name} para a rede? Qualquer aparelho que alcance este computador poderá abrir; veja antes se ele pede senha. O serviço reinicia agora.`;
  if ((await ask(text, { ok: p.service_open ? 'Fechar para a rede' : 'Liberar' })) && (await setExpose(p, !p.service_open))) render();
}

const expect = (p, on) => () =>
  act(
    () => api('PUT', '/api/network/expected', { port: p.port, on }),
    on ? `Porta ${p.port} marcada como esperada` : `A porta ${p.port} volta a gerar aviso`,
  ).then(r => r && render());

function actions(p) {
  const admin = can('admin');
  return menu(
    `Ações da porta ${p.port}`,
    p.kind === 'app' && item('eye', 'Abrir a aplicação', null, { href: '#/apps/' + p.id }),
    p.kind === 'database' && item('eye', 'Ver em Bancos de dados', null, { href: '#/databases' }),
    p.kind === 'proxy' && item('globe', 'Ver os domínios', null, { href: '#/network/dominios' }),
    p.container &&
      item('#/docker', 'Ver o container', () => {
        showOnly('docker', p.container, '#/docker');
        go('#/docker');
      }),
    admin && p.service_open != null && item('globe', p.service_open ? 'Fechar para a rede' : 'Liberar para a rede', () => expose(p)),
    admin && p.service_open != null && item('edit', 'Trocar a porta', () => changePort(p, p.port, p.proto)),
    admin &&
      p.kind === 'process' &&
      p.open &&
      p.port !== 22 &&
      (p.expected
        ? item('x', 'Voltar a avisar sobre ela', expect(p, false))
        : item('check', 'Marcar como esperada', expect(p, true), {
            title: 'As Verificações automáticas param de avisar sobre esta porta',
          })),
  );
}

function reach(p) {
  const more = [
    p.domain && 'também por ' + p.domain,
    !p.active && 'reservada: o container está desligado',
    p.expected && p.open && p.kind === 'process' && 'marcada como esperada',
  ].filter(Boolean);
  return [
    p.open ? badge(p.active ? 'warning' : 'skipped', 'aberta para a rede') : badge('skipped', 'só este computador'),
    more.map(t => h('div', { class: 'hint' }, t)),
  ];
}

const who = p =>
  p.guess ? `Costuma ser ${p.guess}` : p.name === KIND[p.kind] ? 'O sistema não mostra o nome dele ao painel' : KIND[p.kind];

async function tabPorts() {
  const d = await api('GET', '/api/network/ports');
  const admin = can('admin');
  return {
    actions: [btn('Atualizar', render, '', { icon: 'refresh' })],
    body: h(
      'div',
      { class: 'stack' },
      d.conflicts.map(c =>
        alertBox(
          'bad',
          `Porta ${c.port} em disputa`,
          c.text,
          admin && c.services.map(s => btn('Trocar a porta de ' + s.name, () => changePort(s, c.port, c.proto))),
        ),
      ),
      kpis('Resumo das portas', [
        ['Em uso', d.active, 'por containers e programas'],
        ['Abertas para a rede', d.open, 'outros aparelhos alcançam', d.open ? 'warn' : ''],
        ['Em disputa', d.conflicts.length, 'dois querem a mesma porta', d.conflicts.length ? 'bad' : ''],
      ]),
      dataTable({
        key: 'ports',
        rows: d.ports,
        order: [0, 'asc'],
        search: p => [p.port, p.name, p.container, p.domain, p.guess, KIND[p.kind]].join(' '),
        placeholder: 'Buscar por número, nome ou domínio',
        filters: [
          {
            id: 'reach',
            label: 'Todo acesso',
            options: [
              ['open', 'Abertas para a rede'],
              ['local', 'Só este computador'],
            ],
            test: (p, v) => p.open === (v === 'open'),
          },
          {
            id: 'kind',
            label: 'Todas as origens',
            options: [
              ['ours', 'Do painel'],
              ['container', 'Containers de fora'],
              ['process', 'Programas do computador'],
            ],
            test: (p, v) => (v === 'ours' ? OURS.includes(p.kind) : p.kind === v),
          },
        ],
        columns: [
          {
            name: 'Porta',
            sort: p => p.port,
            cell: p => [h('b', { class: 'mono' }, String(p.port)), p.proto !== 'tcp' && h('div', { class: 'hint' }, p.proto.toUpperCase())],
          },
          { name: 'Quem usa', sort: p => p.name, cell: p => [h('b', {}, p.name), h('div', { class: 'hint' }, who(p))] },
          { name: 'Quem alcança', sort: p => (p.open ? 0 : 1), cell: reach },
          { name: '', cls: 'act', cell: actions },
        ],
        none: empty('Nenhuma porta em uso', 'Quando algo for publicado ou instalado, a porta dele aparece aqui.'),
      }),
      h(
        'p',
        { class: 'hint' },
        '"Aberta para a rede" quer dizer que outros aparelhos da mesma rede alcançam. Da internet, depende também do roteador ou do firewall do provedor. O firewall do Ubuntu (ufw) não bloqueia portas abertas pelo Docker. As dos programas do Catálogo se fecham aqui; as de um container de fora, recriando-o com 127.0.0.1 na frente da porta.',
      ),
    ),
  };
}

export { tabPorts };
