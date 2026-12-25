/* Cartão Prontidão para produção. */
import { mark } from '../../core/ui.js';
import { api } from '../../core/api.js';
import { h } from '../../core/dom.js';
import { EXTRA } from '../../core/state.js';

EXTRA.readinessCard = async () => {
  const r = await api('GET', '/api/readiness');
  const areas = [...new Set(r.checks.map(c => c.area))];
  const tone = r.critical_open ? 'var(--red)' : r.score < 100 ? 'var(--amber)' : 'var(--green)';
  return h(
    'div',
    { class: 'card mb4' },
    h(
      'div',
      { class: 'row' },
      h('h2', { class: 'm0' }, 'Prontidão para produção'),
      h(
        'span',
        { class: 'right muted' },
        `${r.checks.filter(c => c.ok).length} de ${r.total} itens em dia` +
          (r.critical_open ? ` · ${r.critical_open} crítico(s) em aberto` : ''),
      ),
    ),
    h(
      'div',
      { class: 'mt3 mb4', style: 'height:6px;border-radius:3px;background:var(--neutral-bg);overflow:hidden' },
      h('div', { style: `height:100%;width:${r.score}%;background:${tone}` }),
    ),
    h(
      'div',
      { class: 'grid g2' },
      areas.map(a =>
        h(
          'div',
          {},
          h('h3', {}, a),
          r.checks
            .filter(c => c.area === a)
            .map(c =>
              h(
                'div',
                { class: 'check' },
                mark(c.ok ? 'ok' : c.level === 'crit' ? 'bad' : 'warn'),
                h('div', {}, h('div', {}, c.name), !c.ok && c.hint && h('div', { class: 'hint' }, c.hint)),
              ),
            ),
        ),
      ),
    ),
  );
};
