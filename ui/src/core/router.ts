/* Roteador por hash e atualização automática das telas. */
import type { ApiError, Kid } from './types';
import { asError } from './errors';
import { h, isTyping } from './dom';
import { edges } from './edges';
import { sentence } from './format';
import { CLIENT_NAV, screenName, showGroup, siblings } from './layout';
import { markPlace, menuOf } from './mobile-menu';
import { EXTRA, S, isClient, orgCanCreate, staff } from './state';
import { alertBox, btn, decorateTables, empty, head, skeleton } from './ui';
import { mayLeave, unsaved } from './unsaved';
import { viewApp } from '../views/app/detail';
import { viewApps, viewNewApp } from '../views/apps';
import { viewAudit } from '../views/audit';
import { viewBackups } from '../views/backups';
import { viewDatabases } from '../views/databases';
import { viewDocker } from '../views/docker';
import { viewGroups } from '../views/env-groups';
import { viewMonitoring } from '../views/monitoring';
import { viewOverview } from '../views/overview';
import { viewChecks, viewSecurity } from '../views/security';
import { viewServers } from '../views/servers';
import { viewSettings } from '../views/settings';
import { viewUsers } from '../views/users';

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
function rememberPlace(root: HTMLElement) {
  const names = (sel: string) => [...root.querySelectorAll(sel)].map(x => x.textContent);
  const open = new Set(names('details[open]:not(.menu) > summary'));
  const active = (root.contains(document.activeElement) ? document.activeElement : null) as HTMLElement;
  const twins = (el: Element) => [...root.querySelectorAll(el.tagName)].filter(x => x.textContent === el.textContent);
  const index = active ? twins(active).indexOf(active) : -1;
  return () => {
    root.querySelectorAll('details:not(.menu) > summary').forEach(s => {
      if (open.has(s.textContent)) (s.parentElement as HTMLDetailsElement).open = true;
    });
    const again: any = index >= 0 && twins(active)[index];
    if (again && (again.tabIndex >= 0 || active.tabIndex < 0)) {
      if (active.tabIndex < 0) again.tabIndex = -1;
      again.focus({ preventScroll: true });
    }
  };
}

/** No celular as abas rolam para o lado: a atual precisa começar à vista. */
const showCurrentTab = (root: HTMLElement) => {
  root.querySelectorAll<HTMLElement>('.hub,.seg').forEach(edges);
  root.querySelectorAll<HTMLElement>('.hub .on,.tabs .on,.seg .on').forEach(t => {
    const bar = t.parentElement!;
    bar.scrollLeft = t.offsetLeft - bar.offsetLeft - (bar.clientWidth - t.offsetWidth) / 2;
  });
};

/** A tela com as abas do item do menu em cima. Página de um item só (com caminho de volta) dispensa as abas. */
const page = (hash: string, node: HTMLElement) =>
  [!node.querySelector('.crumbs') && siblings(hash), node].filter((x): x is HTMLElement => !!x);

// Telas que mudaram de lugar: links antigos e favoritos continuam funcionando
const MOVED: Record<string, string> = {
  '#/github': '#/integrations/codigo',
  '#/settings/plataforma': '#/integrations',
  '#/settings/ia': '#/integrations/ia',
  '#/settings/seguranca': '#/access/politica',
  '#/integrations/google': '#/access/google',
  '#/devsecops/registries': '#/integrations/registries',
};

// ── quando não há o que mostrar: cada motivo tem a sua explicação e um caminho para sair dali ──
const dead = (title: string, text: string, ...actions: Kid[]) => ({ node: h('div', {}, head(title), empty(text, null, ...actions)) });
const home = () => h('a', { class: 'btn', href: '#/' }, 'Ir para o início');

const notFound = () => dead('Página não encontrada', 'Este endereço não existe no painel. Confira se ele foi copiado inteiro.', home());

const noAccess = (why = 'O seu perfil não abre esta tela.') =>
  dead('Você não tem acesso', why + ' Se precisar dela, peça a um administrador.', home());

/** O item do endereço não existe: diz qual é e leva para a lista em que ele estaria. */
function missing(e: ApiError, hash: string, parts: string[]) {
  const app = hash === '#/apps' && parts.length === 2,
    title = app ? 'Aplicação não encontrada' : e.message === 'rota não encontrada' ? 'Página não encontrada' : sentence(e.message);
  const list = screenName(hash);
  return dead(
    title,
    'O que você procura pode ter sido removido, ou o endereço está incompleto.',
    list ? h('a', { class: 'btn', href: hash }, 'Ver ' + list) : home(),
  );
}

