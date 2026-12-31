/* A publicação em destaque na Visão geral, etapa por etapa: a que está andando, a que falhou ou a mais nova. */
import { h } from '../../core/dom';
import { ago, count, dur, LABEL, outcome, sentence, sha7 } from '../../core/format';
import { icon, stateIcon } from '../../core/icons';
import { linked } from '../../core/places';
import { edges } from '../../core/edges';
import { staff } from '../../core/state';
import { badge, btn } from '../../core/ui';
import { cancelDeploy, slowAlert } from '../app/slow';
import { turnOnTests } from '../app/idle-tests';
import { RESULT } from './parts';

// as etapas de verdade são até quinze; aqui elas se juntam nas seis que qualquer pessoa entende
const STEPS: [string, string[]][] = [
  ['Código', ['source', 'preflight', 'scan', 'promote']],
  ['Testes', ['test']],
  ['Build', ['build', 'publish']],
  ['Segurança', ['security']],
  ['Aprovação', ['ci', 'approval']],
  ['Publicação', ['backup', 'release', 'candidate', 'canary', 'bluegreen', 'deploy', 'smoke', 'verify']],
];
const KNOWN = STEPS.flatMap(s => s[1]);
const ACTIVE = ['running', 'queued', 'waiting'];
const TITLE = {
  rollback: 'Volta de versão de ',
  scale: 'Mudança de réplicas de ',
  check: 'Validação de ',
};

/** O estado do grupo é o da etapa que mais pede atenção. */
function stateOf(list, active) {
  const has = st => list.some(s => s.status === st);
  const loud = ['failed', 'running', 'waiting', 'warning'].find(has);
  if (loud) return loud;
  if (has('success')) return active && has('pending') ? 'running' : 'success';
  return active && has('pending') ? 'pending' : has('cancelled') ? 'cancelled' : 'skipped';
}

function stepsOf(d) {
  return STEPS.map(([name, ids]) => {
    // etapa criada pelo grupo roda junto dos testes
    const list = d.stages.filter(s => ids.includes(s.name) || (name === 'Testes' && !KNOWN.includes(s.name)));
    if (!list.length) return null;
    const found = stateOf(list, ACTIVE.includes(d.status)),
      state = d.status === 'waiting' && found === 'running' ? 'waiting' : found, // parada na aprovação, a etapa ainda consta como em execução
      ran = list.filter(s => s.started_at && s.status !== 'skipped'),
      loud = list.find(s => s.status === state),
      time = ran.length && dur(ran[0].started_at, state === 'running' ? undefined : ran[ran.length - 1].finished_at),
      inside =
        (state === 'running' && loud && loud.doing) ||
        (['failed', 'warning', 'running'].includes(state) && loud && loud.label !== name && loud.label);
    const note =
      state === 'waiting' ? 'falta aprovar' : time || (state === 'pending' ? 'a seguir' : state === 'skipped' ? 'não rodou' : LABEL[state]);
    const off = name === 'Testes' && state === 'skipped' && d.idle_tests; // ninguém ligou os testes: «não rodou» pareceria defeito
    if (off) return { name, state, note: off.names.length ? 'desligados' : 'nenhum cadastrado', inside, off: off.names.length };
    return { name, state, note, inside };
  }).filter(Boolean);
}

/** Linha do tempo com o que houve, o motivo da falha e o caminho para o log. */
function timeline(d) {
  if (!d || !d.stages.length) return null;
  const href = `#/apps/${d.app_id}/pipelines/${d.id}`,
    failed = d.status === 'failed',
    active = ACTIVE.includes(d.status),
    result = outcome(d) === 'warning' ? 'deu certo, com avisos' : RESULT[d.status] || LABEL[d.status];
  return h(
    'section',
    { class: 'tl-box', 'aria-labelledby': 'tl-t' },
    h(
      'div',
      { class: 'tl-h' },
      h('h2', { id: 'tl-t' }, TITLE[d.trigger] || 'Publicação de ', h('a', { class: 'ul', href: '#/apps/' + d.app_id }, d.app)),
      badge(outcome(d), result),
      h('span', { class: 'hint' }, active ? 'Há ' : 'Duração: ', dur(d.started_at, active ? undefined : d.finished_at)),
    ),
    h(
      'p',
      { class: 'tl-m hint' },
      d.commit_sha && h('span', { class: 'mono' }, sha7(d.commit_sha)),
      d.commit_msg && h('span', { class: 'clip', title: d.commit_msg }, d.commit_msg.split('\n')[0]),
      d.branch && h('span', {}, icon('branch', 14), d.branch),
      d.commit_author && h('span', {}, icon('user', 14), d.commit_author),
      h('span', {}, ago(d.finished_at || d.started_at)),
    ),
    d.slow &&
      h(
        'div',
        { class: 'mt3' },
        slowAlert(d.slow, () => cancelDeploy(d.app_id, d.id, !!d.live_sha)),
      ),
    edges(
      h(
        'ol',
        { class: 'tl' },
        stepsOf(d).map(s =>
          h(
            'li',
            { class: 's-' + s!.state },
            h('span', { class: 'tl-d' }, stateIcon(s!.state, 15)),
            h('b', {}, s!.name, h('span', { class: 'sr-only' }, `: ${LABEL[s!.state] || s!.state}`)),
            h('span', { class: 'hint' }, s!.note),
            s!.inside && h('span', { class: 'hint tl-in' }, s!.inside),
            s!.off > 0 && [
              h('span', { class: 'hint tl-in' }, `o código tem ${count(s!.off, 'conjunto', 'conjuntos')}`),
              staff('dev') &&
                h(
                  'span',
                  { class: 'tl-in' },
                  btn('Ligar', () => turnOnTests(d.app_id), 'sm', { 'aria-label': 'Ligar os testes do código' }),
                ),
            ],
          ),
        ),
      ),
    ),
    h(
      'div',
      { class: 'tl-f' + (failed ? ' bad' : '') },
      h(
        'p',
        {},
        failed &&
          h('span', { class: 'tl-why' }, linked(d.problem && d.problem.cause ? sentence(d.problem.cause) : 'O motivo está no log.')),
        h(
          'span',
          { class: 'hint' },
          d.live_sha ? ['No ar agora: ', h('span', { class: 'mono' }, sha7(d.live_sha))] : 'Nenhuma versão no ar ainda.',
        ),
      ),
      d.live_sha && h('a', { class: 'btn sm ghost', href: `#/apps/${d.app_id}/versions` }, 'Ver versões'),
      h('a', { class: 'btn sm', href }, failed ? 'Abrir o log da falha' : 'Ver etapas e log'),
    ),
  );
}

export { timeline };
