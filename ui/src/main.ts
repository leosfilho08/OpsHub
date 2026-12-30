/* Ponto de entrada do painel. Módulos ES nativos: sem build e sem dependências.
   core/  = infraestrutura da interface (API, componentes, roteador, sessão);
   views/ = uma tela (ou aba, ou cartão) por arquivo. As telas importam core/, nunca o contrário, exceto o roteador, que conhece as rotas.
   A ordem abaixo importa só para quem estende EXTRA.pipelineExtras (cada módulo embrulha o anterior). */
import './core/a11y';
import './core/tips';
import { boot } from './core/session';
import './core/router';

import './views/app/strategy';
import './views/app/environments';
import './views/app/compose';
import './views/app/history';
import './views/app/ci';
import './views/app/cards';
import './views/app/log-tools';
import './views/app/terminal';

import './views/settings/account';
import './views/settings/brand';
import './views/settings/readiness';

import './views/access';
import './views/action';
import './views/ansible';
import './views/catalog';
import './views/clients';
import './views/devsecops';
import './views/diagram';
import './views/doctor';
import './views/inbox';
import './views/infra';
import './views/integrations';
import './views/intro';
import './views/login';
import './views/migration';
import './views/network';
import './views/org';
import './views/pipeline';
import './views/search';
import './views/start';
import './views/starters';
import './views/storage';
import './views/vaults';

// o painel abriu depois de uma nova tentativa (boot.ts): o endereço volta ao normal
if (location.search.startsWith('?tentativa=')) history.replaceState(null, '', location.pathname + location.hash);

boot();
