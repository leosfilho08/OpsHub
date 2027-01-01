/* Aba Resumo: a situação, o endereço, a última versão e o consumo, sem procurar em outras abas. */
import { api } from '../../core/api';
import { chart } from '../../core/charts';
import { h } from '../../core/dom';
import { APP_STATE, LABEL, ago, count, engineName, hasUrl, memText, num, pct, repoPath, sentence, sha7 } from '../../core/format';
import { go, render } from '../../core/router';
import { can, isClient } from '../../core/state';
import { badge, btn, copy, empty, ext, iconBtn, kpis, kv, resultBadge } from '../../core/ui';
import { pendingItems, pendingRow } from '../overview/parts';
import { needBox } from './fix';
import { inTest, publish, publishLabel } from './publish';

const link = (a, tab, text) => h('a', { href: `#/apps/${a.id}/${tab}` }, text);
const cores = v => (Number(v) === 1 ? '1 núcleo' : num(v, 2) + ' núcleos');

function numbers(a, s, jobs) {
  const now = a.sample,
    last = a.current;
  const running = [
    'Situação',
    APP_STATE[a.state][1],
    s.health.why || (a.replicas > 1 ? `${now ? now.up : '?'} de ${a.replicas} réplicas no ar` : ''),
    { success: 'ok', failed: 'bad', warning: 'warn' }[APP_STATE[a.state][0]],
  ];
  const version = [
    inTest(a) ? 'Versão no teste' : 'Versão no ar',
    last ? sha7(last.commit_sha) : 'nenhuma',
    last && ago(last.finished_at),
    '',
    `#/apps/${a.id}/versions`,
  ];
  if (jobs)
    return kpis('Resumo da aplicação', [
      running,
      version,
      ['Próxima execução', jobs.next || '—', jobs.text],
      [
        'Última execução',
        jobs.runs[0] ? LABEL[jobs.runs[0].status] || jobs.runs[0].status : '—',
        jobs.runs[0] && ago(jobs.runs[0].started_at),
      ],
    ]);
  const used = now && a.current;
  return kpis('Resumo da aplicação', [
    running,
    version,
    ['Processador', used ? pct(now.cpu) : '—', `de um núcleo, com limite de ${cores(a.cpus)}`, '', `#/apps/${a.id}/metrics`],
    ['Memória', used ? Math.round(now.mem_mb) + ' MB' : '—', `limite de ${memText(a.memory)} por container`, '', `#/apps/${a.id}/metrics`],
    [
      'No ar em 24 h',
      s.uptime_24h == null ? '—' : pct(s.uptime_24h),
      used && hasUrl(a) && now.latency_ms != null ? `responde em ${Math.round(now.latency_ms)} ms` : '',
      s.uptime_24h != null && s.uptime_24h < 99 ? 'warn' : '',
    ],
  ]);
}

