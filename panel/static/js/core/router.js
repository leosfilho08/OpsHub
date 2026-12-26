/* Roteador por hash e atualização automática das telas. */
import { h, isTyping } from './dom.js';
import { CLIENT_NAV, siblings } from './layout.js';
import { markPlace } from './mobile-menu.js';
import { EXTRA, S, isClient } from './state.js';
import { alertBox, btn, decorateTables, head, skeleton } from './ui.js';
import { mayLeave, unsaved } from './unsaved.js';
import { viewApp } from '../views/app/detail.js';
import { viewApps, viewNewApp } from '../views/apps.js';
import { viewAudit } from '../views/audit.js';
import { viewBackups } from '../views/backups.js';
import { viewDatabases } from '../views/databases.js';
import { viewDocker } from '../views/docker.js';
import { viewGroups } from '../views/env-groups.js';
import { viewMonitoring } from '../views/monitoring.js';
import { viewOverview } from '../views/overview.js';
import { viewChecks, viewSecurity } from '../views/security.js';
import { viewServers } from '../views/servers.js';
import { viewSettings } from '../views/settings.js';
import { viewUsers } from '../views/users.js';

let shown = location.hash; // endereço da tela que está à vista
window.addEventListener('hashchange', async () => {
  if (!S.user) return;
  if (!(await mayLeave())) return window.history.pushState(null, '', shown || '#/');
  render();
});

// Cartões que se atualizam sozinhos (CI, lado a lado, commits) sobrevivem às atualizações automáticas da mesma tela:
// recriá-los a cada 3 s fazia a tela piscar ("Carregando…" → conteúdo) e refazia as mesmas consultas.
const KEEP = new Map();
let KEEP_HASH = '';
let LAST_HTML = '';

const keep = (key, make) => {
  if (!KEEP.has(key)) {
    const n = make();
    if (!n) return n;
    KEEP.set(key, n);
  }
  return KEEP.get(key);
};

// Guarda onde a pessoa estava (seções abertas e botão com foco) para devolver depois de uma atualização automática.
function rememberPlace(root) {
  const names = sel => [...root.querySelectorAll(sel)].map(x => x.textContent);
  const open = new Set(names('details[open]:not(.menu) > summary'));
  const active = root.contains(document.activeElement) ? document.activeElement : null;
  const twins = el => [...root.querySelectorAll(el.tagName)].filter(x => x.textContent === el.textContent);
  const index = active ? twins(active).indexOf(active) : -1;
  return () => {
    root.querySelectorAll('details:not(.menu) > summary').forEach(s => {
      if (open.has(s.textContent)) s.parentElement.open = true;
    });
    const again = index >= 0 && twins(active)[index];
    if (again && (again.tabIndex >= 0 || active.tabIndex < 0)) {
      if (active.tabIndex < 0) again.tabIndex = -1;
      again.focus({ preventScroll: true });
    }
  };
}

/** No celular as abas rolam para o lado: a atual precisa começar à vista. */
const showCurrentTab = root =>
  root.querySelectorAll('.hub .on,.tabs .on,.seg .on').forEach(t => {
    const bar = t.parentElement;
    bar.scrollLeft = t.offsetLeft - bar.offsetLeft - (bar.clientWidth - t.offsetWidth) / 2;
  });

/** A tela com as abas do item do menu em cima. Página de um item só (com caminho de volta) dispensa as abas. */
const page = (hash, node) => [!node.querySelector('.crumbs') && siblings(hash), node].filter(Boolean);

// Telas que mudaram de lugar: links antigos e favoritos continuam funcionando
const MOVED = {
  '#/github': '#/integrations/codigo',
  '#/settings/plataforma': '#/integrations',
  '#/settings/ia': '#/integrations/ia',
  '#/devsecops/registries': '#/integrations/registries',
};

