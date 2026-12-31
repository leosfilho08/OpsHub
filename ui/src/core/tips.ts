/* Dicas ao passar o mouse (ou ao chegar com o Tab). Trocam a dica do navegador, que é pequena, demora e não aparece no teclado. */
// Qualquer elemento com `title` ganha a dica. Segue a WCAG 1.4.13: Esc fecha, dá para passar o mouse por cima e ela não some sozinha.
import { prefs } from './prefs';

const WAIT: Record<string, number> = { now: 0, short: 350, long: 900 };
const bubble = document.createElement('div');
bubble.className = 'tip';
bubble.id = 'tip';
bubble.setAttribute('role', 'tooltip');
bubble.hidden = true;

let owner: Element | null = null,
  text = '',
  timer: number | undefined;

function place() {
  const r = owner!.getBoundingClientRect(),
    b = bubble.getBoundingClientRect(),
    gap = 8;
  const above = r.top - b.height - gap;
  bubble.style.top = Math.max(gap, above >= gap ? above : r.bottom + gap) + 'px';
  bubble.style.left = Math.min(Math.max(gap, r.left + r.width / 2 - b.width / 2), Math.max(gap, innerWidth - b.width - gap)) + 'px';
}

function show() {
  if (!owner || !owner.isConnected) return close();
  bubble.textContent = text;
  bubble.hidden = false;
  if (!owner.hasAttribute('aria-describedby') && owner.getAttribute('aria-label') !== text) owner.setAttribute('aria-describedby', 'tip');
  place();
}

function close() {
  clearTimeout(timer);
  bubble.hidden = true;
  if (!owner) return;
  if (!owner.hasAttribute('title')) owner.setAttribute('title', text); // devolve o texto original
  if (owner.getAttribute('aria-describedby') === 'tip') owner.removeAttribute('aria-describedby');
  owner = null;
}

function open(el: Element) {
  if (el === owner) return (clearTimeout(timer), void (bubble.hidden && (timer = setTimeout(show, WAIT[prefs().tip_delay]))));
  close();
  owner = el;
  text = el.getAttribute('title')!;
  el.removeAttribute('title'); // sem isto o navegador mostraria a dica dele por cima
  if (prefs().tips === 'on') timer = setTimeout(show, WAIT[prefs().tip_delay]);
}

const leave = () => {
  clearTimeout(timer);
  timer = setTimeout(close, 120); // tempo de o mouse chegar até a dica
};

document.addEventListener('pointerover', e => {
  if (e.pointerType === 'touch') return;
  if (bubble.contains(e.target as Node)) return clearTimeout(timer);
  if (owner && owner.contains(e.target as Node)) return open(owner);
  const el = (e.target as HTMLElement).closest && (e.target as HTMLElement).closest('[title]');
  if (el && el.getAttribute('title') && !el.closest('svg,iframe')) open(el);
  else if (owner) leave();
});
document.documentElement.addEventListener('pointerleave', close);
document.addEventListener('focusin', e => {
  const el = e.target;
  if ((el as HTMLElement).getAttribute && (el as HTMLElement).getAttribute('title') && (el as HTMLElement).matches(':focus-visible'))
    open(el as HTMLElement);
});
document.addEventListener('focusout', close);
document.addEventListener('pointerdown', close);
addEventListener('scroll', close, { capture: true, passive: true });
document.addEventListener(
  'keydown',
  e => {
    if (e.key !== 'Escape' || bubble.hidden) return;
    e.stopPropagation(); // o primeiro Esc fecha só a dica, não a janela aberta
    close();
  },
  true,
);
document.documentElement.append(bubble); // fora do <body>: o tamanho do texto não desloca a conta da posição
