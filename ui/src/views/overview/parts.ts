/* Partes da Visão geral: os números, a lista do que precisa da pessoa e a atividade recente. */
import { h } from '../../core/dom';
import { ago, count, dur, LABEL, outcome, sentence, warned } from '../../core/format';
import { icon, stateIcon } from '../../core/icons';
import { linked } from '../../core/places';
import { can, isClient } from '../../core/state';
import { kpis } from '../../core/ui';
import { servicesKpi, STOPPED } from '../catalog/on-air';

/** O resultado de uma publicação em palavras do dia a dia */
const RESULT = {
  success: 'deu certo',
  checked: 'validada',
  failed: 'falhou',
  check_failed: 'não passou na validação',
  running: 'em andamento',
  queued: 'na fila',
  waiting: 'espera aprovação',
  cancelled: 'cancelada',
};

/** O que está esperando a pessoa, do mais grave ao menos grave. Uma aplicação aparece uma vez só. */
function pendingItems(apps, services?) {
  const out = (services ? services.list : [])
    .filter(s => s.up === 0)
    .map(s => ({
      name: s.title,
      home: can('admin') && '#/catalog/installed',
      level: 'failed',
      order: 0,
      title: 'está fora do ar',
      text: STOPPED,
      href: can('admin') && '#/catalog/installed',
      action: 'Ligar de novo',
    }));
  for (const app of apps) {
    const ld = app.last_deployment;
    if (app.state === 'down')
      out.push({
        app,
        level: 'failed',
        order: 0,
        title: 'está fora do ar',
        text: app.last_ok_ts
          ? `Parou de responder. Última resposta ${ago(app.last_ok_ts)}.`
          : 'Foi publicada, mas ainda não respondeu nenhuma vez.',
        href: `#/apps/${app.id}/logs`,
        action: 'Ver os logs',
      });
    else if (app.awaiting_approval.length)
      out.push({
        app,
        level: 'waiting',
        order: 1,
        title: 'espera aprovação para publicar',
        text: can('admin')
          ? 'A versão nova já foi testada. Falta a sua aprovação.'
          : 'A versão nova já foi testada. Falta um administrador aprovar.',
        href: `#/apps/${app.id}/pipelines/${app.awaiting_approval[0]}`,
        action: can('admin') ? 'Revisar e aprovar' : 'Ver a publicação',
        main: can('admin'),
      });
    else if (ld && ld.status === 'failed' && !app.running_pipeline)
      out.push({
        app,
        level: 'failed',
        order: 2,
        title: app.current ? 'não recebeu a versão nova' : 'não foi publicada',
        text: why(app.problem),
        note: app.current && 'A versão anterior continua no ar.',
        ts: ld.finished_at || ld.started_at,
        href: `#/apps/${app.id}/pipelines/${ld.id}`,
        action: 'Ver como resolver',
      });
  }
  return out.sort((a, b) => a.order - b.order || (b.ts || 0) - (a.ts || 0));
}

const why = p => (p && p.cause ? sentence(p.cause) : 'O motivo está no log da publicação.');

// main: só a primeira linha que pede uma decisão fica em azul
const pendingRow = (t, main = false) =>
  h(
    'li',
    {},
    h('span', { class: 'todo-i st-' + t.level }, stateIcon(t.level)),
    h(
      'div',
      { class: 'grow' },
      h(
        'div',
        { class: 'todo-t' },
        t.home === false ? h('b', {}, t.name) : h('a', { href: t.home || '#/apps/' + t.app.id }, t.name || t.app.name),
        ' ',
        t.title,
      ),
      h('p', { class: 'todo-x', title: t.text }, linked(t.text)),
      (t.note || t.ts) && h('p', { class: 'hint' }, [t.note, t.ts && sentence(ago(t.ts))].filter(Boolean).join(' ')),
    ),
    t.href &&
      h(
        'a',
        { class: 'btn sm' + (main ? ' pri' : ''), href: t.href },
        t.action,
        h('span', { class: 'sr-only' }, ': ' + (t.name || t.app.name)),
      ),
  );

/** "Pendências": cada linha diz o que houve, o motivo e o próximo passo. */
function pendingList(todo, max = 5) {
  const title = h('h2', { id: 'todo-t' }, 'Pendências', todo.length > 0 && h('span', { class: 'cnt' }, todo.length));
  if (!todo.length)
    return h(
      'section',
      { class: 'ov-s', 'aria-labelledby': 'todo-t' },
      title,
      h('div', { class: 'todo-ok' }, icon('ok'), 'Tudo certo. Nenhuma pendência agora.'),
    );
  const show = todo.length > max + 1 ? max : todo.length,
    rest = todo.slice(show),
    main = todo.find(t => t.main);
  return h(
    'section',
    { class: 'ov-s', 'aria-labelledby': 'todo-t' },
    title,
    h(
      'ul',
      { class: 'todo' },
      todo.slice(0, show).map(t => pendingRow(t, t === main)),
    ),
    rest.length > 0 &&
      h(
        'details',
        { class: 'more', id: 'todo-more' },
        h('summary', {}, `Ver mais ${rest.length}`),
        h(
          'ul',
          { class: 'todo' },
          rest.map(t => pendingRow(t, t === main)),
        ),
      ),
  );
}

