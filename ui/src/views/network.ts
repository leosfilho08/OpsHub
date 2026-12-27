/* Rede: portas deste computador, redes entre containers, domínios com HTTPS e ajustes. */
import { h } from '../core/dom';
import { EXTRA } from '../core/state';
import { head, tabsNav } from '../core/ui';
import { tabDomains } from './network/domains';
import { networkPage, tabNetworks } from './network/networks';
import { tabPorts } from './network/ports';
import { tabSettings } from './network/settings';

const TABS = [
  ['portas', 'Portas'],
  ['redes', 'Redes'],
  ['dominios', 'Domínios'],
  ['ajustes', 'Ajustes'],
];
const VIEW = { portas: tabPorts, redes: tabNetworks, dominios: tabDomains, ajustes: tabSettings };
const address = tab => '#/network' + (tab === 'portas' ? '' : '/' + tab);

EXTRA.views.network = async parts => {
  const tab = VIEW[parts[1]] ? parts[1] : 'portas';
  if (tab === 'redes' && parts[2]) return { node: await networkPage(decodeURIComponent(parts[2])) };
  const { body, actions = [], poll = false } = await VIEW[tab]();
  return {
    node: h(
      'div',
      {},
      head('Rede', 'Quem está aberto para fora, quem conversa com quem e em que endereço', actions),
      tabsNav(
        'Seções da rede',
        TABS.map(([k, name]) => [address(k), name]),
        address(tab),
      ),
      body,
    ),
    poll,
    every: 5000,
  };
};
