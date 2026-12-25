/* Segurança da plataforma e verificações. */
import { act, api } from '../core/api.js';
import { h } from '../core/dom.js';
import { ago, count, sentence } from '../core/format.js';
import { linked } from '../core/places.js';
import { render } from '../core/router.js';
import { EXTRA, can } from '../core/state.js';
import { dataTable } from '../core/table.js';
import { badge, btn, empty, field, head, kpis, mark, modal, section } from '../core/ui.js';

const PIPELINE = [
  ['Segredos no código', 'Chaves AWS, chaves privadas, tokens e senhas fixas. Bloqueia o deploy.'],
  ['Dockerfile', 'Usuário sem privilégio, HEALTHCHECK e imagem base com versão fixa. Só avisa.'],
  ['Vulnerabilidades críticas na imagem', 'Com o Trivy, opcional por aplicação. Bloqueia o deploy.'],
  ['Versão nova saudável', 'Testada antes de tocar na produção, com volta automática se o teste final falhar.'],
];

const lastScans = apps =>
  dataTable({
    key: 'sec-scans',
    title: 'Última verificação por aplicação',
    rows: apps,
    search: r => r.app,
    placeholder: 'Buscar aplicação',
    none: empty('Nenhuma aplicação ainda'),
    columns: [
      { name: 'Aplicação', sort: r => r.app, cell: r => h('a', { href: '#/apps/' + r.app_id }, r.app) },
      {
        name: 'Resultado',
        sort: r => r.scan?.status || '',
        cell: r => (r.scan ? badge(r.scan.status) : badge('skipped', 'sem verificação')),
      },
      { name: 'Trivy', sort: r => (r.trivy ? 1 : 0), cell: r => badge(r.trivy ? 'success' : 'skipped', r.trivy ? 'ligado' : 'desligado') },
      { name: 'Pipeline', cell: r => r.scan && h('a', { href: `#/apps/${r.app_id}/pipelines/${r.scan.dep}` }, '#' + r.scan.dep) },
      {
        name: '',
        cls: 'act',
        cell: r =>
          r.scan &&
          btn(
            'Ver resultado',
            () => void modal('Verificação de ' + r.app, h('pre', { class: 'log tall' }, r.scan.log), null, null, 'wide'),
            'sm',
          ),
      },
    ],
  });

async function viewSecurity() {
  const s = await api('GET', '/api/security');
  return {
    node: h(
      'div',
      {},
      head('Situação da segurança', 'O que falta para produção, a postura da plataforma e o que o pipeline verifica'),
      h(
        'div',
        { class: 'sections' },
        await EXTRA.readinessCard(),
        section(
          'Postura da plataforma',
          s.failed_logins_24h
            ? count(s.failed_logins_24h, 'login', 'logins') + ' com falha nas últimas 24 horas.'
            : 'Nenhum login com falha nas últimas 24 horas.',
          s.checks.map(c =>
            h(
              'div',
              { class: 'check' },
              mark(c.ok ? 'ok' : 'warn'),
              h('div', {}, h('div', {}, c.name), !c.ok && c.hint && h('div', { class: 'hint' }, linked(sentence(c.hint)))),
            ),
          ),
        ),
        section(
          'Antes de publicar',
          [
            'O que o pipeline verifica. Para mudar o que bloqueia, veja ',
            h('a', { class: 'ul', href: '#/devsecops' }, 'Regras de segurança'),
            '.',
          ],
          PIPELINE.map(([name, text]) => h('div', { class: 'check' }, h('div', {}, h('b', {}, name), h('div', { class: 'hint' }, text)))),
        ),
      ),
      lastScans(s.apps),
    ),
  };
}

const SEV = { critical: 'crítico', high: 'alto', medium: 'médio', low: 'baixo', info: 'info' };
const RANK = { critical: 0, high: 1, medium: 2, low: 3, info: 4 };
const CAT = {
  ports: 'Portas',
  apps: 'Aplicações',
  security: 'Segurança',
  runtime: 'Containers',
  host: 'Servidor',
  supply: 'Código e dependências',
};

