/* Estado da sessão no navegador, perfis de acesso e pontos de extensão (EXTRA) que cada tela registra. */

const S = { token: null, web: false, csrf: '', user: null, settings: {}, timer: null, seq: 0 };

const ROLE = { viewer: 1, dev: 2, admin: 3 };

const can = r => S.user && ROLE[S.user.role] >= ROLE[r];

// ganchos preenchidos por app2.js (telas novas: infraestrutura, clientes, diagrama, previews, cron, IA...)
const EXTRA = {
  logTools: () => null,
  netCheck: () => null,
  views: {},
  handlers: {},
  tabs: () => [],
  pipelineExtras: () => null,
  starters: () => null,
  notifyCard: () => null,
  aiCard: () => null,
};

export { EXTRA, S, can };
