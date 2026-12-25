/* Ponto de entrada do painel. Módulos ES nativos: sem build e sem dependências.
   core/  = infraestrutura da interface (API, componentes, roteador, sessão);
   views/ = uma tela (ou aba, ou cartão) por arquivo. As telas importam core/, nunca o contrário, exceto o roteador, que conhece as rotas.
   A ordem abaixo importa só para quem estende EXTRA.pipelineExtras (cada módulo embrulha o anterior). */
import './core/a11y.js';
import './core/tips.js';
import { boot } from './core/session.js';
import './core/router.js';

import './views/app/strategy.js';
import './views/app/compose.js';
import './views/app/history.js';
import './views/app/ci.js';
import './views/app/cards.js';
import './views/app/log-tools.js';
import './views/app/terminal.js';

import './views/settings/account.js';
import './views/settings/ai.js';
import './views/settings/brand.js';
import './views/settings/build-cache.js';
import './views/settings/dockerhub.js';
import './views/settings/readiness.js';

import './views/access.js';
import './views/action.js';
import './views/ansible.js';
import './views/catalog.js';
import './views/clients.js';
import './views/devsecops.js';
import './views/diagram.js';
import './views/doctor.js';
import './views/inbox.js';
import './views/infra.js';
import './views/login.js';
import './views/migration.js';
import './views/network.js';
import './views/org.js';
import './views/pipeline.js';
import './views/search.js';
import './views/start.js';
import './views/starters.js';
import './views/storage.js';
import './views/vaults.js';

boot();
