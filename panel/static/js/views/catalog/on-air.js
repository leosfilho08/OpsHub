/* Serviços do catálogo que deveriam estar no ar. A Visão geral, Aplicações e o Monitoramento usam esta mesma
   contagem, que é a do Grafana. Eles nunca se somam às aplicações: são contados e mostrados à parte. */
import { h } from '../../core/dom.js';
import { count, pct } from '../../core/format.js';
import { linked } from '../../core/places.js';
import { can } from '../../core/state.js';
import { dataTable } from '../../core/table.js';
import { badge, empty } from '../../core/ui.js';
import { address, openLink } from './access.js';

const SITUATION = { on: ['success', 'no ar'], off: ['failed', 'fora do ar'], wait: ['info', 'aguardando leitura'] };
const situation = s => (s.up == null ? 'wait' : s.up ? 'on' : 'off');
const STOPPED = 'O container parou. Ligue de novo em Catálogo, Instalados.';
const orDash = (value, text) => (value != null ? text(value) : h('span', { class: 'faint' }, '—'));
const hasServices = sv => !!sv && sv.list.length + sv.off > 0;

/** Número para o resumo da tela, no formato de `kpis`. Sem nada instalado, não aparece. */
function servicesKpi(sv, href) {
  if (!hasServices(sv)) return null;
  const on = sv.list.filter(s => s.up).length,
    down = sv.list.filter(s => s.up === 0).length,
    wait = sv.list.length - on - down;
  const notes = [
    down > 0 && `${down} fora do ar`,
    wait > 0 && `${wait} aguardando leitura`,
    sv.off > 0 && count(sv.off, 'desligado', 'desligados'),
  ].filter(Boolean);
  return [
    'Serviços do catálogo no ar',
    `${on} de ${sv.list.length}`,
    notes.join(', ') || 'todos respondendo',
    down ? 'warn' : on ? 'ok' : '',
    href,
  ];
}

const servicesTable = (sv, key) =>
  hasServices(sv) &&
  dataTable({
    key,
    title: 'Serviços do catálogo',
    rows: [...sv.list].sort((a, b) => (a.up ?? 1) - (b.up ?? 1) || a.title.localeCompare(b.title)),
    search: s => s.title + ' ' + s.name,
    placeholder: 'Buscar serviço',
    none: empty('Todos os serviços estão desligados', linked('Para usar um deles, ligue em Catálogo, Instalados.')),
    columns: [
      {
        name: 'Serviço',
        sort: s => s.title,
        cell: s => [
          can('admin') ? h('a', { href: '#/catalog/installed' }, s.title) : h('b', {}, s.title),
          s.name !== s.title && h('div', { class: 'hint' }, s.name),
        ],
      },
      {
        name: 'Situação',
        sort: s => s.up ?? 2,
        cell: s => [badge(...SITUATION[situation(s)]), s.up === 0 && h('span', { class: 'hint block mt1' }, linked(STOPPED))],
      },
      { name: 'CPU', sort: s => s.cpu ?? -1, cell: s => orDash(s.up ? s.cpu : null, v => pct(v)) },
      { name: 'Memória', sort: s => s.mem_mb ?? -1, cell: s => orDash(s.up ? s.mem_mb : null, v => Math.round(v) + ' MB') },
      // "Como abrir" libera o acesso pela rede, e isso é só do administrador
      { name: '', cls: 'act', cell: s => (can('admin') || address(s)) && openLink(s, 'sm') },
    ],
  });

/** Uma linha para a tela de aplicações: diz que os serviços existem, quais estão no ar e onde ficam. */
function servicesNote(sv) {
  const on = sv ? sv.list.filter(s => s.up).map(s => s.title) : [];
  if (!on.length) return null;
  const names = on.length > 3 ? on.slice(0, 3).join(', ') + ` e mais ${on.length - 3}` : on.join(', ');
  return h(
    'p',
    { class: 'hint mt3' },
    `Fora desta lista, ${count(on.length, 'serviço do catálogo está', 'serviços do catálogo estão')} no ar: ${names}. `,
    linked('Os serviços ficam em Catálogo, Instalados.'),
  );
}

export { servicesKpi, servicesNote, servicesTable, STOPPED };
