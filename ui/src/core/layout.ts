/* Estrutura da página: marca, menu lateral, barra inferior do celular e folha de opções. */
import type { Role } from './types';
import { api } from './api';
import { h } from './dom';
import { icon, tile } from './icons';
import { menuOf, tabBar } from './mobile-menu';
import { adoptPrefs } from './prefs';
import { logout } from './session';
import { EXTRA, S, can, isClient } from './state';
import { ROLE } from './format';
import { themeSeg } from './theme';
import { divider, item, toast } from './ui';

// [endereço, nome, para que serve, quem vê]. A explicação aparece na dica e também é encontrada pela busca rápida
const NAV = [
  ['#/', 'Visão geral', 'Como estão as aplicações e o que está pendente'],
  ['#/inbox', 'Notificações', 'Avisos de publicações, falhas, alertas e backups'],
  ['#/apps', 'Aplicações', 'Publicar e acompanhar cada site, API ou serviço'],
  ['#/pipeline', 'Pipeline padrão', 'As etapas e regras que as aplicações seguem ao publicar'],
  ['#/databases', 'Bancos de dados', 'Criar bancos e ligar às aplicações'],
  ['#/backups', 'Backups', 'Cópias de segurança e restauração'],
  ['#/catalog', 'Catálogo', 'Instalar programas prontos, como WordPress e Jellyfin', 'admin'],
  ['#/groups', 'Variáveis comuns', 'Configurações usadas por várias aplicações'],
  ['#/integrations', 'Integrações', 'GitHub, GitLab, Docker Hub, Slack, e-mail, Google e IA'],
  ['#/monitoring', 'Monitoramento', 'Processador, memória, alertas e gráficos'],
  ['#/checks', 'Verificações automáticas', 'Problemas que o painel encontrou sozinho'],
  ['#/diagram', 'Diagrama', 'Desenho de como tudo se liga'],
  ['#/security', 'Situação da segurança', 'O que está protegido e o que falta'],
  ['#/devsecops', 'Regras de segurança', 'DevSecOps: o que é verificado e o que impede uma publicação', 'admin'],
  ['#/vaults', 'Cofres de segredos', 'Senhas e chaves guardadas em um cofre', 'admin'],
  ['#/servers', 'Servidores', 'Máquinas que rodam as aplicações'],
  ['#/docker', 'Containers', 'Tudo o que o Docker mantém no ar nesta máquina'],
  ['#/storage', 'Armazenamento', 'Discos e pastas onde bancos e programas guardam os dados', 'admin'],
  ['#/network', 'Rede', 'Portas abertas, redes entre containers e domínios com HTTPS'],
  ['#/infra', 'Infraestrutura como código', 'Criar servidores e redes com OpenTofu ou Terraform', 'dev'],
  ['#/ansible', 'Ansible', 'Configurar os servidores de forma automática'],
  ['#/migration', 'Migração AWS', 'Simular a mudança para a nuvem da Amazon', 'admin'],
  ['#/clients', 'Organizações', 'Empresas com pessoas e aplicações separadas', 'dev'],
  ['#/org', 'Minha organização', 'Pessoas e limites da sua organização', 'client'],
  ['#/users', 'Usuários', 'Quem entra no painel e o que pode fazer', 'admin'],
  ['#/access', 'Acesso e login', 'Como as pessoas entram no painel', 'admin'],
  ['#/audit', 'Auditoria', 'Quem fez o quê, e quando', 'admin'],
  ['#/doctor', 'Diagnóstico', 'Conferir se o painel está completo e atualizar', 'dev'],
  ['#/settings', 'Configurações', 'Conta, avisos, marca e aparência'],
];

// O que aparece para quem é de uma organização; #/start é o cadastro guiado, aberto por botão
const A11Y = '#/settings/acessibilidade';
const CLIENT_NAV = ['#/', '#/inbox', '#/apps', '#/org', '#/start', '#/settings'];

const allowed = href => {
  const n = NAV.find(x => x[0] === href);
  return isClient() ? CLIENT_NAV.includes(href) : !n![3] || can(n![3] as Role);
};

// Telas parecidas dividem um item do menu e viram abas no alto da página. Cada uma mantém o próprio endereço
const hub = (name, tip, ...tabs) => ({ name, tip, tabs });

