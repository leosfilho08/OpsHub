/* Bancos de dados: voltar um PostgreSQL a um minuto exato. */
import { act, api } from '../../core/api';
import { clockLine } from '../../core/clock';
import { fill, h } from '../../core/dom';
import { ago, bytes, count } from '../../core/format';
import { render } from '../../core/router';
import { can } from '../../core/state';
import { alertBox, ask, btn, drawer, field, item, kv, menu, sel, toast } from '../../core/ui';

const days = n => count(n, 'dia', 'dias');

/** "2026-12-26T14:32:05", no relógio da Opsteira, vira "26/12/2026, 14:32:05" */
const clock = iso => iso.replace(/^(\d+)-(\d+)-(\d+)T/, '$3/$2/$1, ');

/** Ainda desligado: o que é, quanto custa e por quanto tempo guardar */
function offForm(_d, v, save) {
  const keep = sel(
    v.choices.map(n => [n, days(n)]),
    7,
  );
  return [
    h(
      'p',
      {},
      'O backup agendado guarda uma foto de tempos em tempos. Com isto ligado, o painel guarda também cada mudança, e dá para voltar a um instante antes de alguém apagar uma tabela, por exemplo.',
    ),
    field('Poder voltar até', keep, '', 'Quanto maior o prazo, mais espaço o histórico ocupa neste servidor.'),
    h('p', { class: 'hint mt3' }, 'Ao ligar, o banco reinicia uma vez e fica alguns segundos sem responder. Os dados não mudam.'),
    can('admin')
      ? h(
          'div',
          { class: 'row mt4' },
          btn('Ligar', () => save(Number(keep.value), 'Volta ao minuto ligada'), 'pri', { disabled: !v.running }),
          !v.running && h('span', { class: 'hint' }, 'Inicie o banco antes.'),
        )
      : h('p', { class: 'hint' }, 'Só um administrador pode ligar.'),
  ];
}

/** Escolher o momento e o que fazer com ele */
function backForm(d, v, start) {
  const at = h('input', { type: 'datetime-local', step: 1, min: v.since_local, max: v.now_local, value: v.now_local }),
    name = h('input', { placeholder: d.name, autocomplete: 'off' }),
    confirm = h('div', { hidden: true }, field(`Digite “${d.name}” para confirmar`, name)),
    go = btn('Criar o backup', () => start({ at: at.value, restore: replace.checked, confirm: name.value.trim() }), 'pri');
  const pick = checked =>
    h('input', {
      type: 'radio',
      name: 'minute',
      checked,
      onchange: () => {
        confirm.hidden = !replace.checked;
        go.textContent = replace.checked ? 'Voltar o banco' : 'Criar o backup';
      },
    });
  const only = pick(true),
    replace = pick(false);
  const option = (input, title, text) =>
    h('label', { class: 'pick' }, input, h('span', {}, h('b', {}, title), h('span', { class: 'hint' }, text)));
  return h(
    'div',
    { class: 'mt4' },
    field('Voltar para', at),
    clockLine(),
    h(
      'div',
      { class: 'mt4', role: 'radiogroup', 'aria-label': 'O que fazer com esse momento' },
      option(
        only,
        'Só criar um backup desse momento',
        'O banco continua como está. O backup aparece na tela Backups, para baixar ou restaurar.',
      ),
      option(replace, 'Voltar o banco para esse momento', 'Os dados atuais são trocados. Antes, o painel guarda um backup deles.'),
    ),
    confirm,
    h('div', { class: 'row mt4' }, go),
  );
}

const WORKING = { base: 'Primeira cópia completa', back: 'Voltando no tempo' };

function jobBox(job) {
  if (!job || (job.kind === 'base' && !job.running && !job.error)) return null;
  const box = job.running
    ? h(
        'p',
        { class: 'row', role: 'status' },
        h('span', { class: 'spin' }),
        `${WORKING[job.kind]}: ${job.step.toLowerCase() || 'começando'}…`,
      )
    : job.error
      ? alertBox('bad', 'Não deu certo', job.error)
      : alertBox('ok', 'Pronto', job.done);
  return h('div', { class: 'mb4' }, box);
}

function onView(d, v, { save, start }) {
  const busy = v.job && v.job.running;
  const options = menu(
    'Opções da volta ao minuto',
    v.choices.filter(n => n !== v.days).map(n => item('clock', `Guardar ${days(n)}`, () => save(n, 'Prazo salvo'))),
    item(
      'x',
      'Desligar',
      async () =>
        (await ask('Desligar a volta ao minuto? O histórico guardado é apagado, e o banco reinicia uma vez.')) &&
        save(0, 'Volta ao minuto desligada'),
      { danger: true },
    ),
  );
  return [
    jobBox(v.job),
    h(
      'div',
      { class: 'row between nw top' },
      kv({
        'Dá para voltar até': v.since ? `${clock(v.since_local)} (${ago(v.since)})` : 'ainda fazendo a primeira cópia',
        Prazo: days(v.days),
        'Espaço usado': bytes(v.bytes),
      }),
      can('admin') && !busy && options,
    ),
    can('admin') && !busy && v.since && backForm(d, v, start),
  ];
}

export async function goBackInTime(d) {
  const url = `/api/databases/${d.id}/minute`,
    first = await act(() => api('GET', url));
  if (!first) return;
  const box = h('div', {});
  let timer;
  const paint = v => {
    fill(box, ...(v.days ? onView(d, v, { save, start }) : offForm(d, v, save)));
    clearTimeout(timer);
    if (v.job && v.job.running) timer = setTimeout(refresh, 1500);
  };
  const refresh = async () => {
    if (!box.isConnected) return;
    const v = await api('GET', url).catch(() => null);
    if (!v) timer = setTimeout(refresh, 3000);
    else {
      paint(v);
      if (!v.job.running && v.job.kind === 'back') toast(v.job.error || v.job.done, !!v.job.error);
    }
  };
  const save = async (n, message) => {
    const v = await act(() => api('PUT', url, { days: n }), message);
    if (!v) return;
    paint(v);
    render();
  };
  const start = async body => {
    const v = await act(() => api('POST', url, body), null);
    if (v) paint(v);
  };
  paint(first);
  drawer(`Voltar ${d.name} no tempo`, 'A um minuto exato, dentro do prazo guardado', box);
}
