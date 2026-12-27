/* Prontidão para produção: o que falta, com o que já está em dia recolhido. */
import { api } from '../../core/api';
import { checkLine } from '../../core/check-line';
import { h } from '../../core/dom';
import { count } from '../../core/format';
import { EXTRA } from '../../core/state';
import { meter, section } from '../../core/ui';

EXTRA.readinessCard = async () => {
  const r = await api('GET', '/api/readiness');
  const open = r.checks.filter(c => !c.ok).sort((a, b) => Number(b.level === 'crit') - Number(a.level === 'crit')),
    done = r.checks.filter(c => c.ok);
  return section(
    'Prontidão para produção',
    `${done.length} de ${r.total} itens em dia` +
      (r.critical_open ? '. ' + count(r.critical_open, 'item crítico em aberto', 'itens críticos em aberto') + '.' : '.'),
    meter(r.score, 'Itens em dia', r.critical_open ? 'bad' : r.score < 100 ? 'warn' : 'ok'),
    h('div', { class: 'mt4' }, open.length ? open.map(checkLine) : h('p', { class: 'muted' }, 'Nada pendente.')),
    done.length > 0 && h('details', { class: 'adv' }, h('summary', {}, `Em dia (${done.length})`), h('div', {}, done.map(checkLine))),
  );
};
