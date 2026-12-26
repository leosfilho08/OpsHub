/* Migração simulada para a AWS. */
import { act, api } from '../core/api';
import { fill, h } from '../core/dom';
import { when } from '../core/format';
import { go } from '../core/router';
import { EXTRA } from '../core/state';
import { dataTable } from '../core/table';
import { alertBox, badge, btn, drawer, empty, ext, field, head, kpis, mark, meter, section } from '../core/ui';
import { MIG_RUN, migBadge } from './migration/common';
import { migRun } from './migration/run';

EXTRA.views.migration = async parts => (parts[1] ? migRun(+parts[1]) : migHome());

const AREAS = [
  ['logs', 'Logs para CloudWatch Logs'],
  ['backups', 'Backups para S3'],
  ['segredos', 'Segredos para Secrets Manager'],
  ['config', 'Configuração para Parameter Store'],
  ['imagens', 'Imagens para ECR'],
  ['bancos', 'Bancos para RDS'],
  ['computacao', 'Aplicações para ECS Fargate'],
  ['dns', 'Domínios para Route 53'],
];
const AREA_COST = {
  computacao: 'Aplicações (Fargate)',
  rede: 'Balanceador',
  bancos: 'Bancos',
  segredos: 'Segredos',
  imagens: 'Imagens (ECR)',
  logs: 'Logs',
  backups: 'Backups (S3)',
  dns: 'DNS',
};
const SERVICES = {
  s3: 'S3',
  secretsmanager: 'Secrets Manager',
  ssm: 'Parameter Store',
  logs: 'CloudWatch Logs',
  ecr: 'ECR',
  ecs: 'ECS',
  rds: 'RDS',
  route53: 'Route 53',
};
const STEPS: any[][] = [
  ['inv', 'Inventário', 'Lista aplicações, bancos, segredos, backups e domínios.', true],
  ['plan', 'Plano', 'Cada item vira uma etapa com o serviço AWS de destino.', true],
  ['dry', 'Ensaio', 'Confere o plano e a conexão, sem criar nada.', false],
  ['exec', 'Executar', 'Cria os recursos no simulador e envia backups e segredos.', false],
  ['verify', 'Verificar', 'Lê de volta e compara item a item.', false],
  ['cut', 'Virada', 'Ensaia o dia da troca e a volta se algo falhar.', false],
];

const usd = v => 'US$ ' + (Number(v) || 0).toLocaleString('pt-BR', { minimumFractionDigits: 2, maximumFractionDigits: 2 });
const muted = text => h('span', { class: 'muted' }, text);

function newPlan() {
  const name = h('input', { placeholder: 'Ensaio geral' }),
    boxes = AREAS.map(([k, label]) => [k, h('input', { type: 'checkbox', checked: true }), label]);
  drawer(
    'Nova migração simulada',
    'Só gera o plano. Nada é criado no simulador até você executar.',
    h(
      'div',
      {},
      field('Nome', name),
      h(
        'div',
        { class: 'fld' },
        h('label', {}, 'O que levar'),
        h(
          'div',
          {},
          boxes.map(([, c, l]) => h('label', { class: 'opt' }, c, l)),
        ),
      ),
    ),
    {
      okLabel: 'Gerar plano',
      onOk: async () => {
        const areas = boxes.filter(b => (b[1] as HTMLInputElement).checked).map(b => b[0]);
        const r = await act(() => api('POST', '/api/migration/plans', { name: name.value, areas }));
        if (!r) return false;
        go('#/migration/' + r.id);
      },
    },
  );
}

/** O que já foi feito, olhando o inventário e a migração mais recente. */
function progress(inv, last) {
  const st = last ? last.status : '';
  return {
    inv: inv.apps.length + inv.databases.length > 0,
    plan: !!last,
    dry: ['ensaio_ok', 'concluido', 'concluido_com_ressalvas'].includes(st),
    exec: ['concluido', 'concluido_com_ressalvas'].includes(st),
    verify: !!(last && /verificação:/.test(last.summary || '')),
    cut: !!last?.cutover,
  };
}

const stepper = done => {
  const next = STEPS.findIndex(([k]) => !done[k]);
  return h(
    'ol',
    { class: 'mig-steps', 'aria-label': 'Etapas da migração' },
    STEPS.map(([k, title, text, real], n) =>
      h(
        'li',
        { class: done[k] ? 'done' : n === next ? 'now' : '', 'aria-current': n === next ? 'step' : null },
        h('b', {}, done[k] ? mark('ok', title) : `${n + 1}. ${title}`),
        h('p', {}, text),
        h('span', { class: 'hint' }, real ? 'dados reais do painel' : 'no simulador'),
      ),
    ),
  );
};

const estimate = est =>
  section(
    'Custo mensal estimado',
    ['Com preços públicos. Para orçamento, confira na ', ext(est.calculator_url, 'Calculadora de Preços da AWS'), '.'],
    kpis('Custo estimado', [
      ['Por mês', usd(est.total_month), 'em ' + est.region],
      ['Com NAT Gateway', usd(est.total_with_nat), 'sub-redes privadas'],
    ]),
    h(
      'div',
      { class: 'bars' },
      Object.entries(est.by_area)
        .sort((a: any, b: any) => b[1] - a[1])
        .map(([k, v]: [string, any]) => {
          const label = AREA_COST[k] || k;
          return [
            h('span', {}, label),
            meter(est.total_month ? (100 * v) / est.total_month : 0, `${label}: ${usd(v)}`),
            h('span', { class: 'mono tr' }, usd(v)),
          ];
        }),
    ),
    h(
      'details',
      { class: 'adv' },
      h('summary', {}, 'Item por item e suposições'),
      dataTable({
        key: 'mig-cost',
        rows: est.items,
        columns: [
          { name: 'Item', sort: i => i.item, cell: i => i.item },
          { name: 'Como foi calculado', cell: i => muted(i.detail) },
          { name: 'Por mês', sort: i => i.usd, cell: i => h('span', { class: 'mono' }, usd(i.usd)) },
        ],
      }),
      h(
        'ul',
        { class: 'hint' },
        est.assumptions.map(a => h('li', {}, a)),
      ),
    ),
    h('p', { class: 'hint mt3' }, est.note),
  );

