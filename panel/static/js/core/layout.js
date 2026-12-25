/* Estrutura da página: marca, menu lateral, barra inferior do celular e folha de opções. */
import { api } from './api.js';
import { h } from './dom.js';
import { icon } from './icons.js';
import { tabBar } from './mobile-menu.js';
import { adoptPrefs } from './prefs.js';
import { logout } from './session.js';
import { EXTRA, S, can, isClient } from './state.js';
import { ROLE } from './format.js';
import { themeSeg } from './theme.js';
import { divider, item } from './ui.js';

// [endereço, nome, para que serve, quem vê]. A explicação aparece na dica e também é encontrada pela busca rápida
const NAV = [
  ['#/', 'Visão geral', 'Como estão as aplicações e o que precisa de você'],
  ['#/inbox', 'Notificações', 'Avisos de publicações, falhas, alertas e backups'],
  ['#/apps', 'Aplicações', 'Publicar e acompanhar cada site, API ou serviço'],
  ['#/pipeline', 'Pipeline padrão', 'As etapas e regras que as aplicações seguem ao publicar'],
  ['#/databases', 'Bancos de dados', 'Criar bancos e ligar às aplicações'],
  ['#/backups', 'Backups', 'Cópias de segurança e restauração'],
  ['#/catalog', 'Catálogo', 'Instalar programas prontos, como WordPress e Jellyfin', 'admin'],
  ['#/groups', 'Variáveis comuns', 'Configurações usadas por várias aplicações'],
  ['#/github', 'GitHub e GitLab', 'Conectar os repositórios de código'],
  ['#/monitoring', 'Monitoramento', 'Processador, memória, alertas e gráficos'],
  ['#/checks', 'Verificações automáticas', 'Problemas que o painel encontrou sozinho'],
  ['#/diagram', 'Diagrama', 'Desenho de como tudo se liga'],
  ['#/security', 'Situação da segurança', 'O que está protegido e o que falta'],
  ['#/devsecops', 'Regras de segurança', 'DevSecOps: o que é verificado e o que impede uma publicação', 'admin'],
  ['#/vaults', 'Cofres de segredos', 'Senhas e chaves guardadas em um cofre', 'admin'],
  ['#/servers', 'Servidores', 'Máquinas que rodam as aplicações'],
  ['#/docker', 'Containers', 'Tudo o que o Docker está rodando nesta máquina'],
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

const navItems = () => NAV.filter(n => (isClient() ? CLIENT_NAV.includes(n[0]) : !n[3] || can(n[3])));

// Menu em grupos recolhíveis (o estado de cada grupo fica salvo neste navegador)
const NAV_GROUPS = [
  ['Início', ['#/', '#/inbox']],
  ['Projetos', ['#/apps', '#/pipeline', '#/databases', '#/backups', '#/catalog', '#/groups', '#/github']],
  ['Acompanhamento', ['#/monitoring', '#/checks', '#/diagram']],
  ['Segurança', ['#/security', '#/devsecops', '#/vaults']],
  ['Infraestrutura', ['#/servers', '#/docker', '#/network', '#/storage', '#/infra', '#/ansible', '#/migration']],
  ['Administração', ['#/org', '#/clients', '#/users', '#/access', '#/audit', '#/doctor', '#/settings']],
];

const groupOfNav = href => (NAV_GROUPS.find(g => g[1].includes(href)) || ['Outros'])[0];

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
    return JSON.parse(localStorage.getItem('tb_nav') || '{}');
  } catch {
    return {};
  }
};

const navSave = o => write('tb_nav', JSON.stringify(o));

const initials = n =>
  (n || '?')
    .split(/[\s._-]+/)
    .filter(Boolean)
    .slice(0, 2)
    .map(x => x[0])
    .join('')
    .toUpperCase() || '?';

