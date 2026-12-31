/* Faixas que rolam para o lado (abas, etapas da pipeline): a borda some aos poucos do lado em que ainda há o que ver. */
const seen = new ResizeObserver(list => list.forEach(e => update(e.target as HTMLElement)));

function update(el: HTMLElement) {
  el.classList.toggle('more-left', el.scrollLeft > 1);
  el.classList.toggle('more-right', el.scrollLeft + el.clientWidth < el.scrollWidth - 1);
}

/** Liga a sombra de borda e devolve o mesmo elemento. O observador larga o elemento sozinho quando ele sai da tela. */
function edges(el: HTMLElement) {
  if (el.classList.contains('edges')) return el;
  el.classList.add('edges');
  el.addEventListener('scroll', () => update(el), { passive: true });
  seen.observe(el);
  return el;
}

export { edges };
