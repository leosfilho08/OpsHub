/* Ansible: aba Resumo. */
import { api } from '../../core/api.js';
import { h } from '../../core/dom.js';
import { go } from '../../core/router.js';
import { badge, btn } from '../../core/ui.js';
import { viewAnsible } from '../ansible-runs.js';
import { AS, LV } from './common.js';

export async function tabResumo() {
  const ov = await viewAnsible([]);
  const cfg = await api('GET', '/api/ansible/config');
  const errs = cfg.findings.filter(f => f.level === 'error').length;
  const top = h(
    'div',
    { class: 'card ' + (errs ? 'warnbox' : 'okbox'), style: 'margin-bottom:12px' },
    h('b', {}, errs ? `${errs} pendência(s) antes de aplicar` : 'Configuração pronta para simular ou aplicar'),
    h(
      'div',
      { class: 'row', style: 'margin-top:8px' },
      btn('Abrir configuração', () => go('#/ansible/config')),
      btn(
        'Simular agora',
        () => {
          AS.apply.mode = 'check';
          go('#/ansible/executar');
        },
        'pri',
      ),
    ),
    cfg.findings.slice(0, 4).map(f => h('div', { class: 'check' }, badge(LV[f.level][0], LV[f.level][1]), h('div', {}, f.msg))),
  );
  return { node: h('div', {}, top, ov.node), poll: ov.poll, every: 20000 };
}
