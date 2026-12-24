/* Usuários e perfis. */
import { act, api } from '../core/api.js';
import { h } from '../core/dom.js';
import { render } from '../core/router.js';
import { S } from '../core/state.js';
import { ask, badge, copy, field, head, modal } from '../core/ui.js';

async function viewUsers() {
  const [us, clients] = await Promise.all([api('GET', '/api/users'), api('GET', '/api/clients')]);
  const clientSelect = (value, attrs) =>
    h(
      'select',
      attrs,
      h('option', { value: '' }, 'todas (equipe)'),
      clients.map(c => h('option', { value: c.id, selected: c.id === value }, 'só de ' + c.name)),
    );
  const create = () => {
    const n = h('input'),
      e = h('input', { type: 'email', placeholder: 'opcional; confirmado automaticamente' }),
      p = h('input', { type: 'password', autocomplete: 'new-password' }),
      r = h(
        'select',
        {},
        ['viewer', 'dev', 'admin'].map(x => h('option', {}, x)),
      ),
      c = clientSelect(null, {});
    modal(
      'Novo usuário',
      h(
        'div',
        {},
        field('Usuário', n),
        field('E-mail (para recuperar a senha e entrar com o Google)', e),
        field(
          'Senha (10+ caracteres, maiúscula, minúscula e número; deixe vazia se informar o e-mail: a pessoa define pelo link ou entra pelo Google)',
          p,
        ),
        field('Perfil', r),
        clients.length > 0 && field('Aplicações que pode ver', c),
        h(
          'p',
          { class: 'muted' },
          'viewer: só leitura · dev: publica, faz rollback, edita variáveis e bancos · admin: tudo, inclusive usuários e auditoria',
        ),
      ),
      async () => {
        const x = await act(
          () => api('POST', '/api/users', { username: n.value, email: e.value, password: p.value, role: r.value, client_id: c.value }),
          'Usuário criado',
        );
        if (!x) return false;
        render();
      },
      'Criar',
    );
  };
  const row = u => {
    const roleSel = h(
      'select',
      {
        'aria-label': 'Perfil de ' + u.username,
        style: 'width:auto',
        disabled: u.username === S.user.username,
        onchange: e => act(() => api('PATCH', '/api/users/' + u.username, { role: e.target.value }), 'Perfil alterado').then(render),
      },
      ['viewer', 'dev', 'admin'].map(x => h('option', { selected: x === u.role }, x)),
    );
    const scope = clientSelect(u.client_id, {
      'aria-label': 'Aplicações que ' + u.username + ' pode ver',
      style: 'width:auto',
      disabled: u.role === 'admin',
      onchange: e => act(() => api('PATCH', '/api/users/' + u.username, { client_id: e.target.value }), 'Acesso alterado').then(render),
    });
    const reset = h(
      'button',
      {
        class: 'btn sm',
        onclick: () => {
          const p = h('input', { type: 'password', autocomplete: 'new-password' });
          modal('Nova senha para ' + u.username, field('Senha', p), async () => {
            const x = await act(
              () => api('PATCH', '/api/users/' + u.username, { password: p.value }),
              'Senha alterada; sessões encerradas',
            );
            if (!x) return false;
          });
        },
      },
      'redefinir senha',
    );
    const toggle =
      u.username !== S.user.username &&
      h(
        'button',
        {
          class: 'btn sm ' + (u.disabled ? '' : 'dan'),
          onclick: () =>
            act(() => api('PATCH', '/api/users/' + u.username, { disabled: !u.disabled }), u.disabled ? 'Ativado' : 'Desativado').then(
              render,
            ),
        },
        u.disabled ? 'ativar' : 'desativar',
      );
    const more =
      u.username !== S.user.username &&
      h(
        'button',
        {
          class: 'btn sm',
          onclick: () =>
            modal(
              'Acesso de ' + u.username,
              h(
                'div',
                { class: 'row' },
                h(
                  'button',
                  {
                    class: 'btn',
                    onclick: async () => {
                      await act(() => api('POST', `/api/users/${u.username}/sessions/revoke`), 'Sessões encerradas');
                    },
                  },
                  'Encerrar sessões abertas',
                ),
                u.totp_enabled &&
                  h(
                    'button',
                    {
                      class: 'btn dan',
                      onclick: async () => {
                        if (
                          (await ask('Remover a verificação em duas etapas de ' + u.username + '? A pessoa terá de configurar de novo.')) &&
                          (await act(() => api('POST', `/api/users/${u.username}/2fa/reset`), '2FA redefinido'))
                        )
                          render();
                      },
                    },
                    'Redefinir 2FA',
                  ),
              ),
              null,
            ),
        },
        'Acesso',
      );
    const mail = h(
      'button',
      {
        class: 'btn sm',
        onclick: () => {
          const e = h('input', { type: 'email', value: u.email || '' });
          modal(
            'E-mail de ' + u.username,
            h(
              'div',
              {},
              field('E-mail (deixe vazio para remover)', e),
              h('p', { class: 'hint' }, 'Cadastrado por você, o e-mail já vale como confirmado.'),
            ),
            async () => {
              const x = await act(() => api('PATCH', '/api/users/' + u.username, { email: e.value }), 'E-mail salvo');
              if (!x) return false;
              render();
            },
          );
        },
      },
      'e-mail',
    );
    const link = h(
      'button',
      {
        class: 'btn sm',
        title: 'Gera um link de uso único para a pessoa criar uma nova senha',
        onclick: async () => {
          const r = await act(() => api('POST', `/api/users/${u.username}/reset-link`));
          if (!r) return;
          const inp = h('input', { readOnly: true, value: r.link });
          modal(
            'Link de redefinição de senha',
            h(
              'div',
              {},
              h(
                'p',
                {},
                'Entregue este link a ',
                h('b', {}, u.username),
                ' por um canal seguro. Vale por ',
                r.expires_minutes,
                ' minutos e funciona uma só vez; quem tem verificação em duas etapas ainda precisa do código.',
              ),
              inp,
              r.needs_base && h('p', { class: 'hint' }, 'Defina a URL pública em Configurações para o link sair completo.'),
              h(
                'div',
                { class: 'row', style: 'margin-top:8px' },
                h(
                  'button',
                  {
                    class: 'btn',
                    onclick: () => {
                      inp.select();
                      copy(r.link, 'Copiado');
                    },
                  },
                  'Copiar',
                ),
              ),
            ),
            null,
          );
        },
      },
      'link de senha',
    );
    return h(
      'tr',
      {},
      h('td', {}, u.username, u.email && h('div', { class: 'hint' }, u.email, ' ', u.email_verified ? '✓' : '(não confirmado)')),
      h('td', {}, roleSel),
      h('td', {}, scope),
      h(
        'td',
        {},
        u.disabled ? badge('failed', 'desativado') : badge('success', 'ativo'),
        ' ',
        u.totp_enabled ? badge('info', '2FA') : null,
        ' ',
        u.google ? badge('info', 'Google') : null,
      ),
      h('td', {}, reset, ' ', link, ' ', mail, ' ', toggle, ' ', more),
    );
  };
  const node = h(
    'div',
    {},
    head('Usuários e acesso', null, h('button', { class: 'btn pri', onclick: create }, '+ Novo usuário')),
    h(
      'div',
      { class: 'card' },
      h(
        'table',
        {},
        h(
          'thead',
          {},
          h(
            'tr',
            {},
            ['Usuário', 'Perfil', 'Aplicações', 'Situação', ''].map(x => h('th', {}, x)),
          ),
        ),
        h('tbody', {}, us.map(row)),
      ),
    ),
  );
  return { node };
}

export { viewUsers };