/** Três números em destaque, cada um com a frase que o explica, e os demais em uma linha menor. */
function numbers(ov, apps) {
  const d = ov.dora,
    always = apps.filter(a => a.kind !== 'cron' && a.state !== 'stopped'),
    stopped = apps.filter(a => a.state === 'stopped').length,
    published = always.filter(a => a.current),
    live = published.filter(a => a.state !== 'down' && a.sample && a.sample.healthy).length,
    never = always.length - published.length,
    // sem a primeira leitura ainda não dá para dizer que a aplicação não responde
    checking = published.filter(a => a.state === 'checking' || (a.state !== 'down' && !a.sample)).length,
    silent = published.length - live - checking,
    failed = d.deploys_30d - d.success_30d;
  const parts = list => list.filter(Boolean).join(', ');
  const main = [
    [
      'Aplicações no ar',
      `${live} de ${always.length}`,
      parts([
        silent > 0 && `${silent} sem resposta`,
        checking > 0 && `${checking} verificando`,
        never > 0 && count(never, 'nunca publicada', 'nunca publicadas'),
        stopped > 0 && count(stopped, 'parada', 'paradas'),
      ]) || (live ? 'todas no ar' : 'nenhuma publicada'),
      silent > 0 ? 'warn' : live ? 'ok' : '',
      '#/apps',
    ],
    [
      'Publicações em 30 dias',
      d.deploys_30d,
      d.deploys_30d
        ? parts([
            d.success_30d > 0 && (d.success_30d === 1 ? '1 deu certo' : `${d.success_30d} deram certo`),
            failed > 0 && (failed === 1 ? '1 falhou' : `${failed} falharam`),
          ])
        : 'nenhuma ainda',
    ],
    !isClient() && [
      'Bancos de dados',
      ov.databases,
      !ov.databases ? 'nenhum criado' : ov.last_backup ? 'última cópia ' + ago(ov.last_backup) : 'sem cópia de segurança',
      ov.databases && !ov.last_backup ? 'warn' : '',
      ov.databases && !ov.last_backup ? '#/backups' : '#/databases',
    ],
  ];
  const more = [
    servicesKpi(ov.services, can('admin') ? '#/catalog/installed' : undefined),
    d.avg_pipeline_s != null && ['Tempo para publicar', dur(1, 1 + d.avg_pipeline_s), 'em média, do código ao ar'],
  ].filter(Boolean);
  return h(
    'div',
    { class: 'ov-n' },
    kpis('Resumo da plataforma', main, ' lead'),
    more.length > 0 && kpis('Outros números', more, ' minor'),
  );
}

const WHAT = {
  rollback: { success: 'voltou para uma versão anterior', failed: 'não conseguiu voltar de versão', running: 'está voltando de versão' },
  scale: { success: 'mudou o número de réplicas', failed: 'não conseguiu mudar as réplicas', running: 'está mudando as réplicas' },
  check: { checked: 'passou na validação', check_failed: 'não passou na validação', running: 'está sendo validada' },
};
const DEPLOY = {
  success: 'foi publicada',
  failed: 'não foi publicada',
  running: 'está sendo publicada',
  queued: 'está na fila',
  waiting: 'espera aprovação',
  cancelled: 'teve a publicação cancelada',
};
const what = d =>
  warned(d) && !WHAT[d.trigger]
    ? 'foi publicada, com avisos'
    : (WHAT[d.trigger] || {})[d.status] || DEPLOY[d.status] || LABEL[d.status] || d.status;

/** O que aconteceu por último, em frases. */
const activity = list =>
  h(
    'section',
    { class: 'ov-act', 'aria-labelledby': 'act-t' },
    h('h2', { id: 'act-t' }, 'Atividade recente'),
    list.length
      ? h(
          'ol',
          {},
          list.map(d =>
            h(
              'li',
              {},
              h('span', { class: 'st-' + outcome(d) }, stateIcon(outcome(d))),
              h(
                'div',
                {},
                h('a', { href: `#/apps/${d.app_id}/pipelines/${d.id}` }, d.app),
                ' ',
                what(d),
                (d.commit_msg || d.rollback_of) &&
                  h(
                    'div',
                    { class: 'hint clip', title: d.commit_msg },
                    d.rollback_of ? `para a #${d.rollback_of}: ` : '',
                    d.commit_msg || '',
                  ),
                h('div', { class: 'hint' }, ago(d.finished_at || d.started_at)),
              ),
            ),
          ),
        )
      : h('p', { class: 'hint' }, 'As publicações aparecem aqui conforme acontecem.'),
  );

export { activity, numbers, pendingItems, pendingList, pendingRow, RESULT };
