/* O fuso dos horários: que horas são para o painel e, para o administrador, onde mudar. Aparece ao lado de todo campo de horário. */
import { act, api } from './api.js';
import { fill, h } from './dom.js';
import { can, isClient } from './state.js';
import { field, modal } from './ui.js';

const ZONES = [
  ['', 'O do servidor'],
  ['America/Sao_Paulo', 'Brasília, Sul e Sudeste'],
  ['America/Recife', 'Recife e Nordeste'],
  ['America/Belem', 'Belém'],
  ['America/Manaus', 'Manaus'],
  ['America/Cuiaba', 'Cuiabá'],
  ['America/Campo_Grande', 'Campo Grande'],
  ['America/Rio_Branco', 'Rio Branco'],
  ['America/Noronha', 'Fernando de Noronha'],
  ['Europe/Lisbon', 'Lisboa'],
  ['UTC', 'UTC'],
];

function changeZone(clock, done) {
  const known = ZONES.some(z => z[0] === clock.timezone);
  const pick = h(
    'select',
    {},
    [...ZONES, ...(known ? [] : [[clock.timezone, clock.timezone]])].map(([v, label]) =>
      h('option', { value: v, selected: v === clock.timezone }, label),
    ),
  );
  modal(
    'Fuso horário do OpsHub',
    h(
      'div',
      {},
      field('Fuso', pick),
      h('p', { class: 'hint mt3' }, 'Vale para o horário de publicar, as tarefas agendadas, os testes e o Ansible.'),
    ),
    async () => {
      const r = await act(() => api('PUT', '/api/clock', { timezone: pick.value }), 'Fuso horário salvo');
      if (!r) return false;
      done(r);
    },
  );
}

/** Linha com a hora do painel. `changed()` roda quando o administrador troca o fuso. */
export function clockLine(changed = () => {}) {
  const line = h('p', { class: 'hint m0' });
  const paint = c =>
    fill(
      line,
      `No relógio do OpsHub são ${c.now} (${c.name}).`,
      can('admin') &&
        !isClient() && [
          ' ',
          h('button', { type: 'button', class: 'linkish a', onclick: () => changeZone(c, r => (paint(r), changed())) }, 'Mudar o fuso'),
        ],
    );
  api('GET', '/api/clock').then(paint, () => {});
  return line;
}
