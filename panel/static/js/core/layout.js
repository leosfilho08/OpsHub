/* Estrutura da página: marca, menu lateral, barra inferior do celular e folha de opções. */
import { api } from './api.js';
import { h } from './dom.js';
import { icon } from './icons.js';
import { adoptPrefs } from './prefs.js';
import { logout } from './session.js';
import { S, can, isClient } from './state.js';
import { badge } from './ui.js';

const NAV = [
  ['#/', 'Visão geral', '◧'],
  ['#/inbox', 'Notificações', '🔔'],
  ['#/diagram', 'Diagrama', ''],
  ['#/apps', 'Aplicações', '▣'],
  ['#/docker', 'Containers', '▦'],
  ['#/databases', 'Bancos de dados', '▤'],
  ['#/backups', 'Backups', '⛁'],
  ['#/groups', 'Variáveis comuns', '⚿'],
  ['#/servers', 'Servidores', '▥'],
  ['#/monitoring', 'Monitoramento', '◎'],
  ['#/checks', 'Verificações', '✓'],
  ['#/security', 'Segurança', '◈'],
  ['#/vaults', 'Cofres de segredos', '⚿', 'admin'],
  ['#/github', 'GitHub e GitLab', '⌥'],
  ['#/ansible', 'Ansible', '⚒'],
  ['#/infra', 'Infraestrutura', '⛭', 'dev'],
  ['#/clients', 'Clientes', '☷', 'dev'],
  ['#/migration', 'Migração AWS', '☁', 'admin'],
  ['#/catalog', 'Catálogo', '❖', 'admin'],
  ['#/devsecops', 'DevSecOps', '⛨', 'admin'],
  ['#/access', 'Acesso e login', '⚷', 'admin'],
  ['#/doctor', 'Diagnóstico', '✚', 'dev'],
  ['#/audit', 'Auditoria', '☰', 'admin'],
  ['#/users', 'Usuários', '☺', 'admin'],
  ['#/settings', 'Configurações', '⚙'],
];

// O que aparece para quem é de um cliente
const A11Y = '#/settings/acessibilidade';
const CLIENT_NAV = ['#/', '#/inbox', '#/apps', '#/settings'];

const navItems = () => NAV.filter(n => (isClient() ? CLIENT_NAV.includes(n[0]) : !n[3] || can(n[3])));

const PRIMARY = ['#/', '#/apps', '#/docker', '#/inbox'];

// Menu em grupos recolhíveis (o estado de cada grupo fica salvo neste navegador)
const NAV_GROUPS = [
  ['Operação', ['#/', '#/inbox', '#/apps', '#/docker', '#/databases', '#/backups', '#/catalog']],
  ['Infraestrutura', ['#/servers', '#/diagram', '#/infra', '#/groups', '#/ansible', '#/migration']],
  ['Qualidade e segurança', ['#/monitoring', '#/checks', '#/security', '#/vaults', '#/devsecops']],
  ['Integrações', ['#/github', '#/clients']],
  ['Administração', ['#/audit', '#/users', '#/access', '#/settings']],
];

const groupOfNav = href => (NAV_GROUPS.find(g => g[1].includes(href)) || ['Outros'])[0];

const navOpen = () => {
  try {
    return JSON.parse(localStorage.getItem('tb_nav') || '{}');
  } catch {
    return {};
  }
};

const navSave = o => {
  try {
    localStorage.setItem('tb_nav', JSON.stringify(o));
  } catch {
    /* ignore */
  }
};

const initials = n =>
  (n || '?')
    .split(/[\s._-]+/)
    .filter(Boolean)
    .slice(0, 2)
    .map(x => x[0])
    .join('')
    .toUpperCase() || '?';

function groupedNav(items, onPick) {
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
      h('i', { class: 'chev' }),
    );
    box.append(
      btn,
      h(
        'div',
        { class: 'ng-b' },
        list.map(n =>
          h(
            'a',
            { href: n[0], 'data-h': n[0], 'data-t': n[1].toLowerCase(), class: PRIMARY.includes(n[0]) ? '' : 'hide-m', onclick: onPick },
            h('span', {}, icon(n[0])),
            n[1],
          ),
        ),
      ),
    );
    return box;
  });
}

