/* Celular: barra fixa embaixo com o uso do dia a dia e o menu em tela cheia com todo o resto. */
import { h } from './dom';
import { icon, tile } from './icons';
import { explain } from './layout';
import { logout } from './session';
import { EXTRA, S, isClient } from './state';
import { ROLE } from './format';

const PHONE = matchMedia('(max-width: 900px)');
const RECENT = 'tb_recent';

/** Os itens da barra: [endereço, nome curto] */
const tabs = () => [
  ['#/', 'Início'],
  ['#/apps', 'Aplicações'],
  isClient() ? ['#/org', 'Organização'] : ['#/docker', 'Containers'],
  ['#/inbox', 'Notificações'],
];

/** O guia de cadastro não está no menu: ele é parte de Aplicações. */
const menuOf = (hash: string) => (hash === '#/start' ? '#/apps' : hash);

const rootOf = (hash: string) => '#/' + (hash.replace(/^#\/?/, '').split('/')[0] || '');

function recent() {
  try {
    const list = JSON.parse(localStorage.getItem(RECENT) || '[]');
    return Array.isArray(list) ? list : [];
  } catch {
    return [];
  }
}

/** Marca a tela atual na barra e guarda os últimos lugares visitados (só o endereço da tela). */
function markPlace(place: string) {
  const hash = menuOf(place);
  const bar = document.querySelector('.tabbar');
  if (!bar) return;
  const inBar = tabs().some(t => t[0] === hash);
  bar.querySelectorAll('a').forEach(a => {
    a.classList.toggle('on', a.dataset.h === hash);
    if (a.dataset.h === hash) a.setAttribute('aria-current', 'page');
    else a.removeAttribute('aria-current');
  });
  bar.querySelector('button')!.classList.toggle('on', !inBar);
  if (inBar) return;
  try {
    localStorage.setItem(RECENT, JSON.stringify([hash, ...recent().filter(x => x !== hash)].slice(0, 5)));
  } catch {
    /* navegação privada: fica sem os recentes */
  }
}

/** sections: função que devolve [[nome da seção, [itens do menu]]]; screens: todas as telas. As duas já com o que a pessoa pode ver */
function tabBar(sections, screens) {
  // data-l reserva a largura do nome em negrito: o item ativo não empurra os vizinhos
  const label = (name: string) => h('span', { class: 'lb', 'data-l': name }, name);
  return h(
    'nav',
    { class: 'tabbar', 'aria-label': 'Atalhos' },
    tabs().map(([href, name]) => h('a', { href, 'data-h': href }, icon(href), label(name))),
    h('button', { type: 'button', 'aria-haspopup': 'dialog', onclick: () => openMenu(sections(), screens()) }, icon('more'), label('Menu')),
  );
}

function openMenu(sections, screens) {
  const here = menuOf(rootOf(location.hash)),
    has = n => n[3].some(t => t[0] === here);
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
        class: has(n) ? 'on' : '',
        'aria-current': has(n) ? 'page' : null,
        onclick: pick,
      },
      tile(n[0]),
      h('span', {}, h('b', {}, n[1]), h('small', {}, n[2])),
    );
  const groups = sections.map(([name, items], i) => {
    const open = items.some(has),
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
    return box;
  });
  const last = recent()
    .filter(x => x !== here)
    .map(x => screens.find(n => n[0] === x))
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
        last.map(n => h('a', { href: n[0], onclick: pick }, tile(n[0]), n[1])),
      ),
    );
  // a busca é a mesma do computador; ela ocupa o lugar do menu e fecha com o mesmo "voltar"
  const search = () => {
    remove();
    EXTRA.search({ inHistory: true });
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
      h('button', { type: 'button', class: 'mm-s', onclick: search }, icon('search'), 'Buscar no painel inteiro'),
      recents,
      groups,
      h(
        'footer',
        {},
        h('div', {}, h('b', {}, S.user!.username), h('small', {}, S.user!.client || ROLE[S.user!.role] || S.user!.role)),
        h(
          'button',
          {
            type: 'button',
            class: 'btn',
            onclick: () => {
              addEventListener('popstate', () => setTimeout(explain), { once: true }); // depois que o menu fechar
              leave();
            },
          },
          'Como funciona esta tela',
        ),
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

export { menuOf, markPlace, tabBar };
