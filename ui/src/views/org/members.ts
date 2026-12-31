/* Pessoas de uma organização: a mesma tabela para a equipe da plataforma e para o Responsável pela organização. */
import { act, api } from '../../core/api';
import { h } from '../../core/dom';
import { named } from '../../core/form';
import { ago } from '../../core/format';
import { linked } from '../../core/places';
import { render } from '../../core/router';
import { S, isClient } from '../../core/state';
import { dataTable } from '../../core/table';
import { ask, badge, btn, copy, divider, drawer, empty, field, item, menu, modal } from '../../core/ui';

const PAPERS = [
  ['viewer', 'Só leitura', 'Acompanha aplicações, publicações e logs. Não muda nada.'],
  ['dev', 'Desenvolvedor', 'Publica, volta versões e edita variáveis.'],
  ['manager', 'Responsável', 'Faz o mesmo e também cuida das pessoas da organização.'],
];
const PAPER = Object.fromEntries(PAPERS.map(([id, name]) => [id, name]));

/** Escolha entre papéis ou perfis, [valor, nome, explicação], com a explicação de cada um à vista */
function rolePicker(options, value, { label = 'Papel', disabled }: { label?: string; disabled?: boolean } = {}) {
  const inputs = options.map(([id]) => h('input', { type: 'radio', name: 'papel', value: id, checked: id === value, disabled }));
  const box = h(
    'div',
    { role: 'radiogroup', 'aria-label': label },
    options.map(([, name, text], i) =>
      h('label', { class: 'pick' }, inputs[i], h('span', {}, h('b', {}, name), h('span', { class: 'hint' }, text))),
    ),
  );
  return { box, value: () => inputs.find(i => i.checked).value };
}

/** Mostra o link de uso único em que a própria pessoa cria a senha */
function showLink(username, r) {
  modal(
    'Link para criar a senha',
    h(
      'div',
      {},
      h('p', {}, 'Entregue a ', h('b', {}, username), ` por um canal seguro. Vale ${r.expires_minutes} minutos e funciona uma vez.`),
      h('div', { class: 'keybox small' }, r.link),
      h(
        'div',
        { class: 'mt3' },
        btn('Copiar link', () => copy(r.link, 'Link copiado'), '', { icon: 'copy' }),
      ),
      r.needs_base &&
        h(
          'p',
          { class: 'hint mt3' },
          isClient()
            ? 'Falta o endereço do painel no link. Coloque na frente o endereço que você usa para entrar.'
            : linked('Defina o endereço do painel em Rede, Domínios, para o link sair completo.'),
        ),
    ),
    null,
  );
}

/** Tabela de pessoas. `base` é o endereço da API: /api/org/members ou /api/clients/<id>/members. */
function membersTable({ key, base, members, manage }) {
  const add = () => {
    const name = h('input', { autocomplete: 'off', placeholder: 'ana.souza' }),
      mail = h('input', { type: 'email', autocomplete: 'off', placeholder: 'ana@empresa.com.br' }),
      role = rolePicker(PAPERS, 'dev');
    named({ username: name, email: mail });
    drawer(
      'Adicionar pessoa',
      'Você recebe um link para a pessoa criar a própria senha.',
      h(
        'div',
        {},
        field('Usuário', name),
        field('E-mail (opcional)', mail, '', 'Serve para recuperar a senha, depois que a pessoa confirmar.'),
        h('div', { class: 'fld' }, h('label', {}, 'Papel'), role.box),
      ),
      {
        okLabel: 'Adicionar pessoa',
        onOk: async () => {
          const r = await act(
            () => api('POST', base, { username: name.value, email: mail.value, role: role.value() }),
            'Pessoa adicionada',
          );
          if (!r) return false;
          await render();
          showLink(r.username, r);
        },
      },
    );
  };
  const change = (m, body, msg) => act(() => api('PATCH', `${base}/${m.username}`, body), msg);
  const editRole = m => {
    const role = rolePicker(PAPERS, m.role);
    drawer('Papel de ' + m.username, null, role.box, {
      okLabel: 'Salvar papel',
      onOk: async () => {
        if (role.value() === m.role) return true;
        if (!(await change(m, { role: role.value() }, 'Papel alterado'))) return false;
        render();
      },
    });
  };
  const toggleOff = async m => {
    if (!m.disabled && !(await ask(`Desativar ${m.username}? A pessoa sai na hora e não entra mais até ser reativada.`))) return;
    if (await change(m, { disabled: !m.disabled }, m.disabled ? 'Pessoa reativada' : 'Pessoa desativada')) render();
  };
  const newLink = async m => {
    const r = await act(() => api('POST', `${base}/${m.username}/link`));
    if (r) showLink(m.username, r);
  };
  const isMe = m => m.username === S.user!.username;
  return dataTable({
    key,
    title: 'Pessoas',
    rows: members,
    order: [0, 'asc'],
    search: m => [m.username, m.email, PAPER[m.role]].join(' '),
    placeholder: 'Buscar pessoa',
    actions: manage && members.length > 0 && btn('Adicionar pessoa', add, 'pri sm'),
    rowCls: m => (m.disabled ? 'dim' : null),
    columns: [
      {
        name: 'Pessoa',
        sort: m => m.username,
        cell: m => [
          h('b', {}, m.username),
          isMe(m) && h('span', { class: 'hint' }, ' (você)'),
          m.email && h('div', { class: 'hint' }, m.email),
        ],
      },
      {
        name: 'Papel',
        sort: m => PAPER[m.role],
        cell: m => badge(m.role === 'manager' ? 'admin' : m.role === 'dev' ? 'info' : 'skipped', PAPER[m.role]),
      },
      manage && { name: 'Último acesso', sort: m => m.last_seen || 0, cell: m => (m.last_seen ? ago(m.last_seen) : 'nunca entrou') },
      {
        name: 'Situação',
        sort: m => Number(m.disabled),
        cell: m =>
          h('span', { class: 'mark' }, h('span', { class: 'dot ' + (m.disabled ? '' : 'ok') }), m.disabled ? 'Desativada' : 'Ativa'),
      },
      manage && {
        name: '',
        cls: 'act',
        cell: m =>
          !isMe(m) &&
          menu(
            'Ações de ' + m.username,
            item('edit', 'Mudar papel', () => editRole(m)),
            !m.disabled && item('link', 'Gerar link de senha', () => newLink(m)),
            divider(),
            item('power', m.disabled ? 'Reativar' : 'Desativar', () => toggleOff(m), { danger: !m.disabled }),
          ),
      },
    ].filter(Boolean),
    none: empty(
      'Ninguém nesta organização ainda',
      'Quem você adicionar vê só as aplicações dela.',
      manage && btn('Adicionar pessoa', add, 'pri'),
    ),
  });
}

export { PAPERS, membersTable, rolePicker, showLink };
