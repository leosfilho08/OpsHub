/* Celular: barra fixa embaixo com o uso do dia a dia e o menu em tela cheia com todo o resto. */
import { h } from './dom.js';
import { icon } from './icons.js';
import { logout } from './session.js';
import { S, isClient } from './state.js';
import { ROLE } from './format.js';

const PHONE = matchMedia('(max-width: 900px)');
const RECENT = 'tb_recent';

/** Os itens da barra: [endereço, nome curto] */
const tabs = () => [
  ['#/', 'Início'],
  ['#/apps', 'Aplicações'],
  isClient() ? ['#/org', 'Organização'] : ['#/docker', 'Containers'],
  ['#/inbox', 'Alertas'],
];

const rootOf = hash => '#/' + (hash.replace(/^#\/?/, '').split('/')[0] || '');
const plain = t =>
  t
    .normalize('NFD')
    .replace(/[\u0300-\u036f]/g, '')
    .toLowerCase();

function recent() {
  try {
    const list = JSON.parse(localStorage.getItem(RECENT) || '[]');
    return Array.isArray(list) ? list : [];
  } catch {
    return [];
  }
}

/** Marca a tela atual na barra e guarda os últimos lugares visitados (só o endereço da tela). */
function markPlace(hash) {
  const bar = document.querySelector('.tabbar');
  if (!bar) return;
  const inBar = tabs().some(t => t[0] === hash);
  bar.querySelectorAll('a').forEach(a => {
    a.classList.toggle('on', a.dataset.h === hash);
    if (a.dataset.h === hash) a.setAttribute('aria-current', 'page');
    else a.removeAttribute('aria-current');
  });
  bar.querySelector('button').classList.toggle('on', !inBar);
  if (inBar) return;
  try {
    localStorage.setItem(RECENT, JSON.stringify([hash, ...recent().filter(x => x !== hash)].slice(0, 5)));
  } catch {
    /* navegação privada: fica sem os recentes */
  }
}

/** sections: função que devolve [[nome da seção, [itens do menu]]] já com o que a pessoa pode ver */
function tabBar(sections) {
  // data-l reserva a largura do nome em negrito: o item ativo não empurra os vizinhos
  const label = name => h('span', { class: 'lb', 'data-l': name }, name);
  return h(
    'nav',
    { class: 'tabbar', 'aria-label': 'Atalhos' },
    tabs().map(([href, name]) => h('a', { href, 'data-h': href }, icon(href), label(name))),
    h('button', { type: 'button', 'aria-haspopup': 'dialog', onclick: () => openMenu(sections()) }, icon('more'), label('Menu')),
  );
}

function openMenu(sections) {
  const here = rootOf(location.hash),
    all = sections.flatMap(s => s[1]);
  const remove = () => {
    removeEventListener('popstate', remove);
    PHONE.removeEventListener('change', leave);
    menu.remove();
  };
  const leave = () => history.back(); // desfaz a entrada criada ao abrir, e o popstate fecha o menu
  // troca a entrada do menu pela tela escolhida: o "voltar" seguinte vai para a tela anterior, e não para o menu
  const pick = e => {
    const href = e.currentTarget.getAttribute('href');
    e.preventDefault();
    if (href === location.hash || (href === '#/' && !location.hash)) return leave();
    remove();
    location.replace(href);
  };
  const row = n =>
    h(
      'a',
      {
        href: n[0],
        class: n[0] === here ? 'on' : '',
        'aria-current': n[0] === here ? 'page' : null,
        'data-t': plain(`${n[1]} ${n[2]}`),
        onclick: pick,
      },
      icon(n[0]),
      h('span', {}, h('b', {}, n[1]), h('small', {}, n[2])),
    );
  const groups = sections.map(([name, items], i) => {
    const open = items.some(n => n[0] === here),
      id = 'mm-' + i;
    const head = h(
      'button',
      { type: 'button', 'aria-expanded': String(open), 'aria-controls': id },
      h('span', {}, name),
      icon('plus'),
      icon('minus'),
    );
    const box = h('section', { class: 'mm-g' + (open ? ' open' : '') }, h('h3', {}, head), h('div', { id }, items.map(row)));
    const set = on => {
      box.classList.toggle('open', on);
      head.setAttribute('aria-expanded', String(on));
    };
    head.onclick = () => set(!box.classList.contains('open'));
    return { box, set, open };
  });
  const last = recent()
    .filter(x => x !== here)
    .map(x => all.find(n => n[0] === x))
    .filter(Boolean)
    .slice(0, 2);
  const recents =
    last.length > 0 &&
    h(
      'section',
      { class: 'mm-r', 'aria-label': 'Recentes' },
      h('h3', {}, 'Recentes'),
      h(
        'div',
        {},
        last.map(n => h('a', { href: n[0], onclick: pick }, icon(n[0]), n[1])),
      ),
    );
  const none = h('p', { class: 'mm-none', role: 'status', hidden: true }, 'Nada encontrado. Tente outra palavra.');
  const search = h('input', { type: 'search', placeholder: 'Buscar no menu', 'aria-label': 'Buscar no menu', autocomplete: 'off' });
  search.oninput = () => {
    const t = plain(search.value.trim());
    let any = false;
    groups.forEach(g => {
      let n = 0;
      g.box.querySelectorAll('a').forEach(a => {
        a.hidden = !!t && !a.dataset.t.includes(t);
        if (!a.hidden) n++;
      });
      g.box.hidden = !n;
      g.set(t ? n > 0 : g.open);
      any = any || n > 0;
    });
    if (recents) recents.hidden = !!t;
    none.hidden = any;
  };
  const menu = h(
    'div',
    { class: 'modal mm' },
    h(
      'div',
      { class: 'card' },
      h(
        'header',
        {},
        h('h2', {}, 'Menu'),
        h('button', { type: 'button', class: 'btn icon ghost', 'aria-label': 'Fechar o menu', 'data-esc': '', onclick: leave }, icon('x')),
      ),
      h('div', { class: 'mm-s' }, icon('search'), search),
      recents,
      groups.map(g => g.box),
      none,
      h(
        'footer',
        {},
        h('div', {}, h('b', {}, S.user.username), h('small', {}, S.user.client || ROLE[S.user.role] || S.user.role)),
        h('a', { class: 'btn', href: '#/settings/acessibilidade', onclick: pick }, 'Acessibilidade'),
        h(
          'button',
          {
            type: 'button',
            class: 'btn',
            onclick: () => {
              leave();
              logout();
            },
          },
          'Sair',
        ),
      ),
    ),
  );
  history.pushState(null, '', location.href);
  addEventListener('popstate', remove);
  PHONE.addEventListener('change', leave);
  document.body.append(menu);
}

export { markPlace, tabBar };
