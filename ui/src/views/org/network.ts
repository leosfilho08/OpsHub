/* Rede de uma organização: o que vai junto na separação, o que deixaria de funcionar e a troca. */
import { asError } from '../../core/errors';
import { api } from '../../core/api';
import { h } from '../../core/dom';
import { render } from '../../core/router';
import { alertBox, ask, btn, kv, modal, section, toast } from '../../core/ui';

const names = list => (list.length ? list.join(', ') : 'nenhum');

/** Envia a mudança; se ela cortaria conexões em uso, mostra quais são e só segue se a pessoa confirmar. send(force) faz a chamada. */
async function confirmBreaks(send, done, okLabel = 'Continuar mesmo assim') {
  try {
    await send(false);
  } catch (e) {
    const problems = asError(e).data && asError(e).data.problems;
    if (!problems) {
      toast(asError(e).message, true);
      return false;
    }
    modal(
      'Isto vai parar de funcionar',
      h(
        'div',
        {},
        h(
          'ul',
          {},
          problems.map(p => h('li', {}, p.text)),
        ),
        h('p', { class: 'hint mt3' }, 'O mais seguro é resolver cada item antes de continuar.'),
      ),
      async () => {
        try {
          await send(true);
        } catch (err) {
          toast(asError(err).message, true);
          return false;
        }
        done();
      },
      okLabel,
    );
    return false;
  }
  done();
  return true;
}

function networkPanel(org, plan) {
  const put = separated => force => api('PUT', `/api/clients/${org.id}/network`, { separated, force });
  const separate = async () => {
    if (
      !(await ask(`Separar a rede de ${org.name}? As aplicações continuam no ar; pode haver uma oscilação de menos de um segundo.`, {
        ok: 'Separar rede',
      }))
    )
      return;
    await confirmBreaks(
      put(true),
      () => {
        toast('Rede separada');
        render();
      },
      'Separar mesmo assim',
    );
  };
  const join = async () => {
    if (
      !(await ask(`Voltar ${org.name} para a rede comum? As aplicações dela voltam a alcançar as das outras organizações.`, {
        ok: 'Voltar para a rede comum',
      }))
    )
      return;
    await confirmBreaks(put(false), () => {
      toast('De volta à rede comum');
      render();
    });
  };
  const on = plan.separated,
    stale = on && plan.wrong.length + plan.pending_services.length > 0;
  return h(
    'div',
    { class: 'sections' },
    section(
      'Separação no Docker',
      'Com rede própria, os containers de uma organização não alcançam os das outras, nem pelo nome nem pelo IP.',
      alertBox(
        on ? (plan.wrong.length ? 'warn' : 'ok') : 'info',
        on ? (plan.wrong.length ? 'Alguns containers estão fora da rede certa' : 'Rede separada') : 'Na rede comum',
        on
          ? plan.wrong.length
            ? names(plan.wrong) + '. Reaplique para corrigir.'
            : 'Aplicações novas desta organização já nascem nela.'
          : 'Os containers desta organização podem se comunicar com os das outras.',
      ),
      plan.problems.length > 0 &&
        h(
          'div',
          { class: 'mt4' },
          alertBox('warn', on ? 'Conexões cortadas pela separação' : 'Resolva antes de separar'),
          h(
            'ul',
            { class: 'mt3' },
            plan.problems.map(p => h('li', {}, p.text)),
          ),
        ),
      h(
        'div',
        { class: 'row mt4' },
        on ? stale && btn('Reaplicar rede', () => confirmBreaks(put(true), render), 'pri') : btn('Separar rede', separate, 'pri'),
        on && btn('Voltar para a rede comum', join),
      ),
    ),
    section(
      'O que faz parte',
      'Bancos vinculados e serviços usados só por esta organização acompanham as aplicações.',
      kv({
        Aplicações: names(plan.apps),
        Bancos: names(plan.databases),
        Serviços: names(plan.services),
        ...(plan.shared_databases.length && {
          'Bancos divididos': names(plan.shared_databases) + ' (outra organização também usa, então ficam nas duas redes)',
        }),
        ...(plan.pending_services.length &&
          on && { 'Serviços fora da separação': names(plan.pending_services) + '. Reaplique a rede para incluir.' }),
      }),
    ),
    (plan.cluster.length > 0 || plan.remote.length > 0) &&
      section(
        'Fora do alcance da separação',
        null,
        plan.cluster.length > 0 &&
          alertBox(
            'warn',
            'No Kubernetes: ' + names(plan.cluster),
            'A separação vale para o Docker. No cluster, estas aplicações ainda não são separadas.',
          ),
        plan.remote.length > 0 &&
          alertBox(
            'warn',
            'Em outros servidores: ' + names(plan.remote),
            'A porta de cada réplica fica aberta no servidor. Libere no firewall dele só o endereço do painel.',
          ),
      ),
  );
}

export { confirmBreaks, networkPanel };
