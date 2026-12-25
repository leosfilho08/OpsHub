/* Janela da busca rápida: campo no centro da tela, resultados por assunto a cada letra e uso inteiro pelo teclado.
   Aqui ficam a comparação e a janela; o que se pode encontrar vem de views/search.js.

   Item: { id, kind, title, sub?, icon, keys?, boost?, href? | run?, external? }
   keys é texto que também vale na busca, mas pesa menos que o título. run é para o que não é só abrir um endereço. */
import { fill, h } from './dom.js';
import { icon } from './icons.js';

const PHONE = matchMedia('(max-width: 900px)');
const PER_GROUP = 5;
const MAX_ROWS = 30;
const FILLER = new Set('a o as os de do da dos das em no na nos nas e um uma para com'.split(' '));

// sem acento e em minúsculas, letra por letra: o tamanho não muda, e o complemento do que foi digitado sai do título original
const flat = t => [...String(t ?? '')].map(c => c.normalize('NFD').replace(/\p{M}/gu, '').toLowerCase()[0] || c).join('');
const plain = t =>
  flat(t)
    .replace(/[^a-z0-9]+/g, ' ')
    .trim();

function wordsOf(query) {
  const all = plain(query).split(' ').filter(Boolean),
    main = all.filter(w => !FILLER.has(w));
  return main.length ? main : all;
}

/** Uma letra trocada, a mais, a menos ou fora de ordem no começo da palavra? */
function almost(word, target) {
  const near = (a, b) => {
    let i = 0;
    while (i < a.length && a[i] === b[i]) i++;
    if (i >= a.length) return true;
    const rest = (x, y) => b.slice(y).startsWith(a.slice(x));
    return rest(i + 1, i + 1) || rest(i + 1, i) || rest(i, i + 1) || (a[i] === b[i + 1] && a[i + 1] === b[i] && rest(i + 2, i + 2));
  };
  return word.length >= 4 && target.split(' ').some(t => t.length >= 3 && near(word, t));
}

/** Prepara o texto uma vez só; a cada letra digitada sobra comparar. */
const prepare = list => list.map(it => ({ it, title: ' ' + plain(it.title), keys: ' ' + plain(`${it.sub || ''} ${it.keys || ''}`) }));

function score(e, query, words, loose) {
  let sum = 0;
  for (const w of words) {
    if (e.title.startsWith(' ' + w)) sum += 10;
    else if (e.title.includes(' ' + w)) sum += 8;
    else if (w.length > 1 && e.title.includes(w)) sum += 5;
    else if (e.keys.includes(' ' + w)) sum += 3;
    else if (w.length > 2 && e.keys.includes(w)) sum += 1.5;
    else if (loose && almost(w, e.title.trim())) sum += 1;
    else return -1;
  }
  const whole = e.title === ' ' + query ? 10 : e.title.startsWith(' ' + query) ? 6 : 0;
  return sum / words.length + whole + (e.it.boost || 0);
}

/** Resultados em grupos, o grupo do melhor resultado primeiro: [[nome, itens, total]] */
function search(entries, text) {
  const words = wordsOf(text),
    query = plain(text);
  if (!words.length) return [];
  const run = loose => entries.map(e => [score(e, query, words, loose), e.it]).filter(x => x[0] >= 0);
  let found = run(false);
  if (!found.length) found = run(true);
  found.sort((a, b) => b[0] - a[0]);
  const groups = new Map();
  for (const [, it] of found) {
    if (!groups.has(it.kind)) groups.set(it.kind, []);
    groups.get(it.kind).push(it);
  }
  let left = MAX_ROWS;
  return [...groups].flatMap(([name, items]) => {
    const shown = items.slice(0, Math.min(PER_GROUP, left));
    left -= shown.length;
    return shown.length ? [[name, shown, items.length]] : [];
  });
}