// Nome da aba quando o da tela repetiria o do menu
const HUB_NAME = { '#/security': 'Situação' };

// Menu em grupos recolhíveis (o estado de cada grupo fica salvo neste navegador). FOOT fica sempre à vista, embaixo
const FOOT = hub('Configurações', 'Conta, avisos, marca, aparência e atualização do painel', '#/settings', '#/doctor');
const MENU = [
  ['Início', ['#/', '#/inbox']],
  [
    'Projetos',
    [
      '#/apps',
      '#/databases',
      '#/catalog',
      '#/pipeline',
      hub('Variáveis e segredos', 'Configurações usadas por várias aplicações e senhas em cofre', '#/groups', '#/vaults'),
    ],
  ],
  ['Acompanhamento', ['#/monitoring', '#/backups', '#/diagram']],
  [
    'Segurança',
    [
      hub('Proteção', 'O que está protegido, o que o painel encontrou e as regras para publicar', '#/security', '#/checks', '#/devsecops'),
      '#/audit',
    ],
  ],
  [
    'Infraestrutura',
    [
      '#/servers',
      '#/docker',
      '#/network',
      '#/storage',
      hub('Automação', 'Ansible, criação de servidores por código e simulação da AWS', '#/ansible', '#/infra', '#/migration'),
    ],
  ],
  [
    'Administração',
    [
      '#/org',
      hub('Pessoas e acesso', 'Quem entra no painel, em qual organização e como faz login', '#/users', '#/clients', '#/access'),
      '#/integrations',
      FOOT,
    ],
  ],
];

/** Item do menu já com o que a pessoa pode ver: [endereço, nome, para que serve, telas]. Com uma tela só, ele leva o nome dela. */
function entry(x: any): any[] | null {
  const tabs = (x.tabs || [x]).filter(allowed).map(href => NAV.find(n => n[0] === href));
  if (!tabs.length) return null;
  return tabs.length > 1 ? [tabs[0][0], x.name, x.tip, tabs] : ([...tabs[0].slice(0, 3), tabs] as any[]);
}

/** As seções com os itens que a pessoa pode ver, na ordem do menu */
const menuSections = (): any[][] => MENU.map(([name, items]: any[]) => [name, items.map(entry).filter(Boolean)]).filter(g => g[1].length);

/** Todas as telas que a pessoa pode ver: [endereço, nome, para que serve, seção e item do menu em que ficam] */
const screens = () =>
  menuSections().flatMap(([group, items]) => items.flatMap(([, name, , tabs]) => tabs.map(t => [t[0], t[1], t[2], `${group} ${name}`])));

/** As abas do item do menu em que a tela está, ou nada quando ela é a única. */
function siblings(here) {
  const item = menuSections()
    .flatMap(g => g[1])
    .find(n => n[3].some(t => t[0] === here));
  if (!item || item[3].length < 2) return null;
  return h(
    'nav',
    { class: 'hub', 'aria-label': item[1] },
    item[3].map(([href, name, tip]) =>
      h('a', { href, title: tip, class: href === here ? 'on' : '', 'aria-current': href === here ? 'page' : null }, HUB_NAME[href] || name),
    ),
  );
}

const SEARCH_KEY = /Mac|iPhone|iPad/.test(navigator.platform) ? '⌘ K' : 'Ctrl K';

const railOn = () => {
  try {
    return localStorage.getItem('tb_rail') === '1';
  } catch {
    return false;
  }
};

const write = (key, value) => {
  try {
    localStorage.setItem(key, value);
  } catch {
    /* navegação privada: vale até fechar a aba */
  }
};

const navOpen = () => {
  try {
    return JSON.parse(localStorage.getItem('tb_menu') || '{}');
  } catch {
    return {};
  }
};

const navSave = o => write('tb_menu', JSON.stringify(o));

const initials = n =>
  (n || '?')
    .split(/[\s._-]+/)
    .filter(Boolean)
    .slice(0, 2)
    .map(x => x[0])
    .join('')
    .toUpperCase() || '?';

const navLink = ([href, name, tip, tabs]) =>
  h('a', { href, 'data-h': href, 'data-in': tabs.map(t => t[0]).join(' '), 'data-tip': tip }, tile(href), h('span', { class: 'lb' }, name));