function openMore() {
  const close = () => {
    scrim.remove();
    sheet.remove();
  };
  const here = '#/' + (location.hash.replace(/^#\/?/, '').split('/')[0] || '');
  const items = navItems();
  const scrim = h('div', { class: 'scrim', onclick: close });
  const sections = [...NAV_GROUPS.map(g => g[0]), 'Outros'].map(name => {
    const l = items.filter(n => groupOfNav(n[0]) === name);
    return l.length
      ? [
          h('div', { class: 'sh-t' }, name),
          h(
            'div',
            { class: 'tiles' },
            l.map(n =>
              h('a', { class: 'tile' + (n[0] === here ? ' on' : ''), href: n[0], onclick: close }, h('span', {}, icon(n[0])), n[1]),
            ),
          ),
        ]
      : null;
  });
  const sheet = h(
    'div',
    { class: 'sheet', role: 'dialog', 'aria-label': 'Menu' },
    h('div', { class: 'grab' }),
    sections,
    h(
      'div',
      { class: 'foot' },
      h('div', {}, h('b', {}, S.user.username), ' ', badge(S.user.role, S.user.role)),
      h('a', { class: 'btn sm right', href: A11Y, onclick: close }, 'Acessibilidade'),
      h(
        'button',
        {
          class: 'btn sm',
          onclick: () => {
            close();
            logout();
          },
        },
        'Sair',
      ),
    ),
  );
  document.body.append(scrim, sheet);
}

function shell() {
  adoptPrefs();
  const app = document.getElementById('app');
  app.replaceChildren();
  const items = navItems();
  const q = h('input', {
    class: 'nav-q',
    type: 'search',
    placeholder: 'Buscar no menu  ( / )',
    'aria-label': 'Buscar no menu',
    autocomplete: 'off',
  });
  const nav = h(
    'nav',
    { class: 'nav', id: 'nav' },
    groupedNav(items),
    h('button', { class: 'nav-more', onclick: openMore, 'aria-label': 'Mais opções' }, h('span', {}, icon('more')), 'Mais'),
    h('div', { class: 'nav-none', style: 'display:none' }, 'Nada encontrado'),
  );
  q.oninput = () => {
    const t = q.value.trim().toLowerCase();
    let any = false;
    nav.querySelectorAll('.ng').forEach(g => {
      let n = 0;
      g.querySelectorAll('a').forEach(a => {
        const ok = !t || a.dataset.t.includes(t);
        a.style.display = ok ? '' : 'none';
        if (ok) n++;
      });
      g.style.display = n ? '' : 'none';
      if (t && n) g.classList.add('open');
      any = any || !!n;
    });
    nav.querySelector('.nav-none').style.display = any ? 'none' : '';
  };
  q.onkeydown = e => {
    if (e.key === 'Enter') {
      const a = [...nav.querySelectorAll('.ng a')].find(x => x.style.display !== 'none');
      if (a) {
        location.hash = a.getAttribute('href');
        q.value = '';
        q.oninput();
        q.blur();
      }
    }
    if (e.key === 'Escape') {
      q.value = '';
      q.oninput();
      q.blur();
    }
  };
  document.addEventListener('keydown', e => {
    if (e.key === '/' && !/INPUT|TEXTAREA|SELECT/.test(document.activeElement.tagName) && !e.ctrlKey && !e.metaKey) {
      e.preventDefault();
      q.focus();
    }
  });
  app.append(
    h(
      'div',
      { class: 'shell' },
      h(
        'aside',
        { class: 'side' },
        brandEl(),
        h('div', { class: 'nav-s' }, q),
        nav,
        h('div', { class: 'sp' }),
        h(
          'div',
          { class: 'who' },
          h('span', { class: 'av' }, initials(S.user.username)),
          h('div', { class: 'wm' }, h('b', {}, S.user.username), badge(S.user.role, S.user.client || S.user.role)),
          h('a', { href: A11Y, class: 'out', title: 'Acessibilidade: texto, contraste, mouse e dicas' }, icon('a11y')),
          h(
            'a',
            {
              href: '#',
              class: 'out',
              title: 'Sair',
              onclick: e => {
                e.preventDefault();
                logout();
              },
            },
            'Sair',
          ),
        ),
      ),
      h('main', { class: 'main', id: 'main' }),
    ),
  );
}

S.brand = {
  name: 'OpsHub',
  tagline: '',
  logo: '',
  logo_url: '/img/opshub-96.png',
  hero_url: '/img/opshub-320.png',
  logo_mode: 'mark',
  color: '#2563EB',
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
        width: hero ? 112 : 30,
        height: hero ? 112 : 30,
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

export { CLIENT_NAV, PRIMARY, brandEl, loadBrand, shell };
