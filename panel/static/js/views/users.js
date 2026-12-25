/* Usuários e perfis. */
import { act, api } from '../core/api.js';
import { h } from '../core/dom.js';
import { ROLE } from '../core/format.js';
import { icon } from '../core/icons.js';
import { linked } from '../core/places.js';
import { render } from '../core/router.js';
import { S } from '../core/state.js';
import { dataTable } from '../core/table.js';
import { ask, badge, btn, copy, divider, drawer, field, head, item, menu, modal, sel, toast } from '../core/ui.js';

const PROFILES = [
  ['viewer', 'Só leitura', 'Vê aplicações, pipelines e métricas. Não muda nada.'],
  ['dev', 'Desenvolvedor', 'Publica, volta versões, edita variáveis e bancos.'],
  ['admin', 'Administrador', 'Faz tudo, inclusive usuários, credenciais e auditoria.'],
];
const patch = (u, body, msg) => act(() => api('PATCH', '/api/users/' + u.username, body), msg);
const isMe = u => u.username === S.user.username;
const initials = n => n.slice(0, 2).toUpperCase();

/** Escolha do perfil com a explicação de cada um à vista */
function profilePicker(value, disabled) {
  const inputs = PROFILES.map(([id]) => h('input', { type: 'radio', name: 'perfil', value: id, checked: id === value, disabled }));
  const box = h(
    'div',
    { role: 'radiogroup', 'aria-label': 'Perfil' },
    PROFILES.map(([, name, text], i) =>
      h('label', { class: 'pick' }, inputs[i], h('span', {}, h('b', {}, name), h('span', { class: 'hint' }, text))),
    ),
  );
  return { box, value: () => inputs.find(i => i.checked).value };
}

const clientOptions = clients => [['', 'Todas (equipe)'], ...clients.map(c => [c.id, 'Só de ' + c.name])];

function newUser(clients) {
  const name = h('input', { autocomplete: 'off', placeholder: 'ana.souza' }),
    mail = h('input', { type: 'email', placeholder: 'ana@empresa.com.br', autocomplete: 'off' }),
    pass = h('input', { type: 'password', autocomplete: 'new-password' }),
    role = profilePicker('viewer'),
    client = sel(clientOptions(clients), '');
  drawer(
    'Novo usuário',
    null,
    h(
      'div',
      {},
      field('Usuário', name),
      field('E-mail', mail, '', 'Serve para recuperar a senha e entrar com o Google. Já entra como confirmado.'),
      field(
        'Senha',
        pass,
        '',
        '10 ou mais caracteres, com maiúscula, minúscula e número. Com e-mail, pode ficar vazia: a pessoa cria a dela pelo link.',
      ),
      h('div', { class: 'fld' }, h('label', {}, 'Perfil'), role.box),
      clients.length > 0 && field('Aplicações que pode ver', client, '', 'Quem é de um cliente só vê as aplicações dele.'),
    ),
    {
      okLabel: 'Criar usuário',
      onOk: async () => {
        if (!name.value.trim()) {
          toast('Informe o nome de usuário', true);
          name.focus();
          return false;
        }
        const body = { username: name.value, email: mail.value, password: pass.value, role: role.value(), client_id: client.value };
        if (!(await act(() => api('POST', '/api/users', body), 'Usuário criado'))) return false;
        render();
      },
    },
  );
}

function editUser(u, clients) {
  const mail = h('input', { type: 'email', value: u.email || '', autocomplete: 'off' }),
    role = profilePicker(u.role, isMe(u)),
    client = sel(clientOptions(clients), u.client_id || '', u.role === 'admin');
  drawer(
    u.username,
    isMe(u) ? 'Esta é a sua conta: outro administrador precisa mudar o perfil.' : null,
    h(
      'div',
      {},
      field('E-mail', mail, '', 'Cadastrado por você, já vale como confirmado. Vazio remove.'),
      h('div', { class: 'fld' }, h('label', {}, 'Perfil'), role.box),
      clients.length > 0 && field('Aplicações que pode ver', client, '', u.role === 'admin' ? 'Administradores veem todas.' : null),
    ),
    {
      okLabel: 'Salvar alterações',
      onOk: async () => {
        const body = {};
        if (mail.value.trim() !== (u.email || '')) body.email = mail.value;
        if (role.value() !== u.role) body.role = role.value();
        if (String(client.value) !== String(u.client_id || '') && role.value() !== 'admin') body.client_id = client.value;
        if (!Object.keys(body).length) return true;
        if (
          body.role === 'admin' &&
          !(await ask(
            `Tornar ${u.username} administrador? Essa pessoa passa a poder mudar tudo, inclusive a sua conta.`,
            'Tornar administrador',
          ))
        )
          return false;
        if (!(await patch(u, body, 'Alterações salvas'))) return false;
        render();
      },
    },
  );
}

async function resetLink(u) {
  const r = await act(() => api('POST', `/api/users/${u.username}/reset-link`));
  if (!r) return;
  modal(
    'Link para criar a senha',
    h(
      'div',
      {},
      h('p', {}, 'Entregue a ', h('b', {}, u.username), ` por um canal seguro. Vale ${r.expires_minutes} minutos e funciona uma vez.`),
      h('div', { class: 'keybox small' }, r.link),
      h(
        'div',
        { class: 'mt3' },
        btn('Copiar link', () => copy(r.link, 'Link copiado'), '', { icon: 'copy' }),
      ),
      r.needs_base &&
        h('p', { class: 'hint mt3' }, linked('Defina o endereço do painel em Configurações, Avisos, para o link sair completo.')),
    ),
    null,
  );
}