function failed(e: ApiError, hash: string, parts: string[]) {
  if (e.status === 403 && !e.data.must_2fa) return noAccess();
  if (e.status === 404) return missing(e, hash, parts);
  const text = 'Seus dados continuam no painel. Tente de novo em alguns segundos.';
  return {
    node: h('div', {}, head('Não foi possível carregar'), alertBox('bad', sentence(e.message), text, btn('Tentar de novo', render))),
  };
}

/** Faixa de "sem conexão" no alto da tela que ficou com os últimos dados. */
function offline(on: boolean) {
  const bar = document.getElementById('offline');
  if (on === !!bar) return;
  if (!on) return bar!.remove();
  document.body.append(
    h(
      'div',
      { id: 'offline', role: 'status' },
      h('span', { class: 'grow' }, 'Sem conexão com o painel. Estes são os últimos dados recebidos; tentando de novo.'),
      btn('Tentar agora', () => render(true), 'sm'),
    ),
  );
}
addEventListener('online', () => S.user && render(true));

/** auto: quem pediu foi a atualização automática, que não pode apagar o que a pessoa está preenchendo. */
async function render(auto?: boolean) {
  clearTimeout(S.timer);
  if (MOVED[location.hash]) return location.replace(MOVED[location.hash]);
  shown = location.hash;
  const my = ++S.seq;
  const moved = location.hash !== KEEP_HASH;
  if (moved) {
    KEEP.clear();
    KEEP_HASH = location.hash;
  }
  const parts = location.hash.replace(/^#\/?/, '').split('?')[0].split('/');
  const hash = '#/' + (parts[0] || '');
  document.querySelectorAll<HTMLElement>('.side [data-in]').forEach(a => {
    const on = a.dataset.in!.split(' ').includes(menuOf(hash));
    a.classList.toggle('on', on);
  });
  if (moved) showGroup(); // só ao trocar de tela: a atualização automática não reabre o grupo que a pessoa fechou
  document.querySelector('.side [data-in].on')?.scrollIntoView({ block: 'nearest' });
  markPlace(hash);
  const main = document.getElementById('main');
  if (!main) return;
  // tela nova que demora: mostra o esqueleto em vez de deixar a anterior parada
  const slow = setTimeout(
    () => my === S.seq && main.dataset.keep !== location.hash && main.replaceChildren(...page(hash, h('div', {}, skeleton(6)))),
    250,
  );
  let view,
    ok = false;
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
    const open = !isClient() || CLIENT_NAV.includes(hash);
    if (!Object.hasOwn(R, parts[0])) view = notFound();
    else if (!open) view = noAccess();
    else if (hash === '#/apps' && parts[1] === 'new' && !staff('dev')) {
      if (orgCanCreate()) return (clearTimeout(slow), location.replace('#/start')); // o Responsável cadastra pelo guia
      view = noAccess('Só quem pode criar aplicações abre este cadastro.');
    } else {
      view = await R[parts[0]](parts);
      ok = true;
    }
  } catch (e) {
    // caiu a conexão com a tela já montada: ela continua à vista, com o aviso, e o painel tenta de novo sozinho
    if (asError(e).offline && main.dataset.keep === location.hash) {
      clearTimeout(slow);
      if (my !== S.seq) return;
      offline(true);
      return armPoll(10000);
    }
    view = failed(asError(e), hash, parts);
  }
  clearTimeout(slow);
  if (my !== S.seq) return;
  offline(false);
  const focused = main.contains(document.activeElement) && isTyping(document.activeElement);
  const again: any = main.dataset.keep === location.hash;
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
  EXTRA.arrived(parts, view.node, ok);
  S.polling = !!view.poll;
  if (view.poll) armPoll(view.every || 3000);
}

// Atualização automática econômica: não consulta com a aba escondida nem com um modal aberto; ao voltar para a aba, atualiza na hora.
function armPoll(ms: number) {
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

const go = (hash: string) => {
  if (location.hash === hash) render();
  else location.hash = hash;
};

/** Troca o endereço da tela que já está à vista, sem montar de novo. */
const rename = (hash: string) => {
  shown = hash;
  window.history.replaceState(null, '', hash);
};

export { go, keep, rename, render };
