/* Ansible: aba Situação. O único lugar que lista o que falta, cada item com o botão que leva ao ponto certo. */
import { h } from '../../core/dom';
import { count } from '../../core/format';
import { go } from '../../core/router';
import { alertBox, btn } from '../../core/ui';
import { runsOverview } from '../ansible-runs';
import { AS, findingsBox } from './common';
import { editSecret } from './secrets';

export async function tabResumo(cfg) {
  const errors = cfg.findings.filter(f => f.level === 'error');
  const simulate = () => {
    AS.apply.mode = 'check';
    go('#/ansible/executar');
  };
  const actions = [btn('Simular', simulate, errors.length ? 'sm' : 'sm pri', { icon: 'play' })];
  const fix = f => {
    if (!cfg.can_edit) return null;
    const missing = cfg.secrets.find(s => s.key === f.key),
      where = f.key === 'inventory' ? 'servidores' : f.key;
    return btn('Resolver', () => (missing ? editSecret(missing) : go('#/ansible/config/' + where)), 'sm', {
      'aria-label': 'Resolver: ' + f.msg,
    });
  };
  return {
    node: h(
      'div',
      {},
      errors.length
        ? alertBox(
            'warn',
            `${count(errors.length, 'pendência', 'pendências')} antes de aplicar`,
            cfg.can_edit ? '' : 'Só um administrador resolve estes itens.',
            ...actions,
          )
        : alertBox('ok', 'Configuração pronta para simular ou aplicar', '', ...actions),
      cfg.findings.length > 0 && findingsBox(cfg.findings, fix),
      h('div', { class: 'mt5' }, await runsOverview()),
    ),
    poll: true,
    every: 20000,
  };
}
