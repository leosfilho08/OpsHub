/* Os cartões da Visão geral: cada número vem com a situação dele e leva para a tela onde se resolve. */
import type { Kid } from '../../core/types';
import { h } from '../../core/dom';
import { ago, count, dur, pct } from '../../core/format';
import { icon } from '../../core/icons';
import { can, isClient } from '../../core/state';
import { kpis, mark, meter } from '../../core/ui';
import { servicesKpi } from '../catalog/on-air';

const STALE = 300; // segundos: depois disso a leitura do servidor não é mais "agora"

const card = (name: string, href: string | null | false, ...body: Kid[]) =>
  h(href ? 'a' : 'div', { class: 'ov-c', href: href || null }, h('h3', {}, name, href && icon('next', 15)), body);

const big = (value: Kid, of?: Kid) => h('p', { class: 'ov-v' }, h('b', {}, value), of && [' ', h('span', {}, of)]);

/** Barra dividida pelo que cada parte representa; o texto logo abaixo diz o mesmo. */
const split = (parts: [string, number][]) =>
  h(
    'div',
    { class: 'ov-split', 'aria-hidden': 'true' },
    parts.filter(p => p[1] > 0).map(([kind, n]) => h('i', { class: kind, style: 'flex-grow:' + n })),
  );

const notes = (...list: Kid[]) => h('div', { class: 'ov-x' }, list);

function appsCard(apps) {
  const always = apps.filter(a => a.kind !== 'cron' && a.state !== 'stopped'),
    timed = apps.filter(a => a.kind === 'cron' && a.current && a.state !== 'stopped').length, // só ligam no horário marcado
    stopped = apps.filter(a => a.state === 'stopped').length,
    published = always.filter(a => a.current),
    live = published.filter(a => a.state !== 'down' && a.sample && a.sample.healthy).length,
    never = always.length - published.length,
    // sem a primeira leitura ainda não dá para dizer que a aplicação não responde
    checking = published.filter(a => a.state === 'checking' || (a.state !== 'down' && !a.sample)).length,
    silent = published.length - live - checking;
  return card(
    'Aplicações no ar',
    '#/apps',
    big(live, 'de ' + always.length),
    split([
      ['ok', live],
      ['bad', silent],
      ['run', checking],
      ['off', never],
    ]),
    notes(
      silent > 0 && mark('bad', `${silent} sem resposta`),
      checking > 0 && mark('info', `${checking} verificando`),
      never > 0 && mark('muted', count(never, 'nunca publicada', 'nunca publicadas')),
      stopped > 0 && mark('muted', count(stopped, 'parada', 'paradas')),
      timed > 0 && mark('muted', count(timed, 'agendada, à parte', 'agendadas, à parte')),
      live > 0 && live === always.length && !stopped && mark('ok', 'todas no ar'),
    ),
  );
}

function deploysCard(d) {
  const failed = d.deploys_30d - d.success_30d,
    clean = d.success_30d - d.warnings_30d;
  return card(
    'Publicações em 30 dias',
    null,
    big(d.deploys_30d),
    split([
      ['ok', clean],
      ['warn', d.warnings_30d],
      ['bad', failed],
    ]),
    notes(
      !d.deploys_30d && mark('muted', 'nenhuma ainda'),
      clean > 0 && mark('ok', clean === 1 ? '1 deu certo' : `${clean} deram certo`),
      d.warnings_30d > 0 && mark('warn', `${d.warnings_30d} com avisos`),
      failed > 0 && mark('bad', failed === 1 ? '1 falhou' : `${failed} falharam`),
    ),
  );
}

function databasesCard(total, state, lastBackup) {
  const wait = total - state.up - state.down,
    care = total > 0 && (!lastBackup || state.late > 0);
  return card(
    'Bancos de dados',
    care && !state.down ? '#/backups' : '#/databases',
    total ? big(state.up, `de ${total} no ar`) : big(0),
    total > 0 &&
      split([
        ['ok', state.up],
        ['bad', state.down],
        ['run', wait],
      ]),
    notes(
      !total && mark('muted', 'nenhum criado'),
      state.down > 0 && mark('bad', count(state.down, 'parado', 'parados')),
      wait > 0 && mark('info', `${wait} verificando`),
      state.late > 0 && mark('warn', count(state.late, 'backup atrasado', 'backups atrasados')),
      total > 0 &&
        (lastBackup ? mark(state.late ? 'muted' : 'ok', 'última cópia ' + ago(lastBackup)) : mark('warn', 'sem cópia de segurança')),
    ),
  );
}

const RESOURCES = [
  ['cpu', 'CPU', 'CPU alta'],
  ['mem', 'Memória', 'memória alta'],
  ['disk', 'Disco', 'disco quase cheio'],
];

const busyText = busy => busy.map(b => `${b.name} (${pct(b.pct)})`).join(', ');

/** Uso do computador onde o painel roda. Os limites são os de Configurações, Avisos. */
function serverCard(host) {
  if (!host) return card('Servidor do painel', '#/monitoring', notes(mark('muted', 'esperando a primeira leitura')));
  const over = RESOURCES.filter(([k]) => host[k].pct >= host[k].limit),
    old = Date.now() / 1000 - host.ts > STALE;
  return card(
    'Servidor do painel',
    '#/monitoring',
    h(
      'div',
      { class: 'ov-use' },
      RESOURCES.map(([k, name]) => [
        h('span', {}, name),
        meter(host[k].pct, `${name} do servidor`, over.some(o => o[0] === k) ? 'warn' : 'plain'),
        h('b', {}, pct(Math.round(host[k].pct))),
      ]),
    ),
    notes(
      over.map(([, , text]) => mark('warn', text)),
      over.some(([k]) => k === 'cpu') &&
        !old &&
        host.cpu.busy.length > 0 &&
        h('p', { class: 'hint ov-busy' }, 'Usam mais: ', busyText(host.cpu.busy)),
      old ? mark('warn', 'leitura de ' + ago(host.ts)) : !over.length && mark('ok', 'com folga'),
    ),
  );
}

/** Os cartões e, abaixo, os demais números em uma linha menor. */
function numbers(ov, apps) {
  const more = [
    servicesKpi(ov.services, can('admin') ? '#/catalog/installed' : undefined),
    ov.dora.avg_pipeline_s != null && ['Tempo para publicar', dur(1, 1 + ov.dora.avg_pipeline_s), 'em média, do código ao ar'],
  ].filter(Boolean);
  return h(
    'div',
    { class: 'ov-n' },
    h(
      'section',
      { class: 'ov-cs', 'aria-label': 'Resumo da plataforma' },
      appsCard(apps),
      deploysCard(ov.dora),
      !isClient() && [databasesCard(ov.databases, ov.databases_state, ov.last_backup), serverCard(ov.host)],
    ),
    more.length > 0 && kpis('Outros números', more, ' minor'),
  );
}

export { numbers };