const findings = (list, ran) =>
  dataTable({
    key: 'checks',
    title: 'Achados abertos',
    rows: list,
    search: f => [f.title, f.detail, f.hint].join(' '),
    placeholder: 'Buscar achado',
    order: [1, 'asc'],
    none: ran
      ? empty('Nenhum achado aberto', 'A última varredura não encontrou nada para corrigir.')
      : empty('Ainda sem resultado', 'A primeira varredura roda sozinha em até 5 minutos. Para ver já, use Verificar agora.'),
    filters: [
      { id: 'cat', label: 'Todas as áreas', options: Object.entries(CAT), test: (f, v) => f.category === v },
      { id: 'sev', label: 'Todas as gravidades', options: Object.entries(SEV), test: (f, v) => f.severity === v },
    ],
    columns: [
      {
        name: 'O que foi encontrado',
        sort: f => f.title,
        cell: f => [
          h('b', { class: 'block' }, f.title),
          f.detail && h('span', { class: 'hint block' }, sentence(f.detail)),
          f.hint && h('span', { class: 'hint block mt2' }, mark('next', linked(sentence(f.hint)))),
        ],
      },
      { name: 'Gravidade', sort: f => RANK[f.severity] ?? 9, cell: f => badge(f.severity, SEV[f.severity]) },
      { name: 'Área', sort: f => f.category, cell: f => CAT[f.category] || f.category },
      { name: 'Aberto', sort: f => f.since, cell: f => h('span', { class: 'muted' }, ago(f.since)) },
    ],
  });

const appPorts = list =>
  dataTable({
    key: 'checks-ports',
    title: 'Portas das aplicações',
    rows: list,
    search: p => p.app + ' ' + p.port,
    placeholder: 'Buscar aplicação ou porta',
    size: 10,
    none: empty('Nenhuma aplicação publicada'),
    columns: [
      { name: 'Aplicação', sort: p => p.app, cell: p => h('b', {}, p.app) },
      { name: 'Réplica', sort: p => p.replica, cell: p => String(p.replica) },
      { name: 'Porta', sort: p => p.port, cell: p => h('span', { class: 'mono' }, String(p.port)) },
      { name: 'Estado', sort: p => (p.up ? 1 : 0), cell: p => badge(p.up ? 'success' : 'failed', p.up ? 'aberta' : 'sem resposta') },
    ],
  });

async function viewChecks() {
  const c = await api('GET', '/api/checks?cached=1');
  const ports = h('input', { value: c.allowed_ports || '', placeholder: '8081, 9000', class: 'mono', disabled: !can('admin') });
  const run = async () => {
    if (await act(() => api('POST', '/api/checks/run'), 'Verificação concluída')) render();
  };
  const rescan = async () => {
    if (await act(() => api('POST', '/api/checks/rescan'), 'Nova varredura de imagens iniciada')) setTimeout(render, 4000);
  };
  const savePorts = async () => {
    if (await act(() => api('PUT', '/api/checks/allowed-ports', { ports: ports.value }), 'Portas salvas')) render();
  };
  const tile = (sev, name, cls) => [name, c.counts[sev] || 0, null, c.counts[sev] ? cls : ''];
  return {
    node: h(
      'div',
      {},
      head(
        'Verificações automáticas',
        (c.last_run ? 'Última execução ' + ago(c.last_run) : 'Ainda não executou') + ', automática a cada 5 minutos',
        can('dev') && [btn('Varrer imagens de novo', rescan), btn('Verificar agora', run, 'pri', { icon: 'refresh' })],
      ),
      h(
        'div',
        { class: 'mb5' },
        kpis('Achados por gravidade', [
          tile('critical', 'Críticos', 'bad'),
          tile('high', 'Altos', 'bad'),
          tile('medium', 'Médios', 'warn'),
          tile('low', 'Baixos', ''),
        ]),
      ),
      findings(c.findings, c.last_run),
      appPorts(c.ports),
      h(
        'div',
        { class: 'sections mt5' },
        section(
          'Portas permitidas no servidor',
          'Qualquer outra porta aberta para a rede vira um achado. A 22 (SSH) e a do painel já são aceitas.',
          field('Portas, separadas por vírgula', ports),
          can('admin') && h('div', { class: 'mt3' }, btn('Salvar portas', savePorts)),
        ),
        c.recent.length > 0 &&
          section(
            'Resolvidos há pouco',
            null,
            c.recent.map(r => h('div', { class: 'check' }, mark('ok', r.title), h('span', { class: 'hint' }, ago(r.resolved_at)))),
          ),
      ),
    ),
    poll: true,
    every: 15000,
  };
}

export { viewChecks, viewSecurity };
