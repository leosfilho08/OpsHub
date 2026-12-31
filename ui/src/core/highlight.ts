/* Destaque do que foi procurado dentro de um texto. */
import { h } from './dom';

/** Sem acento e em minúsculas, letra por letra: o tamanho não muda, e cada posição continua valendo no texto original. */
const flat = (t: unknown) => [...String(t ?? '')].map(c => c.normalize('NFD').replace(/\p{M}/gu, '').toLowerCase()[0] || c).join('');

/** Texto partido em pedaços comuns e em destaque. `on`: posições em destaque. */
function pieces(text: string, on: Set<number>) {
  const out: { on: boolean; text: string }[] = [];
  [...text].forEach((c, i) => {
    const last = out[out.length - 1];
    if (last && last.on === on.has(i)) last.text += c;
    else out.push({ on: on.has(i), text: c });
  });
  return out.map(p => (p.on ? h('mark', {}, p.text) : p.text));
}

/** Todas as vezes em que cada palavra aparece. */
function highlight(text: string, words: string[]) {
  const low = flat(text),
    on = new Set<number>();
  for (const w of words.map(flat).filter(Boolean))
    for (let i = low.indexOf(w); i >= 0; i = low.indexOf(w, i + w.length)) for (let k = 0; k < w.length; k++) on.add(i + k);
  return on.size ? pieces(text, on) : [text];
}

export { flat, highlight, pieces };
