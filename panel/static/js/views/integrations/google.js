/* Integrações, Login com o Google: credenciais do Google e quem pode criar conta sozinho. */
import { act, api } from '../../core/api.js';
import { credential } from '../../core/credential.js';
import { h } from '../../core/dom.js';
import { render } from '../../core/router.js';
import { badge, btn, copy, field, iconBtn, section, sel, toggle } from '../../core/ui.js';

const PROFILES = [
  ['viewer', 'Só leitura'],
  ['dev', 'Desenvolvedor: publica e edita'],
];
const putAccess = async (body, msg) => {
  if (await act(() => api('PUT', '/api/auth/settings', body), msg)) render();
};

function googleSection(g) {
  const [onRow, on] = toggle('Permitir entrar com o Google', 'A senha do Google nunca passa pelo painel.', g.enabled),
    [autoRow, auto] = toggle(
      'Criar contas sozinho',
      'Só para os domínios abaixo. Desligado, só entra quem já tem usuário com o mesmo e-mail confirmado ou um convite.',
      g.auto_create,
    );
  const cid = h('input', { value: g.client_id, placeholder: '1234567890-abc.apps.googleusercontent.com', autocomplete: 'off' }),
    domains = h('input', { value: g.domains, placeholder: 'suaempresa.com.br, outra.com.br' }),
    role = sel(PROFILES, g.role);
  const values = extra => ({
    google: { enabled: on.checked, client_id: cid.value, domains: domains.value, auto_create: auto.checked, role: role.value, ...extra },
  });
  return section(
    'Entrar com o Google',
    'Quem tem verificação em duas etapas no painel continua informando o código.',
    h('p', {}, badge(g.active ? 'success' : 'skipped', g.active ? 'ativo' : 'inativo')),
    onRow,
    field('ID do cliente OAuth', cid),
    h(
      'div',
      { class: 'mt4' },
      credential({
        name: 'Segredo do cliente',
        owner: 'login com Google',
        info: g.credential,
        placeholder: 'GOCSPX-…',
        saveLabel: 'Salvar segredo',
        onSave: secret => putAccess(values({ secret }), 'Segredo salvo'),
        onRemove: () => putAccess({ google: { clear_secret: true } }, 'Segredo removido e login com Google desligado'),
        removeText: 'Remover o segredo do cliente? O login com o Google é desligado na hora.',
      }),
    ),
    h(
      'div',
      { class: 'mt4' },
      h('label', {}, 'Endereço de retorno (cole no Google)'),
      g.redirect_uri
        ? h(
            'div',
            { class: 'row nw' },
            h('code', { class: 'grow' }, g.redirect_uri),
            iconBtn('copy', 'Copiar endereço', () => copy(g.redirect_uri)),
          )
        : h('p', { class: 'hint' }, 'Defina antes o endereço do painel em ', h('a', { href: '#/network/dominios' }, 'Rede, Domínios'), '.'),
    ),
    h(
      'details',
      { class: 'adv' },
      h('summary', {}, 'Como criar as credenciais no Google'),
      h(
        'ol',
        { class: 'hint' },
        [
          'Abra console.cloud.google.com e escolha (ou crie) um projeto.',
          'Em APIs e serviços, Tela de consentimento OAuth, use “Interno” para Google Workspace ou “Externo”.',
          'Em Credenciais, crie um ID do cliente OAuth do tipo Aplicativo da Web.',
          'Em “URIs de redirecionamento autorizados”, cole o endereço de retorno. O Google exige HTTPS, menos em localhost.',
          'Copie o ID e o segredo para os campos desta seção.',
        ].map(t => h('li', {}, t)),
      ),
    ),
    h('div', { class: 'mt5' }, autoRow),
    h(
      'div',
      { class: 'form' },
      field('Domínios permitidos', domains, '', 'Separe por vírgula.'),
      field('Perfil das contas criadas', role, '', 'Nunca administrador.'),
    ),
    h(
      'div',
      { class: 'mt4' },
      btn('Salvar Google', () => putAccess(values(), 'Google salvo'), 'pri'),
    ),
  );
}

export async function googleTab() {
  const st = await api('GET', '/api/auth/settings');
  return h('div', { class: 'sections' }, googleSection(st.google));
}
