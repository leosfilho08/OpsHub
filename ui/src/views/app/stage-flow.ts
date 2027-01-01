/* Desenho de uma pipeline: etapas em colunas ligadas. A Opsteira, o GitHub e o GitLab usam o mesmo. */
import { edges } from '../../core/edges';
import { icon, stateIcon } from '../../core/icons';
import { h } from '../../core/dom';
import { LABEL, dur } from '../../core/format';

/** De quem é a pipeline: `github`, `gitlab` ou `opsteira`. O tom de fundo (.src-ci e .src-own) nunca vem sem este ícone e o nome. */
const sourceIcon = who => h('span', { class: 'src-ic' }, icon(who, 16));

const timeOf = s =>
  s.started_at && s.status !== 'skipped'
    ? dur(s.started_at, s.finished_at) + (s.doing && s.status === 'running' ? ', baixando…' : '')
    : LABEL[s.status];

function stageNode(s, on, pick) {
  const own = { class: `node s-${s.status} ${on ? 'sel' : ''}`, 'data-stage': s.name, title: LABEL[s.status] };
  return h(
    pick ? 'button' : 'div',
    pick ? { ...own, type: 'button', 'aria-pressed': String(on), onclick: pick } : own,
    h('div', { class: 'ic', 'data-st': s.status }, stateIcon(s.status)),
    h('div', { class: 'tx' }, h('div', { class: 'nm' }, s.label), h('div', { class: 'du' }, timeOf(s))),
  );
}

/** Troca só classe, ícone e duração, sem recriar os botões. */
function refresh(node, s, on, pick) {
  const cls = `node s-${s.status} ${on ? 'sel' : ''}`,
    ic = node.querySelector('.ic'),
    du = node.querySelector('.du');
  if (node.className !== cls) node.className = cls;
  if (pick) node.setAttribute('aria-pressed', String(on));
  node.title = LABEL[s.status];
  if (ic.dataset.st !== s.status) {
    ic.dataset.st = s.status;
    ic.replaceChildren(stateIcon(s.status));
  }
  if (du.textContent !== timeOf(s)) du.textContent = timeOf(s);
  node.onclick = pick;
}

/** columns: [[título, [etapa]]]. Sem `onPick`, as etapas são só um desenho. `update` mantém os botões, a rolagem e o foco quando as etapas são as mesmas. */
function stageFlow(onPick) {
  const pickOf = s => onPick && (() => onPick(s));
  const el = edges(h('div', { class: 'flow' }));
  let shape = '';
  const update = (columns, selected) => {
    const cols = columns.filter(c => c[1].length),
      stages = cols.flatMap(c => c[1]),
      next = JSON.stringify(cols.map(([name, list]) => [name, list.map(s => [s.name, s.label])]));
    if (next === shape) {
      const nodes = el.querySelectorAll('.node');
      stages.forEach((s, i) => refresh(nodes[i], s, s.name === selected, pickOf(s)));
      return;
    }
    shape = next;
    const left = el.scrollLeft;
    el.replaceChildren(
      ...cols.map(([name, list]) =>
        h(
          'div',
          { class: 'col' },
          h('h3', { class: 'col-t' }, name),
          list.map(s => stageNode(s, s.name === selected, pickOf(s))),
        ),
      ),
    );
    el.scrollLeft = left;
  };
  return { el, update };
}

export { sourceIcon, stageFlow };
