/* Um item de verificação, com o botão que leva à solução: a tela certa ou, no que só se muda no servidor, o passo a passo. */
import { h } from './dom.js';
import { sentence } from './format.js';
import { linked } from './places.js';
import { can } from './state.js';
import { btn, mark, modal } from './ui.js';

const showSteps = c =>
  void modal(
    c.name,
    h(
      'div',
      {},
      h('p', { class: 'muted' }, 'Isto se resolve no servidor em que o painel está instalado:'),
      h(
        'ol',
        { class: 'howto' },
        c.steps.map(s => h('li', {}, linked(s))),
      ),
    ),
  );

function checkLine(c) {
  const label = { 'aria-label': 'Resolver: ' + c.name };
  const fix =
    !c.ok &&
    can('admin') &&
    (c.go
      ? h('a', { class: 'btn sm', href: c.go, ...label }, 'Resolver')
      : c.steps && c.steps.length > 0 && btn('Resolver', () => showSteps(c), 'sm', label));
  return h(
    'div',
    { class: 'check' },
    mark(c.ok ? 'ok' : c.level === 'crit' ? 'bad' : 'warn'),
    h('div', { class: 'grow' }, h('div', {}, c.name), !c.ok && c.hint && h('div', { class: 'hint' }, linked(sentence(c.hint)))),
    fix,
  );
}

export { checkLine };