function setPassword(u) {
  const p = h('input', { type: 'password', autocomplete: 'new-password' });
  modal(
    'Nova senha para ' + u.username,
    h('div', {}, h('p', { class: 'muted' }, 'As sessões abertas desta pessoa são encerradas.'), field('Senha', p)),
    async () => !!(await patch(u, { password: p.value }, 'Senha alterada; sessões encerradas')),
    'Trocar senha',
  );
}

const revoke = async u => {
  if (await ask(`Encerrar todas as sessões de ${u.username}? A pessoa precisa entrar de novo.`))
    act(() => api('POST', `/api/users/${u.username}/sessions/revoke`), 'Sessões encerradas');
};

const reset2fa = async u => {
  if (
    (await ask(`Redefinir a verificação em duas etapas de ${u.username}? A pessoa terá de configurar de novo.`)) &&
    (await act(() => api('POST', `/api/users/${u.username}/2fa/reset`), 'Duas etapas redefinidas'))
  )
    render();
};

const toggleUser = async u => {
  if (!u.disabled && !(await ask(`Desativar ${u.username}? A pessoa sai na hora e não entra mais até você reativar.`))) return;
  if (await patch(u, { disabled: !u.disabled }, u.disabled ? 'Usuário reativado' : 'Usuário desativado')) render();
};

const userMenu = (u, clients) =>
  menu(
    'Ações de ' + u.username,
    item('edit', 'Editar perfil e acesso', () => editUser(u, clients)),
    divider(),
    item('link', 'Gerar link de senha', () => resetLink(u)),
    item('key', 'Definir nova senha', () => setPassword(u)),
    !isMe(u) && item('logout', 'Encerrar sessões', () => revoke(u)),
    !isMe(u) && !!u.totp_enabled && item('shield', 'Redefinir duas etapas', () => reset2fa(u), { danger: true }),
    !isMe(u) && divider(),
    !isMe(u) && item('power', u.disabled ? 'Reativar' : 'Desativar', () => toggleUser(u), { danger: !u.disabled }),
  );

async function viewUsers() {
  const [users, clients] = await Promise.all([api('GET', '/api/users'), api('GET', '/api/clients')]);
  const clientName = id => (clients.find(c => c.id === id) || {}).name || 'cliente';
  const node = h(
    'div',
    {},
    head(
      'Usuários',
      'Quem entra no painel e o que cada pessoa pode fazer',
      h('a', { class: 'btn', href: '#/access' }, 'Formas de login'),
      btn('Novo usuário', () => newUser(clients), 'pri'),
    ),
    dataTable({
      key: 'users',
      rows: users,
      order: [0, 'asc'],
      search: u => [u.username, u.email, ROLE[u.role], u.client_id && clientName(u.client_id)].join(' '),
      placeholder: 'Buscar por nome ou e-mail',
      filters: [
        { id: 'role', label: 'Todos os perfis', options: PROFILES.map(p => [p[0], p[1]]), test: (u, v) => u.role === v },
        {
          id: 'status',
          label: 'Todas as situações',
          options: [
            ['on', 'Ativos'],
            ['off', 'Desativados'],
            ['no2fa', 'Sem duas etapas'],
          ],
          test: (u, v) => (v === 'on' ? !u.disabled : v === 'off' ? u.disabled : !u.totp_enabled),
        },
      ],
      rowCls: u => (u.disabled ? 'dim' : null),
      columns: [
        {
          name: 'Usuário',
          sort: u => u.username,
          cell: u =>
            h(
              'div',
              { class: 'row nw' },
              h('span', { class: 'av', 'aria-hidden': 'true' }, initials(u.username)),
              h(
                'div',
                { class: 'grow' },
                h('button', { type: 'button', class: 'linkish', onclick: () => editUser(u, clients) }, h('b', {}, u.username)),
                isMe(u) && h('span', { class: 'hint' }, ' (você)'),
                u.email && h('div', { class: 'hint' }, u.email, !u.email_verified && ' (não confirmado)'),
              ),
            ),
        },
        {
          name: 'Perfil',
          sort: u => ROLE[u.role],
          cell: u => badge(u.role === 'admin' ? 'admin' : u.role === 'dev' ? 'info' : 'skipped', ROLE[u.role]),
        },
        {
          name: 'Aplicações',
          sort: u => (u.client_id ? clientName(u.client_id) : ''),
          cell: u => (u.client_id ? 'Só de ' + clientName(u.client_id) : h('span', { class: 'muted' }, 'Todas')),
        },
        {
          name: 'Segurança',
          cell: u =>
            h(
              'div',
              { class: 'row' },
              u.totp_enabled ? badge('success', [icon('shield'), 'duas etapas']) : h('span', { class: 'faint' }, 'só senha'),
              !!u.google && badge('skipped', 'Google'),
            ),
        },
        {
          name: 'Situação',
          sort: u => Number(u.disabled),
          cell: u =>
            h('span', { class: 'mark' }, h('span', { class: 'dot ' + (u.disabled ? '' : 'ok') }), u.disabled ? 'Desativado' : 'Ativo'),
        },
        { name: '', cls: 'act', cell: u => userMenu(u, clients) },
      ],
    }),
  );
  return { node };
}

export { viewUsers };
