/* Aplicação Docker Compose: serviços no ar e as opções próprias deste tipo. */
import { act, api } from '../../core/api';
import { h } from '../../core/dom';
import { render } from '../../core/router';
import { EXTRA, staff } from '../../core/state';
import { dataTable } from '../../core/table';
import { badge, btn, empty, field, section } from '../../core/ui';

const STATUS = { ok: 'success', wait: 'running', bad: 'failed' };

/** Campos do Compose usados no cadastro e na tela da aplicação. Devolve {nodes, values}. */
function composeFields(a: Record<string, any> = {}, dis = false) {
  const file = h('input', { value: a.compose_file || '', class: 'mono', placeholder: 'encontrado sozinho', disabled: dis });
  const main = h('input', { value: a.compose_service || '', class: 'mono', placeholder: 'escolhido pela porta', disabled: dis });
  return {
    fields: { compose_file: file, compose_service: main },
    nodes: [
      field('Arquivo do Compose', file, '', 'Vazio usa compose.yaml ou docker-compose.yml.'),
      field('Serviço que recebe as visitas', main, '', 'Opcional.'),
    ],
    values: () => ({ compose_file: file.value.trim(), compose_service: main.value.trim() }),
  };
}

const describe = s => {
  if (s.once) return s.status === 'ok' ? 'concluído' : s.status === 'wait' ? 'executando' : 'falhou';
  return s.status === 'ok' ? 'no ar' : s.status === 'wait' ? 'iniciando' : 'parado';
};

EXTRA.handlers.services = async a => {
  const d = await api('GET', `/api/apps/${a.id}/services`),
    dis = !staff('dev'),
    opts = composeFields(a, dis);
  const save = async () => {
    if (await act(() => api('PATCH', `/api/apps/${a.id}`, opts.values()), 'Salvo. Vale a partir da próxima publicação')) render();
  };
  const node = h(
    'div',
    {},
    dataTable({
      key: 'services:' + a.id,
      title: 'Serviços',
      rows: d.services,
      columns: [
        { name: 'Serviço', sort: s => s.name, cell: s => [h('b', {}, s.name), h('div', { class: 'hint mono' }, s.container)] },
        { name: 'Situação', sort: describe, cell: s => badge(STATUS[s.status], describe(s)) },
        {
          name: 'Papel',
          cell: s => (s.main ? 'Recebe as visitas' : s.once ? 'Roda uma vez a cada publicação' : 'Apoio, só na rede interna'),
        },
      ],
      none: empty('Nenhum serviço ainda', 'Eles aparecem depois da primeira publicação.'),
    }),
    h(
      'div',
      { class: 'sections mt6' },
      section(
        'Arquivo do Compose',
        'De onde o painel lê os serviços.',
        opts.nodes,
        !dis && h('div', { class: 'mt4' }, btn('Salvar', save, 'pri')),
      ),
      section(
        'Como o painel usa o arquivo',
        null,
        h(
          'ul',
          { class: 'm0' },
          [
            'As variáveis cadastradas aqui preenchem os ${NOMES} do compose e chegam ao serviço principal.',
            'Só o serviço principal fica acessível de fora. Os outros conversam entre si pelo nome.',
            'Os volumes guardam os dados entre publicações e entram nos backups.',
            'Se a versão nova falhar, a anterior volta sozinha.',
            'Privilégios, pastas e rede do servidor são recusados, com o motivo no log.',
          ].map(x => h('li', {}, x)),
        ),
      ),
    ),
  );
  return { node, poll: d.services.length > 0, every: 10000 };
};

export { composeFields };
