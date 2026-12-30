/* Testes que o código tem e ninguém ligou: o aviso e o botão que cadastra todos de uma vez. */
import { act, api } from '../../core/api';
import { h } from '../../core/dom';
import { count } from '../../core/format';
import { go, render } from '../../core/router';
import { staff } from '../../core/state';
import { alertBox, btn, toast } from '../../core/ui';

/** Liga e já roda na versão no ar; a aba Testes mostra o resultado chegando. */
async function turnOnTests(id) {
  const r = await act(() => api('POST', `/api/apps/${id}/tests/adopt`));
  if (!r) return;
  toast(`${count(r.added, 'conjunto de testes ligado', 'conjuntos de testes ligados')}. Rodando agora e em toda publicação`);
  r.skipped.forEach(s => toast(s, true));
  const to = `#/apps/${id}/tests`;
  location.hash === to ? render() : go(to);
}

const idleTests = (id, names) =>
  names.length > 0 &&
  staff('viewer') &&
  h(
    'div',
    { class: 'mb4' },
    alertBox(
      'info',
      'O código tem testes, mas eles estão desligados aqui',
      `${names.join(', ')}. Ligados, eles rodam em toda publicação e avisam se algo falhar, sem barrar. Para barrar, edite o teste na aba Testes.`,
      staff('dev') && btn('Ligar os testes', () => turnOnTests(id), 'sm'),
    ),
  );

export { idleTests, turnOnTests };