function groupedNav(items) {
  const open = navOpen(),
    here = '#/' + (location.hash.replace(/^#\/?/, '').split('/')[0] || '');
  const names = [...NAV_GROUPS.map(g => g[0]), 'Outros'];
  return names.map(name => {
    const list = items
      .filter(n => groupOfNav(n[0]) === name)
      .sort((x, y) => {
        const g = NAV_GROUPS.find(q => q[0] === name);
        return g ? g[1].indexOf(x[0]) - g[1].indexOf(y[0]) : 0;
      });
    if (!list.length) return null;
    const isOpen = open[name] !== false || list.some(n => n[0] === here);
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
    box.append(
      btn,
      h(
        'div',
        { class: 'ng-b' },
        list.map(n =>
          h(
            'a',
            {
              href: n[0],
              'data-h': n[0],
              'data-tip': n[2],
            },
            icon(n[0]),
            h('span', { class: 'lb' }, n[1]),
          ),
        ),
      ),
    );
    return box;
  });
}

/** As seções com os itens que a pessoa pode ver, na ordem do menu */
const menuSections = () => {
  const items = navItems();
  return NAV_GROUPS.map(([name, hrefs]) => [name, hrefs.map(x => items.find(n => n[0] === x)).filter(Boolean)]).filter(g => g[1].length);
};

function shell() {
  adoptPrefs();
  const app = document.getElementById('app');
  app.replaceChildren();
  const items = navItems();
  const nav = h('nav', { class: 'nav', id: 'nav' }, groupedNav(items));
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
    nav
      .querySelectorAll('.ng a')
      .forEach(a => a.setAttribute('title', on ? `${a.querySelector('.lb').textContent}: ${a.dataset.tip}` : a.dataset.tip));
  };
  box.append(
    h(
      'aside',
      { class: 'side' },
      h('div', { class: 'side-top' }, brandEl(), toggle),
      h(
        'button',
        {
          type: 'button',
          class: 'nav-q',
          'aria-haspopup': 'dialog',
          'aria-keyshortcuts': 'Control+K Meta+K',
          onclick: () => EXTRA.search(),
        },
        icon('search'),
        h('span', { class: 'lb' }, 'Buscar'),
        h('kbd', { 'aria-hidden': 'true' }, SEARCH_KEY),
      ),
      nav,
      userMenu(),
    ),
    h('main', { class: 'main', id: 'main' }),
    tabBar(menuSections),
  );
  paintRail();
  app.append(box);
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

// Conta, acessibilidade, tema e saída num lugar só
const userMenu = () =>
  h(
    'details',
    { class: 'menu user' },
    h(
      'summary',
      { 'aria-label': 'Sua conta: ' + S.user.username },
      h('span', { class: 'av', 'aria-hidden': 'true' }, initials(S.user.username)),
      h('span', { class: 'wm' }, h('b', {}, S.user.username), h('span', {}, S.user.client || ROLE[S.user.role] || S.user.role)),
      icon('updown'),
    ),
    h(
      'div',
      { class: 'menu-list', onclick: e => e.target.closest('.btn') && (e.currentTarget.parentElement.open = false) },
      item('user', 'Minha conta', null, { href: '#/settings/conta' }),
      item('a11y', 'Acessibilidade', null, { href: A11Y }),
      divider(),
      h('div', { class: 'mt' }, 'Tema'),
      themeSeg(),
      divider(),
      item('logout', 'Sair', () => logout()),
    ),
  );

S.brand = {
  name: 'OpsHub',
  tagline: '',
  logo: '',
  logo_url: '/img/opshub-96.png',
  hero_url: '/img/opshub-320.png',
  logo_mode: 'mark',
  color: '#3F6AE0',
  footer: '',
};

function brandEl(hero) {
  const b = S.brand,
    el = h('div', { class: 'brand' + (hero ? ' hero' : '') });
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
      h('span', { class: 'bn' }, b.name),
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

export { CLIENT_NAV, brandEl, loadBrand, menuSections, shell };