const mapping = inv => {
  const of = (list, test) => list.filter(test).length;
  const small = d => ['redis', 'mongo'].includes(d.engine);
  const counts = {
    'Aplicações (web e worker)': of(inv.apps, a => a.kind !== 'cron'),
    'Cron jobs': of(inv.apps, a => a.kind === 'cron'),
    'Bancos PostgreSQL, MySQL e MariaDB': of(inv.databases, d => !small(d)),
    'Bancos Redis e MongoDB': of(inv.databases, small),
    'Domínios e DNS': inv.domains,
    'Backups (bancos, volumes, painel)': inv.backups,
  };
  return dataTable({
    key: 'mig-map',
    title: 'O que muda',
    rows: inv.mapping,
    columns: [
      { name: 'Hoje na plataforma', cell: m => m.service },
      { name: 'Quantos', cell: m => h('span', { class: 'mono' }, counts[m.service] != null ? String(counts[m.service]) : '—') },
      { name: 'Na AWS', cell: m => m.aws },
      { name: 'Como', cell: m => (m.mode === 'auto' ? badge('success', 'automático no ensaio') : badge('neutral', 'manual guiado')) },
    ],
  });
};

const runsTable = list =>
  dataTable({
    key: 'mig-runs',
    title: 'Migrações simuladas',
    rows: list,
    search: r => r.name + ' ' + (r.summary || ''),
    placeholder: 'Buscar migração',
    none: empty(
      'Nenhuma migração ainda',
      'Gere um plano para ver, item por item, para onde cada coisa iria.',
      btn('Nova migração simulada', newPlan, 'pri', { icon: 'plus' }),
    ),
    columns: [
      { name: 'Nome', sort: r => r.name, cell: r => h('a', { href: '#/migration/' + r.id }, r.name) },
      { name: 'Estado', sort: r => r.status, cell: r => migBadge(MIG_RUN, r.status) },
      { name: 'Resumo', cell: r => muted(r.summary || '—') },
      { name: 'Criada', sort: r => r.created_at, cell: r => muted(when(r.created_at)) },
      { name: '', cls: 'act', cell: r => h('a', { class: 'btn sm', href: '#/migration/' + r.id }, 'Abrir') },
    ],
  });

/** Endereço, região e prefixo do simulador, com o teste de conexão. */
function simulator(st) {
  const endpoint = h('input', { value: st.builtin ? '' : st.endpoint, placeholder: 'vazio = simulador do painel', class: 'mono' }),
    region = h('input', { value: st.region }),
    prefix = h('input', { value: st.prefix }),
    result = h('div', { class: 'mt3', 'aria-live': 'polite' });
  const test = async () => {
    const r = await act(() => api('POST', '/api/migration/probe'));
    if (!r) return;
    fill(
      result,
      r.connected
        ? [
            mark('ok', 'O simulador respondeu.'),
            h(
              'div',
              { class: 'row mt2' },
              Object.entries(r.services).map(([k, v]) =>
                mark(v === 'ok' ? 'ok' : 'warn', SERVICES[k] || k, v !== 'ok' && (v === 'nao_suportado' ? ' (sem suporte)' : ' (erro)')),
              ),
            ),
          ]
        : alertBox(
            'bad',
            'Sem conexão com o simulador',
            `${r.error} Deixe o endereço vazio para usar o simulador que já vem no painel, ou ligue o seu com "make aws-up" (Floci, porta 4566).`,
          ),
    );
  };
  const save = async () => {
    const body = { endpoint: endpoint.value, region: region.value, prefix: prefix.value };
    if (await act(() => api('PUT', '/api/migration/settings', body), 'Configuração salva')) await test();
  };
  return section(
    'Simulador da AWS',
    'O painel recusa endereços amazonaws.com e hosts públicos. O simulador do painel liga sozinho e é apagado quando o painel reinicia.',
    h(
      'div',
      { class: 'form' },
      field('Outro emulador (opcional)', endpoint),
      field('Região', region),
      field('Prefixo dos recursos', prefix),
    ),
    h('div', { class: 'row mt4' }, btn('Salvar', save), btn('Testar conexão', test)),
    result,
  );
}

async function migHome() {
  const [ov, inv, est] = await Promise.all([
    api('GET', '/api/migration'),
    api('GET', '/api/migration/inventory'),
    api('GET', '/api/migration/estimate').catch(() => null),
  ]);
  return {
    node: h(
      'div',
      {},
      head(
        'Migração para a AWS',
        'O que mudaria, quanto custaria e um ensaio completo, da cópia à virada, sem conta na AWS',
        ov.runs.length > 0 && btn('Nova migração simulada', newPlan, 'pri', { icon: 'plus' }),
      ),
      alertBox(
        'info',
        'Ambiente de simulação',
        'Nada aqui cria recursos na AWS nem altera a produção. O inventário, o plano e a verificação usam dados reais do painel; a AWS, o custo e a virada são simulados.',
      ),
      h('div', { class: 'mt4 mb5' }, stepper(progress(inv, ov.runs[0]))),
      runsTable(ov.runs),
      mapping(inv),
      h('div', { class: 'sections mt5' }, est && estimate(est), simulator(ov.settings)),
    ),
  };
}
