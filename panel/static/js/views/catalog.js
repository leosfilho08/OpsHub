/* Catálogo de aplicações e bancos, serviços instalados e fontes. */
import { h } from '../core/dom.js';
import { EXTRA } from '../core/state.js';
import { head, tabsNav } from '../core/ui.js';
import { tabCatalog } from './catalog/install.js';
import { tabInstalled } from './catalog/installed.js';
import { tabSources } from './catalog/sources.js';

EXTRA.views.catalog = async parts => {
  // o armazenamento ganhou tela própria; favoritos e avisos antigos continuam funcionando
  if (parts[1] === 'storage') {
    location.replace('#/storage');
    return { node: h('div') };
  }
  const tab = parts[1] || 'apps';
  const tabs = [
    ['apps', 'Catálogo'],
    ['installed', 'Instalados'],
    ['sources', 'Fontes'],
  ];
  const href = k => '#/catalog' + (k === 'apps' ? '' : '/' + k);
  const body = await ({ apps: tabCatalog, installed: tabInstalled, sources: tabSources }[tab] || tabCatalog)();
  return {
    poll: 'waiting' in body.dataset, // um serviço recém-ligado ainda não respondeu: a tela confere de novo sozinha
    node: h(
      'div',
      {},
      head('Catálogo', 'Aplicativos e bancos prontos, instalados no disco que você escolher'),
      tabsNav(
        'Seções do catálogo',
        tabs.map(([k, l]) => [href(k), l]),
        href(tab),
      ),
      body,
    ),
  };
};
