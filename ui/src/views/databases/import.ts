/* Trazer para um banco o conteúdo de um arquivo feito em outro servidor. */
import { act, upload } from '../../core/api';
import { h } from '../../core/dom';
import { invalid } from '../../core/form';
import { bytes, ENGINES } from '../../core/format';
import { render } from '../../core/router';
import { field, modal, toast } from '../../core/ui';

const HOW = {
  postgres: 'pg_dump -Fc -U usuario nome_do_banco > banco.dump',
  mysql: 'mysqldump --single-transaction -u usuario -p nome_do_banco > banco.sql',
  mariadb: 'mariadb-dump --single-transaction -u usuario -p nome_do_banco > banco.sql',
  mongo: 'mongodump --db nome_do_banco --archive=banco.archive.gz --gzip',
  redis: 'redis-cli --rdb banco.rdb',
};
const ACCEPT = { postgres: '.sql,.gz,.dump', mysql: '.sql,.gz', mariadb: '.sql,.gz', mongo: '.archive,.gz', redis: '.rdb' };

function importFile(d) {
  const file = h('input', { type: 'file', accept: ACCEPT[d.engine] }),
    typed = h('input', { autocomplete: 'off', placeholder: d.name }),
    status = h('p', { class: 'hint mt3', role: 'status' });
  modal(
    `Importar para ${d.name}`,
    h(
      'div',
      {},
      h('p', {}, 'O conteúdo atual do banco é trocado pelo do arquivo. Antes, o painel guarda o estado de agora em um backup.'),
      ['mysql', 'mariadb', 'mongo'].includes(d.engine) &&
        d.links.length > 0 &&
        h('p', { class: 'muted' }, 'As aplicações vinculadas saem do ar durante a importação e voltam sozinhas.'),
      field('Arquivo', file, '', [
        d.accepts ? `Aceita ${d.accepts}. ` : '',
        'Para criar no servidor de origem: ',
        h('code', {}, HOW[d.engine]),
      ]),
      field(`Digite “${d.name}” para confirmar`, typed),
      status,
    ),
    async () => {
      const f = file.files![0];
      if (!f) return invalid(file, 'Escolha um arquivo');
      if (d.import_max && f.size > d.import_max)
        return invalid(file, `Este arquivo tem ${bytes(f.size)}, e aqui cabem até ${bytes(d.import_max)}`);
      if (typed.value.trim() !== d.name) return invalid(typed, 'Digite o nome do banco');
      const r = await act(() =>
        upload(`/api/databases/${d.id}/import?confirm=${encodeURIComponent(d.name)}`, f, sent => {
          status.textContent =
            sent < f.size
              ? `Enviando: ${Math.floor((sent / f.size) * 100)}% de ${bytes(f.size)}. Não feche esta página.`
              : `Arquivo recebido. Colocando os dados no ${ENGINES[d.engine]}, o que pode levar alguns minutos.`;
        }),
      );
      if (!r) return ((status.textContent = ''), false);
      toast(`Importado${r.content ? ': ' + r.content : ''}`);
      render();
    },
    'Importar',
  );
}

export { importFile };
