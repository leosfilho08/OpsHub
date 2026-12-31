/* Monitoramento, Logs: procura uma palavra nos logs de todas as aplicações de uma vez. */
import { act, api, saveText } from '../../core/api';
import { fill, h } from '../../core/dom';
import { count, num, when } from '../../core/format';
import { highlight } from '../../core/highlight';
import { can } from '../../core/state';
import { dataTable } from '../../core/table';
import { alertBox, btn, chk, empty, hold, modal, sel } from '../../core/ui';

const PERIODS = [
  [0.25, 'Últimos 15 minutos'],
  [1, 'Última hora'],
  [6, 'Últimas 6 horas'],
  [24, 'Último dia'],
  [168, 'Últimos 7 dias'],
];
const LINK = { app: '#/apps/', database: '#/databases', service: '#/catalog/installed' };

// A última busca continua na tela quando a pessoa abre um resultado e volta
let kept: { q: string; hours: number; errors: boolean; scope: string | null; found: any } = {
  q: '',
  hours: 1,
  errors: false,
  scope: null,
  found: null,
};

/** As mesmas palavras que o servidor procurou: entre aspas vale a frase inteira. */
const wordsOf = q => [...q.matchAll(/"([^"]+)"|(\S+)/g)].map(m => m[1] || m[2]);
const placeName = p => p.name + (p.part ? ', ' + p.part : '');
const placeLink = p => LINK[p.kind] + (p.kind === 'app' ? p.id + '/logs' : '');
const clock = at => {
  const d = new Date(at * 1000),
    time = d.toLocaleTimeString('pt-BR');
  return d.toDateString() === new Date().toDateString()
    ? time
    : `${d.toLocaleDateString('pt-BR', { day: '2-digit', month: '2-digit' })} ${time}`;
};
const asText = lines => lines.map(l => `${when(l.at)}  ${placeName(l)}  ${l.text}`).join('\n');

async function around(line) {
  const r = await act(() => api('GET', '/api/logs/around?' + new URLSearchParams({ container: line.container, at: line.at })));
  if (!r) return;
  const rows = r.lines.map(l =>
    h(
      'div',
      { class: l.at === line.at && l.text === line.text ? 'here' : null },
      h('span', { class: 'log-at' }, l.at ? clock(l.at) : ''),
      l.text,
    ),
  );
  modal(
    'Em volta desta linha: ' + placeName(line),
    h('div', {}, h('div', { class: 'log log-rows', tabindex: 0, role: 'region', 'aria-label': 'Linhas em volta' }, rows)),
    null,
    null,
    'wide',
  );
}

function results({ found, q }) {
  const words = wordsOf(q),
    { lines, total, places, problems } = found;
  const note =
    total > lines.length
      ? `${num(total, 0)} linhas encontradas. Aqui estão as ${lines.length} mais novas; diminua o período ou escreva mais uma palavra para ver o resto.`
      : `${count(total, 'linha encontrada', 'linhas encontradas')} em ${count(found.searched, 'lugar procurado', 'lugares procurados')}, em ${found.seconds < 1 ? 'menos de 1 s' : num(found.seconds) + ' s'}.`;
  return h(
    'div',
    { class: 'stack mt4' },
    problems.length > 0 && alertBox('warn', 'Parte dos logs não pôde ser lida', problems.map(p => `${p.name}: ${p.why}`).join('. ') + '.'),
    total === 0
      ? empty(
          'Nada encontrado',
          `Nenhuma linha combina em ${count(found.searched, 'lugar procurado', 'lugares procurados')}. Aumente o período ou use menos palavras.`,
        )
      : [
          h('p', { class: 'hint m0', role: 'status' }, note),
          dataTable({
            key: 'log-lines',
            rows: lines,
            size: 50,
            filters:
              places.length > 1
                ? [
                    {
                      id: 'place',
                      label: 'Todos os lugares',
                      options: places.map(p => [p.container, `${placeName(p)} (${num(p.total, 0)})`]),
                      test: (l, container) => l.container === container,
                    },
                  ]
                : [],
            search: l => l.text,
            placeholder: 'Filtrar o que apareceu',
            actions: btn('Baixar', () => saveText('busca-nos-logs.log', asText(lines)), 'sm', { icon: 'download' }),
            columns: [
              {
                name: 'Quando',
                cls: 'nowrap',
                sort: l => l.at,
                cell: l => h('span', { class: 'muted', title: when(l.at) }, clock(l.at)),
              },
              { name: 'Onde', cls: 'nowrap', sort: placeName, cell: l => h('a', { href: placeLink(l) }, placeName(l)) },
              { name: 'Linha', cls: 'log-line', cell: l => h('span', { class: 'mono wrap' }, highlight(l.text, words)) },
              {
                name: '',
                cls: 'act',
                cell: l => btn('Em volta', () => around(l), 'sm ghost', { title: 'Ver o que aconteceu antes e depois' }),
              },
            ],
          }),
        ],
  );
}

async function logs(scope = '') {
  if (!can('dev')) return empty('Sem acesso aos logs', 'Só desenvolvedores e administradores veem os logs.');
  const apps = await api('GET', '/api/apps');
  if (kept.scope !== scope) kept = { ...kept, scope, found: null };
  const q = h('input', {
    type: 'search',
    value: kept.q,
    placeholder: 'Palavra ou "frase exata"',
    'aria-label': 'O que procurar nos logs',
    autocomplete: 'off',
    maxlength: 200,
  });
  const hours = sel(PERIODS, kept.hours, false, 'Período');
  const where = sel(
    [
      ['', 'Todas as aplicações'],
      ['infra', can('admin') ? 'Bancos e serviços' : 'Bancos de dados'],
      ['all', 'Tudo'],
      ...apps.map(a => [String(a.id), a.name]),
    ],
    scope,
    false,
    'Onde procurar',
  );
  const [onlyErrors, errors] = chk('Só linhas de erro', kept.errors);
  const out = h('div');
  const go = h('button', { class: 'btn pri' }, 'Procurar');
  const start = () =>
    fill(
      out,
      empty(
        'Procure em todas as aplicações de uma vez',
        'Escreva um pedaço da mensagem, um código ou o nome de um cliente. A versão anterior de cada aplicação também entra, por até 7 dias.',
        btn('Ver os erros da última hora', () => {
          Object.assign(q, { value: '' });
          Object.assign(errors, { checked: true });
          hours.value = '1';
          return search();
        }),
      ),
    );
  let asked = 0;
  async function search() {
    const mine = ++asked;
    const params = new URLSearchParams({ q: q.value.trim(), hours: hours.value, in: where.value, ...(errors.checked && { errors: '1' }) });
    await hold(go, async () => {
      const found = await act(() => api('GET', '/api/logs/search?' + params));
      if (!found || mine !== asked) return;
      kept = { q: q.value.trim(), hours: Number(hours.value), errors: errors.checked, scope, found };
      fill(out, results(kept));
    });
  }
  const form = h(
    'form',
    {
      class: 'log-find',
      role: 'search',
      onsubmit: e => {
        e.preventDefault();
        search();
      },
    },
    q,
    hours,
    where,
    onlyErrors,
    go,
  );
  if (kept.found) fill(out, results(kept));
  else start();
  return h('div', {}, form, out);
}

export { logs };