function facts(a, s) {
  const url = a.current && hasUrl(a) && (a.domain_url || a.url),
    backup = d => (d.last_backup ? 'backup ' + ago(d.last_backup) : 'sem backup');
  return h(
    'div',
    { class: 'card' },
    h('h2', { class: 'mb3' }, 'Onde está'),
    kv(
      Object.fromEntries(
        [
          hasUrl(a) && [
            'Endereço',
            url
              ? h(
                  'span',
                  { class: 'row nw' },
                  ext(url, url.replace(/^https?:\/\//, '')),
                  iconBtn('copy', 'Copiar o endereço', () => copy(url)),
                )
              : 'aparece depois da primeira publicação',
          ],
          ['Repositório', h('span', { class: 'wrap' }, repoPath(a.repo_url))],
          ['Branch', h('span', { class: 'mono' }, a.branch)],
          !isClient() && [
            'Bancos',
            s.databases.length
              ? s.databases.map((d, i) => [
                  i > 0 && h('br'),
                  link(a, 'dbs', d.name),
                  h('span', { class: 'hint' }, ` ${engineName(d.engine)}, ${backup(d)}`),
                ])
              : link(a, 'dbs', 'nenhum vinculado'),
          ],
          a.volumes.length > 0 && ['Pastas guardadas', count(a.volumes.length, 'volume', 'volumes')],
          a.compose_services.length > 0 && ['Serviços', link(a, 'services', count(a.compose_services.length, 'serviço', 'serviços'))],
          a.test_env && [
            'Teste',
            link(a, 'environments', a.test_env.waiting ? 'há uma versão esperando para ir à produção' : 'igual à produção'),
          ],
        ].filter(Boolean),
      ),
    ),
  );
}

const deployRow = (a, d) =>
  h(
    'li',
    {},
    resultBadge(d),
    h(
      'div',
      { class: 'grow' },
      h('a', { class: 'clip block', href: `#/apps/${a.id}/pipelines/${d.id}` }, `#${d.id} `, d.commit_msg || 'sem mensagem'),
      h('span', { class: 'hint' }, [d.commit_author, ago(d.finished_at || d.started_at)].filter(Boolean).join(', ')),
    ),
    d.trigger === 'rollback' && badge('skipped', d.rollback_of ? `voltou para #${d.rollback_of}` : 'volta de versão'),
    d.current && badge('info', inTest(a) ? 'no teste' : 'no ar'),
  );

const recent = (a, list) =>
  h(
    'div',
    { class: 'card' },
    h('div', { class: 'row between mb2' }, h('h2', { class: 'm0' }, 'Últimas publicações'), link(a, 'pipelines', 'Ver todas')),
    h(
      'ul',
      { class: 'deps' },
      list.map(d => deployRow(a, d)),
    ),
  );

const usage = (a, series) =>
  h(
    'div',
    { class: 'card' },
    h('div', { class: 'row between mb3' }, h('h2', { class: 'm0' }, 'Últimas 6 horas'), link(a, 'metrics', 'Ver métricas')),
    h('div', { class: 'hint' }, 'Processador (%)'),
    chart(series, 'cpu', { unit: '%' }),
    h('div', { class: 'hint mt3' }, 'Memória (MB)'),
    chart(series, 'mem_mb', { unit: '' }),
  );

async function tabSummary(a) {
  const [s, jobs] = await Promise.all([api('GET', `/api/apps/${a.id}/summary`), a.kind === 'cron' && api('GET', `/api/apps/${a.id}/jobs`)]);
  const live = { poll: true, every: a.running_pipeline ? 3000 : 15000 };
  const need = s.need && needBox(a.id, s.need, r => (r.deployment ? go(`#/apps/${a.id}/pipelines/${r.deployment}`) : render()));
  if (!s.deployments.length)
    return {
      node: empty(
        'Ainda não foi publicada',
        'A Opsteira baixa o código, testa, constrói a imagem e só coloca no ar se ela responder.',
        can('dev') && btn(publishLabel(a), () => publish(a), 'pri'),
        !isClient() && h('a', { class: 'btn', href: `#/apps/${a.id}/env` }, 'Preencher as variáveis antes'),
      ),
      ...live,
    };
  const todo = pendingItems([{ ...a, ...s }]).filter(t => t.level !== 'waiting' && !(need && t.order === 2)); // a aprovação já tem o aviso dela no alto da página, e o banco que falta também
  return {
    node: h(
      'div',
      { class: 'stack' },
      need,
      todo.length > 0 &&
        h(
          'ul',
          { class: 'todo m0' },
          todo.map(t => pendingRow({ ...t, title: sentence(t.title), name: '', home: false })),
        ),
      numbers(a, s, jobs),
      h(
        'div',
        { class: 'grid g2' },
        h('div', { class: 'stack' }, facts(a, s), s.series.length > 1 && usage(a, s.series)),
        recent(a, s.deployments),
      ),
    ),
    ...live,
  };
}

export { tabSummary };
