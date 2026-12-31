/* Etapa que passou muito do tempo normal: o provável motivo e o botão de cancelar. */
import { act, api } from '../../core/api';
import { h } from '../../core/dom';
import { dur } from '../../core/format';
import { render } from '../../core/router';
import { can } from '../../core/state';
import { alertBox, ask, btn } from '../../core/ui';

/** `live` diz se já há uma versão no ar, que o cancelamento não derruba. */
async function cancelDeploy(appId: number, id: number, live: boolean) {
  const kept = live ? ' A versão que está no ar continua.' : '';
  if (!(await ask(`Cancelar a publicação #${id}?${kept}`))) return;
  if (await act(() => api('POST', `/api/apps/${appId}/deployments/${id}/cancel`), 'Cancelando a publicação')) render();
}

const spent = (seconds: number) => dur(1, 1 + seconds);
const titleOf = slow => `A etapa ${slow.label} está demorando mais que o normal`;
const textOf = slow =>
  `Já são ${spent(slow.seconds)}${slow.normal == null ? '' : `, e costuma levar ${slow.normal < 1 ? 'menos de 1 s' : spent(slow.normal)}`}. ${slow.why}`;

const slowAlert = (slow, onCancel) =>
  alertBox('warn', titleOf(slow), textOf(slow), can('dev') && btn('Cancelar', onCancel, 'sm', { icon: 'x' }));

/** O mesmo aviso em uma tela que se atualiza no lugar. O texto muda sem recriar o botão, e o leitor de tela só ouve quando o aviso aparece. */
function slowBox(onCancel, onChange: (on: boolean) => void) {
  const says = h('p', { class: 'sr-only', role: 'status' }),
    box = h('div', {}),
    el = h('div', {}, says, box);
  let name = '';
  const update = slow => {
    const next = slow ? slow.name : '';
    if (next !== name) {
      name = next;
      box.className = slow ? 'mb4' : '';
      box.replaceChildren(...(slow ? [slowAlert(slow, onCancel)] : []));
      says.textContent = slow ? titleOf(slow) + '.' : '';
      onChange(!!slow);
    } else if (slow) {
      const p = box.querySelector('p');
      if (p!.textContent !== textOf(slow)) p!.textContent = textOf(slow);
    }
  };
  return { el, update };
}

export { cancelDeploy, slowAlert, slowBox };
