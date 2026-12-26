/* Usuários e perfis. */
import { act, api } from '../core/api.js';
import { h } from '../core/dom.js';
import { invalid, named } from '../core/form.js';
import { ROLE } from '../core/format.js';
import { icon } from '../core/icons.js';
import { render } from '../core/router.js';
import { S } from '../core/state.js';
import { dataTable } from '../core/table.js';
import { ask, badge, btn, divider, drawer, field, head, item, menu, modal, sel } from '../core/ui.js';
import { PAPERS, rolePicker, showLink } from './org/members.js';

const PROFILES = [
  ['viewer', 'Só leitura', 'Vê aplicações, pipelines e métricas. Não muda nada.'],
  ['dev', 'Desenvolvedor', 'Publica, volta versões, edita variáveis e bancos.'],
  ['admin', 'Administrador', 'Faz tudo, inclusive usuários, credenciais e auditoria.'],
];
const patch = (u, body, msg) => act(() => api('PATCH', '/api/users/' + u.username, body), msg);
const paperOf = u => (u.org_admin ? 'manager' : u.role);
const roleName = u => (u.org_admin ? 'Responsável' : ROLE[u.role]);
const isMe = u => u.username === S.user.username;
const initials = n => n.slice(0, 2).toUpperCase();

const orgOptions = orgs => [['', 'Equipe da plataforma'], ...orgs.map(c => [c.id, c.name])];

/** Organização e perfil juntos: dentro de uma organização os papéis são outros. Devolve o corpo para a API. */
function accessFields(orgs, u, locked) {
  const org = sel(orgOptions(orgs), (u && u.client_id) || '', locked),
    slot = h('div');
  let picker;
  const draw = value => {
    const options = org.value ? PAPERS : PROFILES;
    picker = rolePicker(options, options.some(o => o[0] === value) ? value : 'viewer', { label: 'Perfil', disabled: locked });
    slot.replaceChildren(picker.box);
  };
  org.onchange = () => draw(picker.value());
  draw(u ? paperOf(u) : 'viewer');
  return {
    nodes: [
      orgs.length > 0 && field('Organização', org, '', 'Quem é de uma organização vê só as aplicações dela.'),
      h('div', { class: 'fld' }, h('label', {}, 'Perfil'), slot),
    ],
    value: () => ({
      role: picker.value() === 'manager' ? 'dev' : picker.value(),
      org_admin: picker.value() === 'manager',
      client_id: org.value ? Number(org.value) : null,
    }),
  };
}

function newUser(orgs) {
  const name = h('input', { autocomplete: 'off', placeholder: 'ana.souza' }),
    mail = h('input', { type: 'email', placeholder: 'ana@empresa.com.br', autocomplete: 'off' }),
    pass = h('input', { type: 'password', autocomplete: 'new-password' }),
    access = accessFields(orgs);
  named({ username: name, email: mail, password: pass });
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
      access.nodes,
    ),
    {
      okLabel: 'Criar usuário',
      onOk: async () => {
        if (!name.value.trim()) {
          return invalid(name, 'Informe o nome de usuário');
        }
        const body = { username: name.value, email: mail.value, password: pass.value, ...access.value() };
        if (!(await act(() => api('POST', '/api/users', body), 'Usuário criado'))) return false;
        render();
      },
    },
  );
}

function editUser(u, orgs) {
  const mail = h('input', { type: 'email', value: u.email || '', autocomplete: 'off' }),
    access = accessFields(orgs, u, isMe(u));
  named({ email: mail });
  drawer(
    u.username,
    isMe(u) ? 'Esta é a sua conta: outro administrador precisa mudar o perfil.' : null,
    h('div', {}, field('E-mail', mail, '', 'Cadastrado por você, já vale como confirmado. Vazio remove.'), access.nodes),
    {
      okLabel: 'Salvar alterações',
      onOk: async () => {
        const body = {},
          want = access.value();
        if (mail.value.trim() !== (u.email || '')) body.email = mail.value;
        if (want.role !== u.role) body.role = want.role;
        if (want.client_id !== (u.client_id || null)) body.client_id = want.client_id;
        if (want.org_admin !== !!u.org_admin) body.org_admin = want.org_admin;
        if (!Object.keys(body).length) return true;
        if (
          body.role === 'admin' &&
          !(await ask(`Tornar ${u.username} administrador? Essa pessoa passa a poder mudar tudo, inclusive a sua conta.`, {
            ok: 'Tornar administrador',
          }))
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
  showLink(u.username, r);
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

const userMenu = (u, orgs) =>
  menu(
    'Ações de ' + u.username,
    item('edit', 'Editar perfil e acesso', () => editUser(u, orgs)),
    divider(),
    item('link', 'Gerar link de senha', () => resetLink(u)),
    item('key', 'Definir nova senha', () => setPassword(u)),
    !isMe(u) && item('logout', 'Encerrar sessões', () => revoke(u)),
    !isMe(u) && !!u.totp_enabled && item('shield', 'Redefinir duas etapas', () => reset2fa(u), { danger: true }),
    !isMe(u) && divider(),
    !isMe(u) && item('power', u.disabled ? 'Reativar' : 'Desativar', () => toggleUser(u), { danger: !u.disabled }),
  );

async function viewUsers() {
  const [users, orgs] = await Promise.all([api('GET', '/api/users'), api('GET', '/api/clients')]);
  const orgName = id => (orgs.find(c => c.id === id) || {}).name || 'organização';
  const node = h(
    'div',
    {},
    head(
      'Usuários',
      'Quem entra no painel e o que cada pessoa pode fazer',
      btn('Novo usuário', () => newUser(orgs), 'pri'),
    ),
    dataTable({
      key: 'users',
      rows: users,
      order: [0, 'asc'],
      search: u => [u.username, u.email, roleName(u), u.client_id && orgName(u.client_id)].join(' '),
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
                h('button', { type: 'button', class: 'linkish', onclick: () => editUser(u, orgs) }, h('b', {}, u.username)),
                isMe(u) && h('span', { class: 'hint' }, ' (você)'),
                u.email && h('div', { class: 'hint' }, u.email, !u.email_verified && ' (não confirmado)'),
              ),
            ),
        },
        {
          name: 'Perfil',
          sort: roleName,
          cell: u => badge(u.role === 'admin' ? 'admin' : u.role === 'dev' ? 'info' : 'skipped', roleName(u)),
        },
        {
          name: 'Organização',
          sort: u => (u.client_id ? orgName(u.client_id) : ''),
          cell: u => (u.client_id ? orgName(u.client_id) : h('span', { class: 'muted' }, 'Equipe da plataforma')),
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
        { name: '', cls: 'act', cell: u => userMenu(u, orgs) },
      ],
    }),
  );
  return { node };
}

export { viewUsers };