/** Título com o trecho digitado em destaque. */
function marked(title, words) {
  const low = flat(title),
    on = new Set();
  for (const w of words) {
    const at = [...low.matchAll(/[a-z0-9]+/g)].find(m => m[0].startsWith(w)),
      i = at ? at.index : low.indexOf(w);
    if (i >= 0) for (let k = 0; k < w.length; k++) on.add(i + k);
  }
  const chars = [...title],
    out = [];
  chars.forEach((c, i) => {
    const last = out[out.length - 1];
    if (last && last.on === on.has(i)) last.text += c;
    else out.push({ on: on.has(i), text: c });
  });
  return out.map(p => (p.on ? h('mark', {}, p.text) : p.text));
}

/**
 * groups(): grupos mostrados com o campo vazio · entries(): itens já preparados · busy(): ainda chegando dados?
 * onPick(item): guardar nos recentes · inHistory: o "voltar" do celular já tem uma entrada para esta janela
 * Devolve { refresh, close }.
 */
function openPalette({ groups, entries, busy, onPick, onClose, inHistory }) {
  const phone = PHONE.matches;
  let rows = [],
    at = 0,
    moved = false, // só guarda o lugar de quem já escolheu com as setas ou o mouse
    waiting = false;
  const input = h('input', {
    type: 'text',
    class: 'pal-q',
    role: 'combobox',
    placeholder: 'Buscar no painel inteiro',
    'aria-label': 'Buscar no painel inteiro',
    'aria-expanded': 'true',
    'aria-controls': 'pal-list',
    'aria-autocomplete': 'both',
    autocomplete: 'off',
    autocapitalize: 'off',
    spellcheck: false,
    enterkeyhint: 'go',
  });
  const ghost = h('div', { class: 'pal-ghost', 'aria-hidden': 'true' }),
    list = h('div', { class: 'pal-list', id: 'pal-list', role: 'listbox', 'aria-label': 'Resultados' }),
    say = h('span', { class: 'sr-only', role: 'status' });

  const remove = () => {
    removeEventListener('popstate', remove);
    box.remove();
    onClose();
  };
  /** Fecha. No celular, desfaz antes a entrada do histórico criada ao abrir. */
  const close = () =>
    new Promise(done => {
      if (!phone) {
        remove();
        return done();
      }
      addEventListener('popstate', () => done(), { once: true });
      history.back();
    });

  async function pick(it, newTab) {
    if (!it) return;
    onPick(it);
    if (it.href && (it.external || newTab)) {
      window.open(it.href, '_blank', 'noopener');
      return close();
    }
    if (it.run) {
      await close();
      return it.run();
    }
    if (it.href === (location.hash || '#/')) return close();
    remove();
    // no celular, a tela escolhida fica no lugar da busca: o "voltar" seguinte vai para a tela anterior
    if (phone) location.replace(it.href);
    else location.hash = it.href;
  }

  /** O que falta para completar o título do resultado marcado, se ele começa com o que foi digitado. */
  function rest() {
    const row = rows[at],
      q = input.value;
    return row && q && flat(row.it.title).startsWith(flat(q)) ? row.it.title.slice(q.length) : '';
  }
  function paint(scroll) {
    rows.forEach((r, i) => {
      r.el.classList.toggle('on', i === at);
      r.el.setAttribute('aria-selected', String(i === at));
    });
    if (rows[at]) {
      input.setAttribute('aria-activedescendant', rows[at].el.id);
      if (scroll) (at ? rows[at].el : list.firstElementChild).scrollIntoView({ block: 'nearest' });
    } else input.removeAttribute('aria-activedescendant');
    const tail = input.scrollWidth > input.clientWidth ? '' : rest();
    fill(ghost, tail && [h('span', {}, input.value), tail]);
  }

  function draw(keepRow) {
    const kept = keepRow && moved && rows[at] && rows[at].it.id,
      text = input.value,
      words = wordsOf(text),
      shown = words.length ? search(entries(), text) : groups();
    rows = [];
    const option = it => {
      const el = h(
        it.href ? 'a' : 'div',
        { class: 'pal-i', id: 'pal-' + rows.length, role: 'option', href: it.href, tabindex: '-1' },
        icon(it.icon),
        h('span', { class: 'pal-t' }, h('b', {}, marked(it.title, words)), it.sub && h('small', {}, it.sub)),
        it.external ? icon('external') : icon('next'),
      );
      const i = rows.push({ it, el }) - 1;
      el.onmousemove = () => {
        if (at === i) return;
        at = i;
        moved = true;
        paint();
      };
      el.onclick = e => {
        if (e.ctrlKey || e.metaKey || e.shiftKey) return onPick(it); // o navegador abre em outra aba
        e.preventDefault();
        pick(it);
      };
      return el;
    };
    fill(
      list,
      shown.map(([name, items, total], g) =>
        h(
          'div',
          { role: 'group', 'aria-labelledby': 'pal-g' + g },
          h('div', { class: 'pal-g', id: 'pal-g' + g }, name, total > items.length && h('span', {}, `${items.length} de ${total}`)),
          items.map(option),
        ),
      ),
      !rows.length &&
        h(
          'p',
          { class: 'pal-none' },
          busy()
            ? 'Procurando…'
            : ['Nada encontrado para ', h('b', {}, text.trim()), '. Tente o nome de uma aplicação, de uma tela ou de um ajuste.'],
        ),
    );
    at = Math.max(
      0,
      rows.findIndex(r => r.it.id === kept),
    );
    say.textContent = !words.length || (busy() && !rows.length) ? '' : rows.length ? `${rows.length} resultados` : 'Nada encontrado';
    paint();
    if (!keepRow) list.scrollTop = 0;
  }

  input.oninput = () => {
    waiting = moved = false;
    draw();
  };
  input.onkeydown = e => {
    if (e.isComposing) return;
    const end = input.selectionStart === input.value.length && input.selectionEnd === input.value.length;
    if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
      e.preventDefault();
      moved = true;
      if (rows.length) at = (at + (e.key === 'ArrowDown' ? 1 : -1) + rows.length) % rows.length;
      paint(true);
    } else if (e.key === 'Enter') {
      e.preventDefault();
      if (rows.length) pick(rows[at].it, e.ctrlKey || e.metaKey);
      else waiting = busy(); // digitou e confirmou antes de a lista chegar: abre assim que ela chegar
    } else if (e.key === 'Tab' || (e.key === 'ArrowRight' && end && rest())) {
      // o foco fica no campo: Tab completa, e Esc sai
      e.preventDefault();
      e.stopPropagation();
      if (!rest()) return;
      input.value = rows[at].it.title + ' ';
      input.setSelectionRange(input.value.length, input.value.length);
      draw();
    }
  };

  const key = (k, text) => h('span', {}, h('kbd', {}, k), text);
  const box = h(
    'div',
    { class: 'modal pal', onclick: e => e.target === box && void close() },
    h(
      'div',
      { class: 'card' },
      h('h2', { class: 'sr-only' }, 'Busca rápida'),
      h(
        'div',
        { class: 'pal-h' },
        icon('search'),
        h('div', { class: 'pal-f' }, ghost, input),
        h(
          'button',
          { type: 'button', class: 'btn ghost sm', 'data-esc': '', 'aria-label': 'Fechar a busca', onclick: () => close() },
          'Fechar',
        ),
      ),
      list,
      h(
        'div',
        { class: 'pal-k', 'aria-hidden': 'true' },
        key('↑↓', 'escolher'),
        key('Enter', 'abrir'),
        key('Tab', 'completar'),
        key('Esc', 'fechar'),
      ),
      say,
    ),
  );
  if (phone) {
    if (!inHistory) history.pushState(null, '', location.href);
    addEventListener('popstate', remove);
  }
  document.body.append(box);
  draw();
  input.focus();
  return {
    close,
    refresh: () => {
      if (!box.isConnected) return;
      draw(true);
      if (waiting && rows.length) pick(rows[0].it);
      waiting = waiting && busy();
    },
  };
}

export { openPalette, prepare };