// Onde o menu inteiro cabe, os grupos começam abertos; em tela baixa, só o da tela atual. O que a pessoa abre ou fecha fica lembrado
const ROOMY = matchMedia('(min-height: 940px)');
const startsOpen = (saved, name) => saved[name] ?? ROOMY.matches;

function groupedNav() {
  const open = navOpen(),
    here = menuOf('#/' + (location.hash.replace(/^#\/?/, '').split('/')[0] || ''));
  const sections = menuSections(),
    has = all => all.some(n => n[3].some(t => t[0] === here)),
    lost = !sections.some(s => has(s[1])); // tela fora do menu: fica aberto o primeiro grupo
  return sections.map(([name, all], i) => {
    const list = all.filter(n => n[1] !== FOOT.name);
    if (!list.length) return null;
    const isOpen = startsOpen(open, name) || has(list) || (lost && !i);
    const box = h('div', { class: 'ng' + (isOpen ? ' open' : ''), 'data-g': name });
    const btn = h(
      'button',
      {
        class: 'ng-h',
        'aria-expanded': String(isOpen),
        onclick: () => {
          const o = navOpen(),
            now = !box.classList.contains('open');
          box.classList.toggle('open', now);
          btn.setAttribute('aria-expanded', String(now));
          o[name] = now;
          navSave(o);
        },
      },
      h('span', {}, name),
      icon('down'),
    );
    box.append(btn, h('div', { class: 'ng-b' }, list.map(navLink)));
    return box;
  });
}

/** Ao trocar de tela: abre o grupo em que ela está, e os outros voltam a como a pessoa deixou. */
function showGroup() {
  const open = navOpen();
  const lost = !document.querySelector('.side a.on');
  document.querySelectorAll<HTMLElement>('#nav .ng').forEach((box, i) => {
    const on = startsOpen(open, box.dataset.g) || !!box.querySelector('a.on') || (lost && !i);
    box.classList.toggle('open', on);
    box.firstElementChild!.setAttribute('aria-expanded', String(on));
  });
}

function shell() {
  adoptPrefs();
  const app = document.getElementById('app');
  app!.replaceChildren();
  const nav = h('nav', { class: 'nav', id: 'nav' }, groupedNav());
  const foot = h('nav', { class: 'nav foot', 'aria-label': 'Menu, ' + FOOT.name }, navLink(entry(FOOT) as [any, any, any, any]));
  const box = h('div', { class: 'shell' + (railOn() ? ' rail' : '') });
  const setRail = on => {
    box.classList.toggle('rail', on);
    write('tb_rail', on ? '1' : '');
    paintRail();
  };
  const toggle = h(
    'button',
    { type: 'button', class: 'btn icon sm ghost', onclick: () => setRail(!box.classList.contains('rail')) },
    icon('panel'),
  );
  // a dica diz para que serve cada item; recolhido, o menu mostra só ícones, e o nome vai junto
  const paintRail = () => {
    const on = box.classList.contains('rail'),
      label = on ? 'Expandir o menu' : 'Recolher o menu';
    toggle.title = label;
    toggle.setAttribute('aria-label', label);
    toggle.setAttribute('aria-expanded', String(!on));
    [...nav.querySelectorAll<HTMLElement>('.ng a'), foot.firstChild as HTMLElement].forEach(a =>
      a.setAttribute('title', on ? `${a.querySelector('.lb')!.textContent}: ${a.dataset.tip}` : a.dataset.tip!),
    );
  };
  box.append(
    h(
      'aside',
      { class: 'side' },
      h('div', { class: 'side-top' }, brandEl(), versionEl(), toggle),
      h(
        'button',
        {
          type: 'button',
          class: 'nav-q',
          'aria-label': 'Buscar no painel',
          'aria-haspopup': 'dialog',
          'aria-keyshortcuts': 'Control+K Meta+K',
          onclick: () => EXTRA.search(),
        },
        icon('search'),
        h('span', { class: 'lb' }, 'Buscar'),
        h('kbd', { 'aria-hidden': 'true' }, SEARCH_KEY),
      ),
      nav,
      foot,
      userMenu(),
    ),
    h('div', { id: 'intro', 'aria-live': 'polite' }), // views/intro.ts
    h('main', { class: 'main', id: 'main' }),
    tabBar(menuSections, screens),
  );
  paintRail();
  app!.append(box);
  watchNav(nav);
}

// A barra do menu aparece enquanto ele rola, e as bordas mostram se há itens fora da vista
function watchNav(nav) {
  let timer;
  const edges = () => {
    nav.classList.toggle('more-up', nav.scrollTop > 1);
    nav.classList.toggle('more-down', nav.scrollTop + nav.clientHeight < nav.scrollHeight - 1);
  };
  nav.addEventListener(
    'scroll',
    () => {
      edges();
      nav.classList.add('moving');
      clearTimeout(timer);
      timer = setTimeout(() => nav.classList.remove('moving'), 900);
    },
    { passive: true },
  );
  const size = new ResizeObserver(edges);
  [nav, ...nav.querySelectorAll('.ng')].forEach(el => size.observe(el));
}

const explain = () => EXTRA.explain() || toast('Esta página não tem uma explicação própria. Abra uma tela do menu.');

// Conta, acessibilidade, tema e saída num lugar só
const userMenu = () =>
  h(
    'details',
    { class: 'menu user' },
    h(
      'summary',
      { 'aria-label': 'Sua conta: ' + S.user!.username },
      h('span', { class: 'av', 'aria-hidden': 'true' }, initials(S.user!.username)),
      h('span', { class: 'wm' }, h('b', {}, S.user!.username), h('span', {}, S.user!.client || ROLE[S.user!.role] || S.user!.role)),
      icon('updown'),
    ),
    h(
      'div',
      { class: 'menu-list', onclick: (e: any) => e.target.closest('.btn') && (e.currentTarget.parentElement.open = false) },
      item('user', 'Minha conta', null, { href: '#/settings/conta' }),
      item('a11y', 'Acessibilidade', null, { href: A11Y }),
      item('info', 'Como funciona esta tela', () => explain()),
      divider(),
      h('div', { class: 'mt' }, 'Tema'),
      themeSeg(),
      divider(),
      item('logout', 'Sair', () => logout()),
    ),
  );

S.brand = {
  name: 'Opsteira',
  tagline: '',
  logo: '',
  logo_url: '/img/opsteira.svg',
  hero_url: '/img/opsteira.svg',
  logo_mode: 'mark',
  color: '#3F6AE0',
  footer: '',
};

/** A versão ao lado do nome. O servidor só a informa ao administrador. */
const versionEl = () =>
  S.user!.version &&
  h(
    'a',
    {
      class: 'side-ver',
      href: '#/settings/sobre',
      title: 'Versão do painel: abrir Sobre',
      'aria-label': `Versão v${S.user!.version}: abrir Sobre`,
    },
    'v' + S.user!.version,
  );

/** Logo e nome. No menu, levam à Visão geral; no login (hero), são só a marca. */
function brandEl(hero?) {
  const b = S.brand,
    el = hero
      ? h('div', { class: 'brand hero' + (b.logo ? '' : ' neon') })
      : h('a', { class: 'brand', href: '#/', title: 'Ir para a Visão geral', 'aria-label': `${b.name}: ir para a Visão geral` });
  if (b.logo && b.logo_mode === 'wordmark') el.append(h('img', { class: 'logo', src: b.logo, alt: b.name }));
  else {
    el.append(
      h('img', {
        class: 'mark',
        src: hero ? b.hero_url || b.logo_url : b.logo_url,
        alt: '',
        width: hero ? 64 : 28,
        height: hero ? 64 : 28,
      }),
      // sem marca própria, o nome aparece com o desenho da logo; o texto continua lá para o leitor de tela
      h('span', { class: !b.logo && b.name === 'Opsteira' ? 'bn word' : 'bn' }, b.name),
    );
  }
  return el;
}

async function loadBrand() {
  try {
    S.brand = await api('GET', '/api/brand');
  } catch {
    /* usa o padrão */
  }
}

/** Nome da tela no menu, para os textos que levam até ela. */
const screenName = href => (NAV.find(n => n[0] === href) || [])[1];

export { CLIENT_NAV, brandEl, loadBrand, screenName, explain, screens, shell, showGroup, siblings };