/** auto: quem pediu foi a atualização automática, que não pode apagar o que a pessoa está preenchendo. */
async function render(auto) {
  clearTimeout(S.timer);
  if (MOVED[location.hash]) return location.replace(MOVED[location.hash]);
  shown = location.hash;
  const my = ++S.seq;
  if (location.hash !== KEEP_HASH) {
    KEEP.clear();
    KEEP_HASH = location.hash;
  }
  const parts = (location.hash.replace(/^#\/?/, '') || '').split('/');
  const hash = '#/' + (parts[0] || '');
  document.querySelectorAll('.side [data-in]').forEach(a => {
    const on = a.dataset.in.split(' ').includes(hash);
    a.classList.toggle('on', on);
    if (on) a.scrollIntoView({ block: 'nearest' });
  });
  markPlace(hash);
  const main = document.getElementById('main');
  if (!main) return;
  // tela nova que demora: mostra o esqueleto em vez de deixar a anterior parada
  const slow = setTimeout(
    () => my === S.seq && main.dataset.keep !== location.hash && main.replaceChildren(...page(hash, h('div', {}, skeleton(6)))),
    250,
  );
  let view;
  try {
    const R = {
      '': viewOverview,
      apps: parts[1] === 'new' ? viewNewApp : parts[1] ? viewApp : viewApps,
      databases: viewDatabases,
      docker: viewDocker,
      backups: viewBackups,
      groups: viewGroups,
      servers: viewServers,
      monitoring: viewMonitoring,
      security: viewSecurity,
      checks: viewChecks,
      audit: viewAudit,
      users: viewUsers,
      settings: viewSettings,
      ...EXTRA.views,
    };
    const open = !isClient() || (CLIENT_NAV.includes(hash) && parts[1] !== 'new');
    view = await ((open && R[parts[0]]) || viewOverview)(parts);
  } catch (e) {
    view = {
      node: h(
        'div',
        {},
        head('Não foi possível carregar'),
        alertBox('bad', e.message, 'Seus dados continuam no painel. Tente de novo em alguns segundos.', btn('Tentar de novo', render)),
      ),
    };
  }
  clearTimeout(slow);
  if (my !== S.seq) return;
  const focused = main.contains(document.activeElement) && isTyping(document.activeElement);
  const again = main.dataset.keep === location.hash;
  decorateTables(view.node);
  // Atualização automática que não mudou nada: mantém a tela como está (trocar por uma cópia idêntica fazia a página piscar e perder a rolagem).
  // Compara com o HTML de quando a tela foi montada, porque core/a11y.js acrescenta atributos depois e a tela "viva" nunca seria igual.
  const html = view.node.outerHTML;
  const same = again && html === LAST_HTML && ![...KEEP.values()].some(n => view.node.contains(n));
  const writing = again && ((view.poll && focused) || (auto === true && unsaved()));
  if (!same && !writing) {
    const restore = again ? rememberPlace(main) : null;
    main.replaceChildren(...page(hash, view.node));
    showCurrentTab(main);
    LAST_HTML = html;
    if (restore) restore();
  }
  main.dataset.keep = location.hash;
  decorateTables(main);
  S.polling = !!view.poll;
  if (view.poll) armPoll(view.every || 3000);
}

// Atualização automática econômica: não consulta com a aba escondida nem com um modal aberto; ao voltar para a aba, atualiza na hora.
function armPoll(ms) {
  S.timer = setTimeout(function tick() {
    if (document.hidden || document.querySelector('.modal, #main details.menu[open]')) {
      S.timer = setTimeout(tick, 5000);
      return;
    }
    render(true);
  }, ms);
}

document.addEventListener('visibilitychange', () => {
  if (!document.hidden && S.user && S.polling) {
    clearTimeout(S.timer);
    render(true);
  }
});

const go = hash => {
  if (location.hash === hash) render();
  else location.hash = hash;
};

/** Troca o endereço da tela que já está à vista, sem montar de novo. */
const rename = hash => {
  shown = hash;
  window.history.replaceState(null, '', hash);
};

export { go, keep, rename, render };
