/* Ansible gráfico: configuração, servidores, segredos, execução e versões. */
import { api } from '../core/api.js';
import { h } from '../core/dom.js';
import { EXTRA } from '../core/state.js';
import { head, tabsNav } from '../core/ui.js';
import { AS, TABS, dirty } from './ansible/common.js';
import { tabConfig } from './ansible/config.js';
import { pageFiles } from './ansible/files.js';
import { tabServidores } from './ansible/hosts.js';
import { tabExecutar } from './ansible/run.js';
import { tabRepositorios } from './ansible/repos.js';
import { tabSegredos } from './ansible/secrets.js';
import { tabResumo } from './ansible/summary.js';
import { tabModelos } from './ansible/tasks.js';
import { tabVersoes } from './ansible/versions.js';

EXTRA.views.ansible = async parts => {
  const want = parts && parts[1] && TABS.some(t => t[0] === parts[1]) ? parts[1] : AS.tab;
  AS.tab = want;
  if (want === 'repositorios' && parts[2]) return pageFiles(parts[2], decodeURIComponent(parts[3] || ''));
  const cfg = await api('GET', '/api/ansible/config');
  const body = await {
    resumo: () => tabResumo(cfg),
    config: () => tabConfig(cfg),
    servidores: () => tabServidores(cfg),
    segredos: () => tabSegredos(cfg),
    modelos: () => tabModelos(cfg),
    repositorios: () => tabRepositorios(),
    executar: () => tabExecutar(cfg),
    versoes: () => tabVersoes(cfg),
  }[want]();
  return {
    node: h(
      'div',
      { 'data-free': true },
      head('Ansible', 'Configure os servidores por formulários e rode playbooks, do OpsHub ou seus, com um clique ou num horário'),
      tabsNav(
        'Ansible',
        TABS.map(([k, name]) => ['#/ansible/' + k, name, k === 'config' && dirty() ? 'não salvo' : null]),
        '#/ansible/' + want,
      ),
      body.node,
    ),
    poll: body.poll,
    every: body.every,
  };
};
