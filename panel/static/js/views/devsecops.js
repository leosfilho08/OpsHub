/* DevSecOps: política, exceções, registries, perfis seccomp, SBOM e postura. */
import { h } from '../core/dom.js';
import { EXTRA } from '../core/state.js';
import { head, tabsNav } from '../core/ui.js';
import { tabApps } from './devsecops/apps.js';
import { tabPolicy } from './devsecops/policy.js';
import { tabPosture } from './devsecops/posture.js';
import { tabRegistries } from './devsecops/registries.js';
import { tabSeccomp } from './devsecops/seccomp.js';
import { tabWaivers } from './devsecops/waivers.js';

const address = tab => '#/devsecops' + (tab === 'policy' ? '' : '/' + tab);

EXTRA.views.devsecops = async parts => {
  const tab = parts[1] || 'policy';
  const tabs = [
    ['policy', 'Política'],
    ['apps', 'Aplicações'],
    ['waivers', 'Exceções'],
    ['registries', 'Registries'],
    ['seccomp', 'Perfis seccomp'],
    ['posture', 'Postura e runtime'],
  ];
  const body = await (
    { policy: tabPolicy, apps: tabApps, waivers: tabWaivers, registries: tabRegistries, seccomp: tabSeccomp, posture: tabPosture }[tab] ||
    tabPolicy
  )();
  return {
    node: h(
      'div',
      {},
      head('Regras de segurança', 'DevSecOps: o que é verificado antes de publicar, o que bloqueia e como estão os containers no ar'),
      tabsNav(
        'Regras de segurança',
        tabs.map(([k, name]) => [address(k), name]),
        address(tab),
      ),
      body,
    ),
  };
};
