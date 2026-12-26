/* Ansible: aba Resumo. */
import { h } from '../../core/dom';
import { count } from '../../core/format';
import { go } from '../../core/router';
import { alertBox, btn } from '../../core/ui';
import { runsOverview } from '../ansible-runs';
import { AS, findingsBox } from './common';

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
