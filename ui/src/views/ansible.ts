/* Ansible gráfico: situação, execução, playbooks e configuração. */
import { api } from '../core/api';
import { h } from '../core/dom';
import { EXTRA } from '../core/state';
import { head, tabsNav } from '../core/ui';
import { AS, OLD_TABS, TABS, dirty } from './ansible/common';
import { tabConfig } from './ansible/config';
import { pageFiles } from './ansible/files';
import { tabExecutar } from './ansible/run';
import { tabRepositorios } from './ansible/repos';
import { tabResumo } from './ansible/summary';

EXTRA.views.ansible = async parts => {
  const [tab, block] = OLD_TABS[parts[1]] || [parts[1], parts[2]];
  const want = TABS.some(t => t[0] === tab) ? tab : AS.tab;
  AS.tab = want;
  if (want === 'repositorios' && parts[2]) return pageFiles(parts[2], decodeURIComponent(parts[3] || ''));
  const cfg = await api('GET', '/api/ansible/config');
  const body = await {
    resumo: () => tabResumo(cfg),
    config: () => tabConfig(cfg, block),
    repositorios: () => tabRepositorios(),
    executar: () => tabExecutar(cfg),
  }[want]();
  return {
    node: h(
      'div',
      { 'data-free': true },
      head('Ansible', 'Configure os servidores por formulários e rode playbooks, da Opsteira ou seus, com um clique ou num horário'),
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
