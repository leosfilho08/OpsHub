/* Estado da sessão no navegador, perfis de acesso e pontos de extensão (EXTRA) que cada tela registra. */
import type { Role, User } from './types';

interface Session {
  token: string | null;
  web: boolean;
  csrf: string;
  user: User | null;
  settings: Record<string, any>;
  timer: any;
  seq: number;
  [more: string]: any;
}

const S: Session = { token: null, web: false, csrf: '', user: null, settings: {}, timer: null, seq: 0 };

const ROLE = { viewer: 1, dev: 2, admin: 3 };

const can = (r: Role): boolean => !!S.user && ROLE[S.user.role] >= ROLE[r];

// Pessoa de uma organização: só vê as próprias aplicações (a regra que vale é a do servidor; aqui só some o que ela não pode usar)
const isClient = () => !!(S.user && S.user.client);
const staff = (r: Role) => can(r) && !isClient();
// Responsável por uma organização que ainda pode cadastrar aplicações
const orgCanCreate = () => !!(S.user && S.user.org && S.user.org.can_create);
const isManager = () => !!(S.user && S.user.org && S.user.org.manager);

// ganchos preenchidos por app2.js (telas novas: infraestrutura, clientes, diagrama, previews, cron, IA...)
const EXTRA: Record<string, any> = {
  netCheck: () => null,
  views: {},
  ready: [], // funções chamadas quando a pessoa entra no painel
  handlers: {},
  tabs: () => [],
  pipelineExtras: () => null,
  starters: () => null,
  aiCard: () => null,
  arrived: () => {}, // a tela foi montada (views/intro.ts)
  search: () => {}, // abre a busca rápida (views/search.js)
};

export { EXTRA, S, can, isClient, isManager, orgCanCreate, staff };
