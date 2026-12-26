/* Redes do Docker: a lista, a página de cada uma e as janelas de criar, ligar e desligar. */
import { act, api } from '../../core/api.js';
import { h } from '../../core/dom.js';
import { named } from '../../core/form.js';
import { count } from '../../core/format.js';
import { go, render } from '../../core/router.js';
import { can } from '../../core/state.js';
import { dataTable } from '../../core/table.js';
import { alertBox, ask, badge, btn, crumbs, empty, field, head, item, kv, menu, modal, toast, toggle } from '../../core/ui.js';
import { confirmBreaks } from '../org/network.js';

const url = (name, more = '') => '/api/network/networks/' + encodeURIComponent(name) + more;
const page = name => '#/network/redes/' + encodeURIComponent(name);
const STATE = { running: 'ligado', paused: 'pausado', restarting: 'reiniciando' };
const LEAVE = { app: 'aplicação', database: 'banco', service: 'serviço' };

function createNetwork() {
  const name = h('input', { placeholder: 'integracao', autocomplete: 'off', maxlength: 40 }),
    note = h('input', { placeholder: 'Loja e estoque trocam pedidos', maxlength: 200 }),
    subnet = h('input', { placeholder: 'automática', class: 'mono', autocomplete: 'off' });
  const [closedRow, closed] = toggle(
    'Sem acesso à internet',
    'Quem estiver só nesta rede não sai para a internet nem abre portas neste computador. Bom para bancos.',
    false,
  );
  named({ name });
  modal(
    'Criar rede',
    h(
      'div',
      {},
      h('p', { class: 'muted mb4' }, 'Containers na mesma rede se encontram pelo nome. Criar não muda nada no que já está no ar.'),
      field('Nome', name, '', 'Letras minúsculas, números e hífen.'),
      field('Para que serve (opcional)', note),
      h('div', { class: 'mt4' }, closedRow),
      h(
        'details',
        { class: 'adv mt4' },
        h('summary', {}, 'Opções avançadas'),
        field('Faixa de endereços', subnet, '', 'Vazio, o Docker escolhe uma livre. Para fixar, use algo como 172.30.0.0/24.'),
      ),
    ),
    async () => {
      const body = { name: name.value, note: note.value, internal: closed.checked, subnet: subnet.value };
      const r = await act(() => api('POST', '/api/network/networks', body), 'Rede criada');
      if (!r) return false;
      go(page(r.name));
    },
    'Criar rede',
  );
}

async function remove(n) {
  const extra =
    n.kind === 'custom' ? '' : ' Ela não foi criada aqui: se um projeto do Docker Compose usa esta rede, ele a cria de novo ao ligar.';
  if (!(await ask(`Remover a rede ${n.name}? Ninguém está nela.${extra}`))) return;
  if (await act(() => api('DELETE', url(n.name)), 'Rede removida')) go('#/network/redes');
}

const flags = n => [n.internal && badge('info', 'sem internet'), n.mixes.length > 0 && badge('warning', 'fura a separação')];

async function tabNetworks() {
  const { networks } = await api('GET', '/api/network/networks');
  const admin = can('admin');
  return {
    actions: [admin && btn('Criar rede', createNetwork, 'pri', { icon: 'plus' })],
    body: h(
      'div',
      { class: 'stack' },
      h('p', { class: 'muted' }, 'Uma rede é um grupo de containers que podem conversar. Quem está em redes diferentes não se alcança.'),
      dataTable({
        key: 'networks',
        rows: networks,
        search: n => `${n.title} ${n.name} ${n.about} ${n.subnet}`,
        placeholder: 'Buscar rede',
        columns: [
          {
            name: 'Rede',
            sort: n => n.title,
            cell: n => [h('a', { href: page(n.name) }, h('b', {}, n.title)), ' ', flags(n), h('div', { class: 'hint' }, n.about)],
          },
          {
            name: 'Quem está nela',
            sort: n => n.count,
            cell: n =>
              n.count
                ? [
                    count(n.count, 'container', 'containers'),
                    n.running < n.count &&
                      h('div', { class: 'hint' }, `${n.count - n.running} desligado${n.count - n.running > 1 ? 's' : ''}`),
                  ]
                : h('span', { class: 'muted' }, 'ninguém'),
          },
          { name: 'Endereços', cls: 'mono', cell: n => n.subnet || '—' },
          {
            name: '',
            cls: 'act',
            cell: n =>
              menu(
                'Ações da rede ' + n.title,
                item('eye', 'Ver quem está nela', null, { href: page(n.name) }),
                admin &&
                  n.editable &&
                  item('trash', 'Remover', () => remove(n), {
                    danger: true,
                    disabled: !n.removable,
                    title: n.removable ? null : 'Não dá para remover: ' + n.keep_reason,
                  }),
              ),
          },
        ],
        none: empty('Nenhuma rede ainda'),
      }),
    ),
  };
}

