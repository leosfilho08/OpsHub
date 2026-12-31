/* Log de container para ler: hora daqui no lugar da UTC, cor pela gravidade e filtros. O texto entra sempre como texto. */
import { fill, h } from './dom';

const STAMP = /^(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d)(?:\.(\d{1,3})\d*)?Z ?/;
const COLORS = /\x1b\[[0-9;?]*[A-Za-z]/g;
const BAD =
  /\b(?:error|erro|fatal|panic|critical|exception|traceback|unhandled|falhou|failed|denied)\b|(?:Error|Exception):|\b(?:ERR|E)\]|"level":\s*"?(?:error|fatal|50|60)\b|\s5\d\d\s\d+\s*$/i;
const WARN = /\b(?:warn|warning|aviso|deprecated)\b|"level":\s*"?(?:warn|40)\b/i;
const CLEAN = /\b(?:0|no|sem|nenhum) (?:errors?|erros?|warnings?|avisos?)\b/i;
const NEXT = /^(?:\s+\S|Caused by:|Traceback|\w+(?:Error|Exception)\b)/; // continuação da mesma mensagem (pilha de chamadas)

export interface LogRow {
  at: Date | null;
  text: string;
  level: string;
}

const twoDigits = (n: number) => String(n).padStart(2, '0');

/** "2026-12-26T20:01:02.123456789Z texto" → { at: Date, text, level }. Linha sem hora continua valendo, com at nulo. */
function parseLog(raw: string) {
  let last = '';
  return String(raw || '')
    .split('\n')
    .map(line => {
      const m = STAMP.exec(line),
        text = (m ? line.slice(m[0].length) : line).replace(COLORS, '');
      const own = CLEAN.test(text) ? '' : BAD.test(text) ? 'bad' : WARN.test(text) ? 'warn' : '';
      const level = own || (last && NEXT.test(text) ? last : '');
      last = level;
      return { at: m ? new Date(`${m[1]}.${(m[2] || '0').padEnd(3, '0')}Z`) : null, text, level };
    });
}

/** Só a hora quando é de hoje; com o dia quando não é. */
const stamp = (at: Date) => {
  const time = `${twoDigits(at.getHours())}:${twoDigits(at.getMinutes())}:${twoDigits(at.getSeconds())}`;
  return at.toDateString() === new Date().toDateString() ? time : `${twoDigits(at.getDate())}/${twoDigits(at.getMonth() + 1)} ${time}`;
};
const asText = (rows: LogRow[]) => rows.map(r => (r.at ? stamp(r.at) + '  ' : '') + r.text).join('\n');

const line = (r: LogRow) =>
  h(
    'div',
    { class: r.level || null },
    r.at && h('time', { class: 'log-at', dateTime: r.at.toISOString(), title: r.at.toLocaleString('pt-BR') }, stamp(r.at)),
    r.level && h('span', { class: 'sr-only' }, r.level === 'bad' ? 'erro: ' : 'aviso: '),
    r.text || ' ',
  );

const SHOWS: Record<string, (r: LogRow) => boolean> = { all: () => true, warn: r => r.level !== '', bad: r => r.level === 'bad' };

/** Quadro do log. `set(texto)` troca o conteúdo sem perder a rolagem; `show(filtro, palavra)` escolhe as linhas; `text()` devolve o que está à vista. */
function logView(label, { empty = '(vazio)', cls = '' } = {}) {
  const node = h('div', { class: 'log log-rows ' + cls, tabindex: 0, role: 'region', 'aria-label': label });
  let raw = null,
    rows: any[] = [],
    level = 'all',
    word = '';
  const visible = () => {
    const w = word.toLowerCase();
    return rows.filter(r => SHOWS[level](r) && (!w || r.text.toLowerCase().includes(w)));
  };
  const paint = () => {
    const atEnd = node.scrollHeight - node.scrollTop - node.clientHeight < 24,
      top = node.scrollTop,
      list = visible();
    fill(node, list.length ? list.map(line) : h('div', { class: 'muted' }, rows.length ? 'Nenhuma linha combina com o filtro.' : empty));
    node.scrollTop = atEnd ? node.scrollHeight : top;
  };
  return {
    node,
    set(text) {
      if (text === raw) return;
      raw = text;
      rows = text ? parseLog(text.replace(/\n+$/, '')) : [];
      paint();
    },
    show(l, w) {
      level = l;
      word = w;
      paint();
    },
    toEnd: () => (node.scrollTop = node.scrollHeight),
    text: () => asText(visible()),
    counts: () => ({ bad: rows.filter(r => r.level === 'bad').length, total: rows.length }),
  };
}

/** As últimas linhas que a aplicação escreveu, tiradas do log de uma etapa; sem elas, o fim do próprio log. */
function appTail(log, max = 12) {
  const all = String(log || '')
      .split('\n')
      .filter(l => l.trim()),
    own = all.filter((l, i) => STAMP.test(l) && l.replace(STAMP, '').trim() !== '' && i >= 0);
  return { own: own.length > 0, text: (own.length ? own : all).slice(-max).join('\n') };
}

export { appTail, logView, parseLog };
