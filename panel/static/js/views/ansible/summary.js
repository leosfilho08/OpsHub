/* Ansible: aba Resumo. */
import { h } from '../../core/dom.js';
import { count } from '../../core/format.js';
import { go } from '../../core/router.js';
import { alertBox, btn } from '../../core/ui.js';
import { runsOverview } from '../ansible-runs.js';
import { AS, findingsBox } from './common.js';

export async function tabResumo(cfg) {
  const errors = cfg.findings.filter(f => f.level === 'error');
  const simulate = () => {
    AS.apply.mode = 'check';
    go('#/ansible/executar');
  };
  const actions = [
    btn('Abrir configuração', () => go('#/ansible/config'), 'sm'),
    btn('Simular', simulate, errors.length ? 'sm' : 'sm pri', { icon: 'play' }),
  ];
  return {
    node: h(
      'div',
      {},
      errors.length
        ? alertBox(
            'warn',
            `${count(errors.length, 'pendência', 'pendências')} antes de aplicar`,
            'Resolva os itens abaixo em Configuração, Servidores e Segredos.',
            ...actions,
          )
        : alertBox('ok', 'Configuração pronta para simular ou aplicar', '', ...actions),
      errors.length > 0 && findingsBox(errors),
      h('div', { class: 'mt5' }, await runsOverview()),
    ),
    poll: true,
    every: 20000,
  };
}