function connect(n) {
  const able = n.candidates.filter(c => !c.why),
    not = n.candidates.filter(c => c.why);
  if (!able.length) return modal('Ninguém para ligar', h('p', {}, 'Todos os containers que podem entrar nesta rede já estão nela.'));
  const pick = h(
    'select',
    {},
    able.map(c =>
      h('option', { value: c.name }, c.name + (c.owner ? ` (${c.owner.name})` : ' (fora do painel)') + (c.running ? '' : ', desligado')),
    ),
  );
  modal(
    'Ligar um container a ' + n.title,
    h(
      'div',
      {},
      field('Container', pick),
      h(
        'p',
        { class: 'mt4' },
        'Ele continua nas redes em que já está e não reinicia. Aplicações, bancos e serviços do painel continuam ligados mesmo depois de um novo deploy.',
      ),
      not.length > 0 &&
        h(
          'details',
          { class: 'adv mt4' },
          h('summary', {}, `${count(not.length, 'container não pode', 'containers não podem')} entrar`),
          not.map(c => h('div', { class: 'check' }, h('b', {}, c.name), h('span', { class: 'hint' }, c.why))),
        ),
    ),
    async () => {
      const container = pick.value;
      return confirmBreaks(
        force => api('POST', url(n.name, '/connect'), { container, force }),
        () => {
          document.querySelectorAll('.modal').forEach(m => m.remove());
          toast(`Ligado. Na rede ${n.title}, os outros o acham pelo nome ${container}`);
          render();
        },
        'Ligar mesmo assim',
      );
    },
    'Ligar',
  );
}

async function disconnect(n, m) {
  const group = m.owner && LEAVE[m.owner.kind];
  if (
    !(await ask(
      `Desligar ${m.name} da rede ${n.title}? Ele para de conversar com quem está só nela.` +
        (group === 'aplicação' ? ' Vale para todas as cópias da aplicação.' : ''),
      { ok: 'Desligar da rede' },
    ))
  )
    return;
  await confirmBreaks(
    force => api('POST', url(n.name, '/disconnect'), { container: m.name, force }),
    () => {
      toast('Desligado da rede');
      render();
    },
    'Desligar mesmo assim',
  );
}

const ownerOf = m => (m.owner ? m.owner.name : 'Fora do painel');

async function networkPage(name) {
  const n = await api('GET', url(name));
  const admin = can('admin');
  const join = n.kind === 'custom' || n.kind === 'other' || n.kind === 'common';
  return h(
    'div',
    {},
    crumbs(['#/network', 'Rede'], ['#/network/redes', 'Redes'], [null, n.title]),
    head(
      n.title,
      n.about,
      n.org_id && h('a', { class: 'btn', href: `#/clients/${n.org_id}/rede` }, 'Abrir a organização'),
      admin &&
        n.editable &&
        btn('Remover', () => remove(n), 'dan', {
          disabled: !n.removable,
          title: n.removable ? null : 'Não dá para remover: ' + n.keep_reason,
        }),
      admin && join && btn('Ligar um container', () => connect(n), 'pri', { icon: 'link' }),
    ),
    h(
      'div',
      { class: 'stack' },
      n.mixes.length > 0 &&
        alertBox(
          'warn',
          'Esta rede fura a separação entre organizações',
          `Containers de ${n.mixes.join(' e ')} alcançam quem é de fora por aqui. Se não for de propósito, desligue um dos lados.`,
        ),
      n.waiting.length > 0 &&
        alertBox('info', 'Entram quando ligarem: ' + n.waiting.join(', '), 'Estão guardados nesta rede, mas não têm container agora.'),
      dataTable({
        key: 'net:' + n.name,
        rows: n.members,
        order: [0, 'asc'],
        search: m => `${m.name} ${m.image} ${ownerOf(m)} ${m.addresses.join(' ')} ${m.ip}`,
        placeholder: 'Buscar container',
        columns: [
          { name: 'Container', sort: m => m.name, cell: m => [h('b', {}, m.name), h('div', { class: 'hint' }, ownerOf(m))] },
          {
            name: 'Como os outros o acham',
            cell: m => [
              m.addresses.length ? m.addresses.map(a => h('div', { class: 'mono' }, a)) : h('span', { class: 'muted' }, 'só pelo IP'),
              m.ip && h('div', { class: 'hint mono' }, m.ip),
            ],
          },
          { name: 'Também está em', cell: m => (m.others.length ? m.others.map(o => h('div', { class: 'mono' }, o)) : '—') },
          {
            name: 'Estado',
            sort: m => m.state,
            cell: m => badge(m.state === 'running' ? 'success' : 'skipped', STATE[m.state] || 'desligado'),
          },
          {
            name: '',
            cls: 'act',
            cell: m =>
              admin &&
              menu(
                'Ações de ' + m.name,
                item('unlink', 'Desligar desta rede', () => disconnect(n, m), {
                  danger: true,
                  disabled: !!m.locked,
                  title: m.locked || null,
                }),
              ),
          },
        ],
        none: empty('Ninguém nesta rede', join ? 'Ligue dois ou mais containers para eles se acharem pelo nome.' : null),
      }),
      kv({
        'Nome no Docker': h('span', { class: 'mono' }, n.name),
        'Faixa de endereços': h('span', { class: 'mono' }, n.subnet || '—'),
        Internet: n.internal ? 'bloqueada nesta rede' : 'liberada',
        ...(n.keep_reason && { 'Por que não dá para remover': n.keep_reason }),
      }),
    ),
  );
}

export { createNetwork, networkPage, tabNetworks };
