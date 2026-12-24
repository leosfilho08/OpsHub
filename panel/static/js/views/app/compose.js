/* Aplicação Docker Compose: serviços no ar e as opções próprias deste tipo. */
import { act, api } from '../../core/api.js';
import { h } from '../../core/dom.js';
import { render } from '../../core/router.js';
import { EXTRA, staff } from '../../core/state.js';
import { badge, btn, empty, field } from '../../core/ui.js';

const STATUS = { ok: 'success', wait: 'running', bad: 'failed' };

/** Campos do Compose usados no cadastro e na tela da aplicação. Devolve {nodes, values}. */
function composeFields(a = {}, dis = false) {
  const file = h('input', { value: a.compose_file || '', class: 'mono', placeholder: 'encontrado sozinho', disabled: dis });
  const main = h('input', { value: a.compose_service || '', class: 'mono', placeholder: 'escolhido pela porta', disabled: dis });
  return {
    nodes: [
      field('Arquivo do Compose (vazio = compose.yaml ou docker-compose.yml)', file),
      field('Serviço que recebe as visitas (opcional)', main),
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
    if (await act(() => api('PATCH', `/api/apps/${a.id}`, opts.values()), 'Salvo. Vale a partir do próximo deploy')) render();
  };
  const list = d.services.length
    ? h(
        'table',
        {},
        h(
          'thead',
          {},
          h(
            'tr',
            {},
            ['Serviço', 'Situação', 'Papel', 'Container'].map(x => h('th', {}, x)),
          ),
        ),
        h(
          'tbody',
          {},
          d.services.map(s =>
            h(
              'tr',
              {},
              h('td', {}, h('b', {}, s.name)),
              h('td', {}, badge(STATUS[s.status], describe(s))),
              h('td', {}, s.main ? 'Recebe as visitas' : s.once ? 'Roda uma vez a cada deploy' : 'Apoio (só na rede interna)'),
              h('td', { class: 'mono' }, s.container),
            ),
          ),
        ),
      )
    : empty('Os serviços aparecem aqui depois do primeiro deploy.');
  const node = h(
    'div',
    { class: 'grid' },
    h('div', { class: 'card' }, h('h2', {}, 'Serviços'), list),
    h(
      'div',
      { class: 'grid g2' },
      h(
        'div',
        { class: 'card' },
        h('h2', {}, 'Arquivo do Compose'),
        h('div', { class: 'form' }, opts.nodes),
        !dis && h('div', { class: 'row', style: 'margin-top:14px' }, btn('Salvar', save, 'pri')),
      ),
      h(
        'div',
        { class: 'card' },
        h('h2', {}, 'Como o painel usa o seu arquivo'),
        h(
          'ul',
          {},
          [
            'As variáveis cadastradas aqui preenchem os ${NOMES} do compose e chegam ao serviço principal.',
            'Só o serviço principal fica acessível de fora. Os outros conversam entre si pelo nome.',
            'Os volumes guardam os dados entre deploys e entram nos backups.',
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
