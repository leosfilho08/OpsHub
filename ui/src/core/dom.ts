/* Criação de elementos. Tudo que vem do servidor entra como TEXTO (h() cria nós de texto), nunca como HTML. */
import type { Attrs, Kid } from './types';

function h<K extends keyof HTMLElementTagNameMap>(tag: K, attrs?: Attrs, ...kids: Kid[]): HTMLElementTagNameMap[K];
function h(tag: string, attrs?: Attrs, ...kids: Kid[]): HTMLElement;
function h(tag: string, attrs?: Attrs, ...kids: Kid[]) {
  const el: any = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v === false || v == null) continue;
    if (k === 'class') el.className = v;
    // o retorno é descartado: num onclick, devolver `false` cancela o clique (`e => aberto && fechar()` travava caixas de marcar e links)
    else if (k.startsWith('on')) el[k] = e => void v.call(el, e);
    else if (k in el && k !== 'list') el[k] = v;
    else el.setAttribute(k, v === true ? '' : v);
  }
  // sem marcador no CSS, o VoiceOver do Safari deixa de dizer que é uma lista e quantos itens ela tem
  if ((tag === 'ul' || tag === 'ol') && !el.hasAttribute('role')) el.setAttribute('role', 'list');
  return add(el, ...kids);
}

const svg = (tag: string, attrs?: Attrs, ...kids: (Node | string)[]) => {
  const e = document.createElementNS('http://www.w3.org/2000/svg', tag);
  for (const [k, v] of Object.entries(attrs || {})) e.setAttribute(k, v);
  kids.forEach(k => e.append(k));
  return e;
};

const fill = <E extends Element>(el: E, ...kids: Kid[]): E => {
  el.replaceChildren();
  return add(el, ...kids);
};

const add = <E extends Element>(el: E, ...kids: Kid[]): E => {
  for (const c of kids.flat(9 as 1)) if (c != null && c !== false) el.append(c instanceof Node ? c : document.createTextNode(String(c)));
  return el;
};

const scripts = new Map<string, Promise<unknown>>();
/** Carrega um script uma vez só; quem pedir de novo espera o mesmo carregamento. Se falhar, a próxima chamada tenta outra vez. */
const loadScript = (src: string) => {
  if (!scripts.has(src))
    scripts.set(
      src,
      new Promise((res, rej) => {
        const s = h('script', { src, async: true });
        s.onload = res;
        s.onerror = () => {
          scripts.delete(src);
          s.remove();
          rej(new Error('não consegui carregar uma parte da tela. Confira a conexão e tente de novo'));
        };
        document.head.append(s);
      }),
    );
  return scripts.get(src);
};

/** O elemento recebe texto digitado (campo ou editor de código)? */
const isTyping = (el: any): boolean => !!el && (/^(INPUT|TEXTAREA|SELECT)$/.test(el.tagName) || el.isContentEditable);

export { add, fill, h, isTyping, loadScript, svg };
