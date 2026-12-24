/* Migração simulada para a AWS. */
import { act, api } from '../core/api.js';
import { fill, h } from '../core/dom.js';
import { when } from '../core/format.js';
import { IC } from '../core/icons.js';
import { go } from '../core/router.js';
import { EXTRA } from '../core/state.js';
import { badge, empty, field, head, modal } from '../core/ui.js';
import { MIG_RUN, migBadge } from './migration/common.js';
import { migRun } from './migration/run.js';

EXTRA.views.migration = async parts => (parts[1] ? migRun(+parts[1]) : migHome());

IC['#/migration'] = 'M18 10a6 6 0 0 0-11.7-1.5A4.5 4.5 0 0 0 7 18h11a4 4 0 0 0 0-8z';

async function migHome() {
  const [ov, inv, est] = await Promise.all([
    api('GET', '/api/migration'),
    api('GET', '/api/migration/inventory'),
    api('GET', '/api/migration/estimate').catch(() => null),
  ]);
  const st = ov.settings,
    f = {};
  const conn = h('div', { class: 'muted' }, 'Clique em "Testar conexão" para ver quais serviços da AWS o simulador imita.');
  const test = async () => {
    const r = await act(() => api('POST', '/api/migration/probe'));
    if (!r) return;
    const NAMES = {
      s3: 'S3',
      secretsmanager: 'Secrets Manager',
      ssm: 'Parameter Store',
      logs: 'CloudWatch Logs',
      ecr: 'ECR',
      ecs: 'ECS',
      rds: 'RDS',
      route53: 'Route 53',
    };
    fill(
      conn,
      r.connected
        ? h(
            'div',
            {},
            badge('success', 'simulador respondeu'),
            ' ',
            Object.entries(r.services).map(([k, v]) =>
              h(
                'span',
                { style: 'margin-right:8px' },
                NAMES[k] || k,
                ' ',
                v === 'ok' ? badge('success', 'ok') : badge('warning', v === 'nao_suportado' ? 'sem suporte' : 'erro'),
              ),
            ),
          )
        : h(
            'div',
            {},
            badge('failed', 'sem conexão'),
            ' ',
            r.error,
            h(
              'div',
              { class: 'hint' },
              'Deixe o endereço vazio para usar o simulador que já vem no painel, ou ligue o seu com "make aws-up" (Floci, porta 4566).',
            ),
          ),
    );
  };
  const save = async () => {
    if (
      await act(
        () => api('PUT', '/api/migration/settings', { endpoint: f.endpoint.value, region: f.region.value, prefix: f.prefix.value }),
        'Configuração salva',
      )
    )
      test();
  };
  const newPlan = () => {
    const AREAS = [
      ['logs', 'Logs → CloudWatch Logs'],
      ['backups', 'Backups → S3'],
      ['segredos', 'Segredos → Secrets Manager'],
      ['config', 'Configuração → Parameter Store'],
      ['imagens', 'Imagens → ECR'],
      ['bancos', 'Bancos → RDS'],
      ['computacao', 'Aplicações → ECS Fargate'],
      ['dns', 'Domínios → Route 53'],
    ];
    const name = h('input', { placeholder: 'Ensaio geral' }),
      boxes = AREAS.map(([k, l]) => [k, h('input', { type: 'checkbox', checked: true }), l]);
    modal(
      'Nova migração simulada',
      h(
        'div',
        {},
        field('Nome', name),
        h(
          'div',
          { class: 'grid g2', style: 'margin-top:8px' },
          boxes.map(([, c, l]) => h('label', { class: 'opt' }, c, l)),
        ),
        h('p', { class: 'hint' }, 'Só gera o plano. Nada é criado no simulador até você executar.'),
      ),
      async () => {
        const r = await act(() =>
          api('POST', '/api/migration/plans', { name: name.value, areas: boxes.filter(b => b[1].checked).map(b => b[0]) }),
        );
        if (!r) return false;
        go('#/migration/' + r.id);
      },
    );
  };
  const usd = v => 'US$ ' + (Number(v) || 0).toLocaleString('pt-BR', { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  const last = ov.runs[0];
  const done = k => {
    const st = last ? last.status : '';
    return {
      inv: inv.apps.length + inv.databases.length > 0,
      plan: !!last,
      dry: ['ensaio_ok', 'concluido', 'concluido_com_ressalvas'].includes(st),
      exec: ['concluido', 'concluido_com_ressalvas'].includes(st),
      verify: !!(last && /verificação:/.test(last.summary || '')),
      cut: !!last?.cutover,
    }[k];
  };
  const STEPS = [
    ['inv', 'Inventário', 'O painel lista aplicações, bancos, segredos, backups e domínios.', 'real'],
    ['plan', 'Plano', 'Cada item vira uma etapa com o serviço AWS de destino.', 'real'],
    ['dry', 'Ensaio', 'Confere o plano e a conexão com o simulador, sem criar nada.', 'simulado'],
    ['exec', 'Executar', 'Cria os recursos no simulador e envia backups e segredos.', 'simulado'],
    ['verify', 'Verificar', 'Lê de volta do simulador e compara item a item (hash, valores, réplicas).', 'simulado'],
    ['cut', 'Virada', 'Ensaia o dia da troca: dados, serviços, DNS, tempo fora do ar e a volta se algo falhar.', 'simulado'],
  ];
  const stepper = h(
    'ol',
    {
      class: 'mig-steps',
      'aria-label': 'Etapas da migração',
      style: 'list-style:none;margin:0;padding:0;display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:10px',
    },
    STEPS.map(([k, t, d, kind], n) =>
      h(
        'li',
        {
          class: 'card',
          style: 'margin:0;padding:12px',
          'aria-current': !done(k) && STEPS.slice(0, n).every(x => done(x[0])) ? 'step' : null,
        },
        h('div', { class: 'row', style: 'gap:6px' }, badge(done(k) ? 'success' : 'neutral', done(k) ? '✓' : String(n + 1)), h('b', {}, t)),
        h('p', { class: 'hint', style: 'margin:6px 0' }, d),
        badge(kind === 'real' ? 'info' : 'neutral', kind === 'real' ? 'dados reais do painel' : 'no simulador'),
      ),
    ),
  );
  const counts = {
    'Aplicações (web e worker)': inv.apps.filter(a => a.kind !== 'cron').length,
    'Cron jobs': inv.apps.filter(a => a.kind === 'cron').length,
    'Bancos PostgreSQL, MySQL e MariaDB': inv.databases.filter(d => !['redis', 'mongo'].includes(d.engine)).length,
    'Bancos Redis e MongoDB': inv.databases.filter(d => ['redis', 'mongo'].includes(d.engine)).length,
    'Domínios e DNS': inv.domains,
    'Backups (bancos, volumes, painel)': inv.backups,
  };
  const AREA_PT = {
    computacao: 'Aplicações (Fargate)',
    rede: 'Balanceador',
    bancos: 'Bancos',
    segredos: 'Segredos',
    imagens: 'Imagens (ECR)',
    logs: 'Logs',
    backups: 'Backups (S3)',
    dns: 'DNS',
  };
  const estCard =
    est &&
    h(
      'div',
      { class: 'card', style: 'margin-bottom:16px' },
      h('div', { class: 'row' }, h('h2', { style: 'margin:0' }, 'Estimativa de custo mensal na AWS'), badge('warning', 'estimativa')),
      h(
        'div',
        { class: 'row', style: 'align-items:baseline;gap:14px;margin:10px 0' },
        h('span', { style: 'font-size:28px;font-weight:700' }, usd(est.total_month)),
        h('span', { class: 'muted' }, `por mês em ${est.region} · com NAT Gateway (sub-redes privadas): ${usd(est.total_with_nat)}`),
      ),
      h(
        'div',
        { style: 'display:grid;gap:6px' },
        Object.entries(est.by_area)
          .sort((a, b) => b[1] - a[1])
          .map(([k, v]) =>
            h(
              'div',
              { style: 'display:grid;grid-template-columns:150px 1fr 90px;gap:8px;align-items:center' },
              h('span', {}, AREA_PT[k] || k),
              h(
                'div',
                {
                  role: 'img',
                  'aria-label': `${AREA_PT[k] || k}: ${usd(v)}`,
                  style: 'height:10px;border-radius:5px;background:var(--neutral-bg);overflow:hidden',
                },
                h('div', {
                  style: `height:100%;width:${est.total_month ? Math.max(2, Math.round((100 * v) / est.total_month)) : 0}%;background:var(--grad)`,
                }),
              ),
              h('span', { class: 'mono', style: 'text-align:right' }, usd(v)),
            ),
          ),
      ),
      h(
        'details',
        { style: 'margin-top:10px' },
        h('summary', { style: 'cursor:pointer' }, 'Ver item por item e as suposições'),
        h(
          'table',
          {},
          h(
            'thead',
            {},
            h(
              'tr',
              {},
              ['Item', 'Como foi calculado', 'Por mês'].map(x => h('th', {}, x)),
            ),
          ),
          h(
            'tbody',
            {},
            est.items.map(i =>
              h('tr', {}, h('td', {}, i.item), h('td', { class: 'muted' }, i.detail), h('td', { class: 'mono' }, usd(i.usd))),
            ),
          ),
        ),
        h(
          'ul',
          { class: 'hint' },
          est.assumptions.map(a => h('li', {}, a)),
        ),
      ),
      h(
        'p',
        { class: 'hint', style: 'margin:8px 0 0' },
        est.note,
        ' Para orçamento, confira na ',
        h('a', { href: est.calculator_url, target: '_blank', rel: 'noopener noreferrer' }, 'Calculadora de Preços da AWS ↗'),
        '.',
      ),
    );
  const node = h(
    'div',
    {},
    head(
      'Migração para a AWS',
      'Veja como a plataforma ficaria na AWS: o que muda, quanto custaria e um ensaio completo, da cópia à virada, sem precisar de conta na AWS',
      h('button', { class: 'btn pri', onclick: newPlan }, 'Nova migração simulada'),
    ),
    h(
      'div',
      { class: 'card warnbox', role: 'note', style: 'margin-bottom:16px' },
      h('b', {}, 'Ambiente de simulação. '),
      'Nada aqui cria recursos na AWS de verdade nem altera a produção.',
      h(
        'div',
        { class: 'grid g2', style: 'margin-top:8px' },
        h(
          'div',
          {},
          h('b', {}, 'É real'),
          h(
            'ul',
            { style: 'margin:4px 0 0 18px;padding:0' },
            h('li', {}, 'o inventário (seus apps, bancos, segredos, backups)'),
            h('li', {}, 'o plano e as chamadas de API, feitas ao simulador'),
            h('li', {}, 'a verificação: hashes dos backups e valores conferidos'),
          ),
        ),
        h(
          'div',
          {},
          h('b', {}, 'É simulado'),
          h(
            'ul',
            { style: 'margin:4px 0 0 18px;padding:0' },
            h('li', {}, 'a AWS: um simulador que já vem no painel, sem conta e sem custo'),
            h('li', {}, 'o custo: estimativa com preços públicos'),
            h('li', {}, 'a virada: passo a passo com tempo estimado, sem trocar o DNS de verdade'),
          ),
        ),
      ),
    ),
    h('div', { style: 'margin-bottom:16px' }, h('h2', {}, 'Passo a passo'), stepper),
    h(
      'div',
      { class: 'card', style: 'margin-bottom:16px' },
      h('h2', {}, 'O que muda'),
      h(
        'p',
        { class: 'muted' },
        `${inv.apps.length} aplicação(ões), ${inv.databases.length} banco(s), ${inv.backups} backup(s) e ${inv.domains} domínio(s) encontrados no painel.`,
      ),
      h(
        'table',
        {},
        h(
          'thead',
          {},
          h(
            'tr',
            {},
            ['Hoje na plataforma', 'Quantos', 'Na AWS', 'Como'].map(x => h('th', {}, x)),
          ),
        ),
        h(
          'tbody',
          {},
          inv.mapping.map(m =>
            h(
              'tr',
              {},
              h('td', {}, m.service),
              h('td', { class: 'mono' }, counts[m.service] != null ? String(counts[m.service]) : '—'),
              h('td', {}, m.aws),
              h('td', {}, m.mode === 'auto' ? badge('success', 'automático no ensaio') : badge('neutral', 'manual guiado')),
            ),
          ),
        ),
      ),
    ),
    estCard,
    h(
      'div',
      { class: 'card', style: 'margin-bottom:16px' },
      h('h2', {}, 'Migrações simuladas'),
      ov.runs.length
        ? h(
            'table',
            {},
            h(
              'thead',
              {},
              h(
                'tr',
                {},
                ['Nome', 'Estado', 'Resumo', 'Criada', ''].map(x => h('th', {}, x)),
              ),
            ),
            h(
              'tbody',
              {},
              ov.runs.map(r =>
                h(
                  'tr',
                  {},
                  h('td', {}, r.name),
                  h('td', {}, migBadge(MIG_RUN, r.status)),
                  h('td', { class: 'muted' }, r.summary || '—'),
                  h('td', { class: 'muted' }, when(r.created_at)),
                  h('td', {}, h('a', { class: 'btn sm', href: '#/migration/' + r.id }, 'Abrir')),
                ),
              ),
            ),
          )
        : empty('Nenhuma migração ainda. Clique em "Nova migração simulada".'),
    ),
    h(
      'details',
      { class: 'card' },
      h('summary', { style: 'cursor:pointer' }, h('b', {}, 'Simulador da AWS (configuração)')),
      h(
        'p',
        { class: 'muted' },
        'Este ambiente nunca usa a AWS de verdade: o painel recusa endereços *.amazonaws.com e hosts públicos. O padrão é o simulador do próprio painel, que liga sozinho e é apagado quando o painel reinicia. Se preferir, informe outro emulador local, como o Floci.',
      ),
      h(
        'div',
        { class: 'grid g2' },
        field(
          'Endereço de outro emulador (opcional)',
          (f.endpoint = h('input', { value: st.builtin ? '' : st.endpoint, placeholder: 'vazio = simulador do painel', class: 'mono' })),
        ),
        field('Região', (f.region = h('input', { value: st.region }))),
        field('Prefixo dos recursos', (f.prefix = h('input', { value: st.prefix }))),
      ),
      h(
        'div',
        { class: 'row', style: 'margin-top:10px' },
        h('button', { class: 'btn', onclick: save }, 'Salvar'),
        h('button', { class: 'btn', onclick: test }, 'Testar conexão'),
      ),
      conn,
    ),
  );
  return { node };
}
