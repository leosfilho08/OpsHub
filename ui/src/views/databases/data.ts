/* Ver o que há em um banco: tabelas, primeiras linhas e uma consulta que só lê. */
import { act, api } from '../../core/api';
import { fill, h } from '../../core/dom';
import { bytes, count } from '../../core/format';
import { can } from '../../core/state';
import { dataTable } from '../../core/table';
import { btn, drawer, empty, field, sel } from '../../core/ui';

const WORDS = { mongo: ['Coleção', 'coleção', 'coleções'], redis: ['Chave', 'chave', 'chaves'] };
const word = d => WORDS[d.engine] || ['Tabela', 'tabela', 'tabelas'];
const HINT = {
  mongo: ['Filtro em JSON', '{"cidade": "Recife"}', 'Vazio mostra os primeiros documentos da coleção.'],
  redis: ['Comando', 'GET cliente:1', 'Só comandos que leem, como GET, HGETALL, LRANGE, SMEMBERS, ZRANGE, TTL e SCAN.'],
};
const drafts = new Map<number, string>(); // o que cada pessoa escreveu continua na tela quando ela troca de aba

const cell = v => (v == null ? h('span', { class: 'muted' }, 'vazio') : v);

function result(r) {
  if (!r.rows.length) return empty('Nenhum resultado', `A consulta levou ${r.ms} ms.`);
  return h(
    'div',
    {},
    h(
      'p',
      { class: 'hint mb3', role: 'status' },
      `${count(r.rows.length, 'linha', 'linhas')} em ${r.ms} ms.${r.more ? ' Há mais: a tela mostra só as primeiras.' : ''}`,
    ),
    h(
      'div',
      { class: 'dt-w dbrows', tabindex: 0, role: 'region', 'aria-label': 'Resultado' },
      h(
        'table',
        { class: 'keep' },
        h('thead', {}, h('tr', {}, ...r.columns.map(c => h('th', {}, c)))),
        h('tbody', {}, ...r.rows.map(row => h('tr', {}, ...row.map(v => h('td', {}, cell(v)))))),
      ),
    ),
  );
}

async function openTable(d, t) {
  const r = await act(() => api('POST', `/api/databases/${d.id}/rows`, { table: t.name, schema: t.schema }));
  if (r) drawer(t.name, 'As primeiras linhas. A leitura fica registrada na auditoria.', result(r));
}

function tablesTab(d) {
  const [one, , many] = word(d),
    list = d.usage.tables,
    schemas = new Set(list.map(t => t.schema)).size > 1 || d.engine === 'redis';
  return dataTable({
    key: 'db-tables-' + d.id,
    rows: list,
    order: [d.engine === 'redis' ? 0 : 2, d.engine === 'redis' ? 'asc' : 'desc'],
    search: t => t.name + ' ' + t.schema,
    placeholder: `Buscar ${one.toLowerCase()}`,
    none: empty(`Nenhuma ${one.toLowerCase()}`, 'O banco ainda está vazio.'),
    title: d.usage.total > list.length && `${list.length} de ${d.usage.total} ${many}`,
    columns: [
      {
        name: one,
        sort: t => t.name,
        cell: t => (can('admin') ? h('button', { class: 'linkish a', type: 'button', onclick: () => openTable(d, t) }, t.name) : t.name),
      },
      d.engine === 'redis'
        ? { name: 'Tipo', sort: t => t.schema, cell: t => t.schema }
        : { name: 'Linhas', sort: t => t.rows, cell: t => 'cerca de ' + t.rows.toLocaleString('pt-BR') },
      { name: 'Tamanho', sort: t => t.bytes, cell: t => bytes(t.bytes) },
      schemas && d.engine !== 'redis' && { name: 'Esquema', sort: t => t.schema, cell: t => t.schema },
    ].filter(Boolean),
  });
}

function queryTab(d) {
  const [label, sample, hint] = HINT[d.engine] || [
      'Consulta SQL',
      'SELECT * FROM tabela LIMIT 50',
      'Só leitura: o painel usa uma conta que não consegue mudar os dados. Até 200 linhas e 15 segundos.',
    ],
    text = h('textarea', { class: 'mono', rows: 6, spellcheck: 'false', placeholder: sample, name: 'query' }),
    collection =
      d.engine === 'mongo' &&
      sel(
        d.usage.tables.map(t => [t.name, t.name]),
        '',
      ),
    out = h('div', { class: 'mt4' });
  text.value = drafts.get(d.id) || '';
  text.addEventListener('input', () => drafts.set(d.id, text.value));
  const run = async () => {
    const r = await act(() =>
      api('POST', `/api/databases/${d.id}/query`, { query: text.value, collection: collection ? collection.value : '' }),
    );
    if (r) fill(out, result(r));
  };
  const go = btn('Consultar', run, 'pri');
  text.addEventListener('keydown', e => {
    if (e.key === 'Enter' && (e.ctrlKey || e.metaKey)) {
      e.preventDefault();
      go.click();
    }
  });
  return h(
    'div',
    {},
    collection && field('Coleção', collection),
    field(label, text, '', hint),
    h('div', { class: 'row mt4' }, go, h('span', { class: 'hint' }, 'Ctrl+Enter também consulta. Cada consulta fica na auditoria.')),
    out,
  );
}

export { queryTab, tablesTab, word };
