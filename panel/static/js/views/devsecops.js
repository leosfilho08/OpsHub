/* DevSecOps: política, exceções, registries, perfis seccomp, SBOM e postura. */
import { h } from '../core/dom.js';
import { IC } from '../core/icons.js';
import { EXTRA } from '../core/state.js';
import { head } from '../core/ui.js';
import { tabApps } from './devsecops/apps.js';
import { tabPolicy } from './devsecops/policy.js';
import { tabPosture } from './devsecops/posture.js';
import { tabRegistries } from './devsecops/registries.js';
import { tabSeccomp } from './devsecops/seccomp.js';
import { tabWaivers } from './devsecops/waivers.js';

IC['#/devsecops'] = 'M12 3l8 3v6c0 5-3.5 8-8 9-4.5-1-8-4-8-9V6z M9 12l2 2 4-4';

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
      head(
        'DevSecOps',
        'Segurança antes do build: segredos, SAST, SCA, imagens base, SBOM, integridade, exceções com validade e postura do servidor',
      ),
      h(
        'div',
        { class: 'tabs' },
        tabs.map(([k, l]) => h('a', { href: '#/devsecops' + (k === 'policy' ? '' : '/' + k), class: k === tab ? 'on' : '' }, l)),
      ),
      body,
    ),
  };
};
