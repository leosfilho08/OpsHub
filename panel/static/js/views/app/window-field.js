/* Horário para publicar: dias e horas em campos simples, guardados como texto (seg-sex 08:00-18:00; sab 09:00-12:00). */
import { clockLine } from '../../core/clock.js';
import { fill, h } from '../../core/dom.js';
import { btn, field, iconBtn, sel } from '../../core/ui.js';
import { edited } from '../../core/unsaved.js';
import { picks } from '../ansible/target.js';

const DAYS = [
  ['seg', 'Seg', 'segunda'],
  ['ter', 'Ter', 'terça'],
  ['qua', 'Qua', 'quarta'],
  ['qui', 'Qui', 'quinta'],
  ['sex', 'Sex', 'sexta'],
  ['sab', 'Sáb', 'sábado'],
  ['dom', 'Dom', 'domingo'],
];
const IDS = DAYS.map(d => d[0]);
const MAX = 7;
const NEW = { days: IDS.slice(0, 5), from: '08:00', to: '18:00' };

const read = text =>
  String(text || '')
    .split(';')
    .map(x => /^\s*(\S+) (\d\d:\d\d)-(\d\d:\d\d)\s*$/.exec(x))
    .filter(Boolean)
    .map(([, days, from, to]) => ({
      from,
      to: to === '24:00' ? '00:00' : to,
      days: days.split(',').flatMap(d => {
        const [a, b = a] = d.split('-').map(x => IDS.indexOf(x));
        return IDS.slice(a, b + 1);
      }),
    }));

const write = rows =>
  rows.map(r => `${IDS.filter(d => r.days.includes(d)).join(',')} ${r.from}-${r.to === '00:00' ? '24:00' : r.to}`).join('; ');

/** O horário em palavras: "segunda a sexta, das 08:00 às 18:00". */
export function sayWindow(text) {
  const all = read(text);
  if (!all.length) return 'a qualquer hora';
  const name = d => DAYS[IDS.indexOf(d)][2];
  return all
    .map(({ days, from, to }) => {
      const run = days.length > 2 && IDS.indexOf(days[days.length - 1]) - IDS.indexOf(days[0]) === days.length - 1;
      const when = days.length === 7 ? 'todo dia' : run ? `${name(days[0])} a ${name(days[days.length - 1])}` : days.map(name).join(', ');
      return `${when}, das ${from} às ${to === '00:00' ? '24:00' : to}`;
    })
    .join('; ');
}

/** Devolve { node, read(), write(texto), missing() }. read() é o texto guardado; vazio = a qualquer hora. */
export function windowField(text, { disabled, onChange }) {
  let rows = read(text);
  const list = h('div', {});
  const clicked = () => (edited(list), onChange()); // dias, linha nova e linha tirada são botões, não campos
  const kind = sel(
    [
      ['', 'A qualquer hora'],
      ['set', 'Só nos dias e horas que eu escolher'],
    ],
    rows.length ? 'set' : '',
  );
  kind.disabled = !!disabled;
  const time = (row, key, label) => {
    const input = h('input', {
      type: 'time',
      value: row[key],
      required: true,
      disabled,
      oninput: () => {
        row[key] = input.value || row[key];
        onChange();
      },
    });
    return field(label, input);
  };
  const line = (row, i) =>
    h(
      'div',
      { class: 'hours' },
      h(
        'fieldset',
        { disabled },
        h('legend', { class: 'sr-only' }, `Dias do horário ${i + 1}`),
        picks(
          DAYS.map(([v, label]) => [v, label]),
          row.days,
          days => {
            row.days = days;
            clicked();
          },
        ),
      ),
      time(row, 'from', 'Das'),
      time(row, 'to', 'Às'),
      !disabled &&
        iconBtn('trash', `Tirar o horário ${i + 1}`, () => {
          rows.splice(i, 1);
          if (!rows.length) kind.value = '';
          draw();
          clicked();
        }),
    );
  const draw = () =>
    fill(
      list,
      rows.map(line),
      rows.length > 0 && [
        h(
          'p',
          { class: 'hint mt2' },
          'Fora deste horário, o commit novo espera na fila e só o mais recente sai. Quem clica em publicar escolhe entre a fila e agora. A primeira publicação, voltar uma versão e reiniciar não esperam.',
        ),
        h(
          'div',
          { class: 'row mt2' },
          !disabled &&
            rows.length < MAX &&
            btn(
              'Outro horário',
              () => {
                rows.push({ ...NEW, days: ['sab'] });
                draw();
                clicked();
              },
              'sm',
              { icon: 'plus' },
            ),
          clockLine(),
        ),
      ],
    );
  kind.onchange = () => {
    rows = kind.value ? [{ ...NEW, days: [...NEW.days] }] : [];
    draw();
    onChange();
  };
  draw();
  return {
    node: h('div', { class: 'fld' }, field('Horário para publicar', kind), list),
    read: () => write(rows.filter(r => r.days.length)),
    write: t => {
      rows = read(t);
      kind.value = rows.length ? 'set' : '';
      draw();
    },
    /** O que falta preencher, em palavras, ou vazio. */
    missing: () => (rows.some(r => !r.days.length) ? 'Marque pelo menos um dia em cada horário de publicar.' : ''),
  };
}
