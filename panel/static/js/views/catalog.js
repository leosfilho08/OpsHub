/* Catálogo de aplicações e bancos, serviços instalados, fontes e armazenamento. */
import { h } from '../core/dom.js';
import { IC } from '../core/icons.js';
import { EXTRA } from '../core/state.js';
import { head } from '../core/ui.js';
import { tabCatalog } from './catalog/install.js';
import { tabInstalled } from './catalog/installed.js';
import { tabSources } from './catalog/sources.js';
import { tabStorage } from './catalog/storage.js';

IC['#/catalog'] = 'M3 3h7v7H3z M14 3h7v7h-7z M3 14h7v7H3z M17.5 14v7 M14 17.5h7';

EXTRA.views.catalog = async parts => {
  const tab = parts[1] || 'apps';
  const tabs = [
    ['apps', 'Catálogo'],
    ['installed', 'Instalados'],
    ['sources', 'Fontes'],
    ['storage', 'Armazenamento'],
  ];
  const body = await ({ apps: tabCatalog, installed: tabInstalled, sources: tabSources, storage: tabStorage }[tab] || tabCatalog)();
  return {
    poll: 'waiting' in body.dataset, // um serviço recém-ligado ainda não respondeu: a tela confere de novo sozinha
    node: h(
      'div',
      {},
      head('Catálogo', 'Aplicativos e bancos de lojas (Portainer, CasaOS/ZimaOS), instalados no disco que você escolher'),
      h(
        'div',
        { class: 'tabs' },
        tabs.map(([k, l]) => h('a', { href: '#/catalog' + (k === 'apps' ? '' : '/' + k), class: k === tab ? 'on' : '' }, l)),
      ),
      body,
    ),
  };
};
