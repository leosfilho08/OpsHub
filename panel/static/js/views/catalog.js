/* Catálogo de aplicações e bancos, serviços instalados, fontes e armazenamento. */
import { h } from '../core/dom.js';
import { EXTRA } from '../core/state.js';
import { head, tabsNav } from '../core/ui.js';
import { tabCatalog } from './catalog/install.js';
import { tabInstalled } from './catalog/installed.js';
import { tabSources } from './catalog/sources.js';
import { tabStorage } from './catalog/storage.js';

EXTRA.views.catalog = async parts => {
  const tab = parts[1] || 'apps';
  const tabs = [
    ['apps', 'Catálogo'],
    ['installed', 'Instalados'],
    ['sources', 'Fontes'],
    ['storage', 'Armazenamento'],
  ];
  const href = k => '#/catalog' + (k === 'apps' ? '' : '/' + k);
  const body = await ({ apps: tabCatalog, installed: tabInstalled, sources: tabSources, storage: tabStorage }[tab] || tabCatalog)();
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
