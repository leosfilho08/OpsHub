/* Excluir uma aplicação: a mesma confirmação na lista, na visão geral e na página dela. */
import { act, api } from '../../core/api.js';
import { go, render } from '../../core/router.js';
import { ask } from '../../core/ui.js';

async function removeApp(a) {
  const sure = await ask(
    `Excluir a aplicação ${a.name}? Ela sai do ar, e o histórico de publicações e as variáveis dela são apagados. Não dá para desfazer. ` +
      'O repositório, os bancos de dados, os volumes e os backups continuam guardados. Digite o nome da aplicação para confirmar.',
    { type: a.name },
  );
  if (!sure || !(await act(() => api('DELETE', '/api/apps/' + a.id), 'Aplicação excluída'))) return;
  if (location.hash.startsWith(`#/apps/${a.id}`)) go('#/apps');
  else render();
}

export { removeApp };
