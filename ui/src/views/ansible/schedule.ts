/* Horário de uma tarefa ou de um teste: escolhas simples na tela, expressão cron por baixo. */
import { asError } from '../../core/errors';
import { api } from '../../core/api';
import { clockLine } from '../../core/clock';
import { fill, h } from '../../core/dom';
import { field, sel } from '../../core/ui';
import { picks } from './target';

const DAYS = [
  ['1', 'Seg'],
  ['2', 'Ter'],
  ['3', 'Qua'],
  ['4', 'Qui'],
  ['5', 'Sex'],
  ['6', 'Sáb'],
  ['0', 'Dom'],
];

// cron que a tela sabe mostrar com campos simples; o resto cai em "Personalizado"
function read(expr) {
  const base = { kind: '', time: '03:00', days: ['0'], dom: '1', expr: expr || '' };
  const m = /^(\d{1,2}) (\d{1,2}) (\*|\d{1,2}) \* (\*|[0-6](?:,[0-6])*)$/.exec(expr || '');
  if (!expr) return base;
  if (!m || (m[3] !== '*' && m[4] !== '*')) return { ...base, kind: 'custom' };
  const time = m[2].padStart(2, '0') + ':' + m[1].padStart(2, '0');
  if (m[3] !== '*') return { ...base, kind: 'month', time, dom: m[3] };
  return m[4] === '*' ? { ...base, kind: 'day', time } : { ...base, kind: 'week', time, days: m[4].split(',') };
}

/** Devolve { node, value() }; value() é a expressão cron ou '' (sem horário). */
export function scheduleField(expr, { label = 'Quando rodar', never = 'Só quando alguém clicar' } = {}) {
  const s = read(expr);
  const more = h('div', { class: 'fld' }),
    say = h('div', { class: 'hint', role: 'status' });
  let timer: number | undefined;

  const value = () => {
    if (!s.kind) return '';
    if (s.kind === 'custom') return s.expr.trim();
    const [hh, mm] = s.time.split(':').map(Number);
    const at = `${mm || 0} ${hh || 0}`;
    if (s.kind === 'day') return `${at} * * *`;
    if (s.kind === 'month') return `${at} ${s.dom} * *`;
    return s.days.length ? `${at} * * ${[...s.days].sort().join(',')}` : '';
  };
  const preview = () => {
    clearTimeout(timer);
    const v = value();
    if (!v) return fill(say, s.kind === 'week' ? 'Marque pelo menos um dia.' : '');
    timer = setTimeout(async () => {
      try {
        const r = await api('POST', '/api/cron/preview', { expr: v });
        fill(say, r.ok ? `Próximas execuções: ${r.next.join(', ')}` : r.error);
      } catch (e) {
        fill(say, asError(e).message);
      }
    }, 300);
  };
  const draw = () => {
    const time = h('input', { type: 'time', value: s.time, required: true, oninput: () => ((s.time = time.value || '00:00'), preview()) });
    const dom = sel(
      Array.from({ length: 28 }, (_, i) => [String(i + 1), 'Dia ' + (i + 1)]),
      s.dom,
    );
    dom.onchange = () => ((s.dom = dom.value), preview());
    const custom = h('input', {
      value: s.expr,
      class: 'mono',
      placeholder: '0 3 * * 0',
      oninput: () => ((s.expr = custom.value), preview()),
    });
    fill(
      more,
      s.kind === 'week' &&
        h(
          'div',
          { class: 'fld' },
          h('label', {}, 'Dias'),
          picks(DAYS, s.days, list => ((s.days = list), preview())),
        ),
      s.kind === 'month' && field('Dia do mês', dom),
      s.kind === 'custom' && field('Expressão cron', custom, '', 'Minuto, hora, dia, mês e dia da semana.'),
      ['day', 'week', 'month'].includes(s.kind) && field('Horário', time),
      s.kind && [say, clockLine(() => preview())],
    );
    preview();
  };
  const kind = sel(
    [
      ['', never],
      ['day', 'Todo dia'],
      ['week', 'Toda semana'],
      ['month', 'Todo mês'],
      ['custom', 'Personalizado (cron)'],
    ],
    s.kind,
  );
  kind.onchange = () => {
    if (kind.value === 'custom') s.expr = value() || s.expr;
    s.kind = kind.value;
    draw();
  };
  draw();
  return { node: h('div', { class: 'fld' }, field(label, kind), more), value, missing: () => !!s.kind && !value() };
}
