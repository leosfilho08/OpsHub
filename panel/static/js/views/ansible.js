/* Ansible gráfico: configuração, servidores, segredos, execução e versões. */
import { api } from '../core/api.js';
import { h } from '../core/dom.js';
import { EXTRA } from '../core/state.js';
import { head, tabsNav } from '../core/ui.js';
import { AS, TABS, dirty } from './ansible/common.js';
import { tabConfig } from './ansible/config.js';
import { tabServidores } from './ansible/hosts.js';
import { tabExecutar } from './ansible/run.js';
import { tabSegredos } from './ansible/secrets.js';
import { tabResumo } from './ansible/summary.js';
import { tabVersoes } from './ansible/versions.js';

EXTRA.views.ansible = async parts => {
  const want = parts && parts[1] && TABS.some(t => t[0] === parts[1]) ? parts[1] : AS.tab;
  AS.tab = want;
  const cfg = await api('GET', '/api/ansible/config');
  const body = await {
    resumo: () => tabResumo(cfg),
    config: () => tabConfig(cfg),
    servidores: () => tabServidores(cfg),
    segredos: () => tabSegredos(cfg),
    executar: () => tabExecutar(cfg),
    versoes: () => tabVersoes(cfg),
  }[want]();
  return {
    node: h(
      'div',
      {},
      head('Ansible', 'Configure servidores, segurança, Docker, backup e HTTPS por formulários, sem editar arquivos'),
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
