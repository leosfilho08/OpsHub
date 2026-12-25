/* Minha organização: o que a pessoa de uma empresa vê sobre ela, e o Responsável cuidando das pessoas. */
import { api } from '../core/api.js';
import { h } from '../core/dom.js';
import { EXTRA, isClient } from '../core/state.js';
import { head, kpis } from '../core/ui.js';
import { membersTable } from './org/members.js';

EXTRA.views.org = async () => {
  if (!isClient()) return EXTRA.views.clients([]); // a equipe não tem uma organização própria: vê todas
  const o = await api('GET', '/api/org');
  return {
    node: h(
      'div',
      {},
      head(
        o.name,
        o.manager
          ? 'As pessoas da sua organização e o que cada uma pode fazer'
          : 'As pessoas da sua organização. Quem muda é o Responsável.',
      ),
      kpis('Resumo da organização', [
        ['Aplicações', o.apps, o.max_apps ? `limite de ${o.max_apps}` : 'cadastradas pela equipe da plataforma', '', '#/apps'],
        ['Pessoas ativas', o.members.filter(m => !m.disabled).length],
        [
          'Rede no Docker',
          o.separated ? 'Separada' : 'Comum',
          o.separated ? 'isolada das outras organizações' : 'dividida com outras aplicações da plataforma',
        ],
      ]),
      h('div', { class: 'mt5' }, membersTable({ key: 'my-org', base: '/api/org/members', members: o.members, manage: o.manager })),
    ),
  };
};
