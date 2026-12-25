/* Prontidão para produção: o que falta, com o que já está em dia recolhido. */
import { api } from '../../core/api.js';
import { h } from '../../core/dom.js';
import { count, sentence } from '../../core/format.js';
import { linked } from '../../core/places.js';
import { EXTRA } from '../../core/state.js';
import { mark, meter, section } from '../../core/ui.js';

const line = c =>
  h(
    'div',
    { class: 'check' },
    mark(c.ok ? 'ok' : c.level === 'crit' ? 'bad' : 'warn'),
    h('div', {}, h('div', {}, c.name), !c.ok && c.hint && h('div', { class: 'hint' }, linked(sentence(c.hint)))),
  );

EXTRA.readinessCard = async () => {
  const r = await api('GET', '/api/readiness');
  const open = r.checks.filter(c => !c.ok).sort((a, b) => (b.level === 'crit') - (a.level === 'crit')),
    done = r.checks.filter(c => c.ok);
  return section(
    'Prontidão para produção',
    `${done.length} de ${r.total} itens em dia` +
      (r.critical_open ? '. ' + count(r.critical_open, 'item crítico em aberto', 'itens críticos em aberto') + '.' : '.'),
    meter(r.score, 'Itens em dia', r.critical_open ? 'bad' : r.score < 100 ? 'warn' : 'ok'),
    h('div', { class: 'mt4' }, open.length ? open.map(line) : h('p', { class: 'muted' }, 'Nada pendente.')),
    done.length > 0 && h('details', { class: 'adv' }, h('summary', {}, `Em dia (${done.length})`), h('div', {}, done.map(line))),
  );
};
