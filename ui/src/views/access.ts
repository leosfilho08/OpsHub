/* Acesso e login: captcha, Google, código por e-mail, convites e política de senhas. */
import { act, api } from '../core/api';
import { block, landOn } from '../core/blocks';
import { credential } from '../core/credential';
import { fill, h } from '../core/dom';
import { invalid } from '../core/form';
import { ROLE, count } from '../core/format';
import { render } from '../core/router';
import { EXTRA } from '../core/state';
import { dataTable } from '../core/table';
import {
  alertBox,
  ask,
  badge,
  btn,
  chk,
  empty,
  field,
  head,
  item,
  mark,
  menu,
  modal,
  section,
  sel,
  skeleton,
  toast,
  toggle,
} from '../core/ui';
import { googleRules } from './access/google';

EXTRA.loginCard = () => {
  const box = h('div', {}, skeleton(2));
  const paint = async () => {
    const p = await api('GET', '/api/me/profile'),
      em = h('input', { type: 'email', value: p.email, placeholder: 'voce@empresa.com.br', autocomplete: 'email' });
    fill(
      box,
      field('E-mail', em),
      h(
        'div',
        { class: 'row mt2' },
        p.email
          ? p.email_verified
            ? badge('success', 'confirmado')
            : badge('warning', 'aguardando confirmação')
          : badge('skipped', 'não cadastrado'),
        p.google_enabled && (p.google_linked ? badge('info', 'Google vinculado') : badge('skipped', 'Google não vinculado')),
      ),
      h(
        'div',
        { class: 'row mt3' },
        h(
          'button',
          {
            class: 'btn pri',
            onclick: () => {
              const pw = h('input', { type: 'password', autocomplete: 'current-password' });
              modal(
                'Salvar e-mail',
                h(
                  'div',
                  {},
                  field('Sua senha (para confirmar que é você)', pw),
                  h(
                    'p',
                    { class: 'hint' },
                    p.mail_ready
                      ? 'Enviaremos um link de confirmação para o novo e-mail.'
                      : 'O envio de e-mail ainda não está configurado; peça a um administrador para confirmar este endereço.',
                  ),
                ),
                async () => {
                  const r = await act(() => api('PUT', '/api/me/email', { email: em.value, password: pw.value }), 'E-mail salvo');
                  if (!r) return false;
                  if (r.sent) toast('Enviamos o link de confirmação');
                  paint();
                },
                'Salvar',
              );
            },
          },
          'Salvar e-mail',
        ),
        p.google_linked &&
          h(
            'button',
            {
              class: 'btn ghost dan',
              onclick: () => {
                const pw = h('input', { type: 'password', autocomplete: 'current-password' });
                modal(
                  'Desvincular o Google',
                  h(
                    'div',
                    {},
                    field('Sua senha', pw),
                    h(
                      'p',
                      { class: 'hint' },
                      'Depois disso, só o usuário e a senha entram. Você poderá vincular de novo entrando com o Google.',
                    ),
                  ),
                  async () => {
                    const r = await act(() => api('POST', '/api/me/google/unlink', { password: pw.value }), 'Google desvinculado');
                    if (!r) return false;
                    paint();
                  },
                  'Desvincular',
                );
              },
            },
            'Desvincular Google',
          ),
      ),
      p.google_enabled &&
        !p.google_linked &&
        h(
          'p',
          { class: 'hint mt3' },
          p.email_verified
            ? 'Na próxima vez, toque em “Entrar com o Google” na tela de login usando a conta com este mesmo e-mail: o vínculo é automático.'
            : 'Confirme o e-mail acima para poder vincular o Google.',
        ),
    );
  };
  paint().catch(e => fill(box, h('p', { class: 'muted' }, e.message)));
  return section('E-mail e Google', 'O e-mail confirmado serve para recuperar a senha e para entrar com o Google.', box);
};

const state = on => badge(on ? 'success' : 'skipped', on ? 'ativo' : 'desligado');

const PROFILES = [
  ['viewer', 'Só leitura'],
  ['dev', 'Desenvolvedor: publica e edita'],
];
const putAccess = async (body, msg) => {
  if (await act(() => api('PUT', '/api/auth/settings', body), msg)) render();
};

function captchaSection(c) {
  const mode = sel(
      [
        ['off', 'Desligado'],
        ['adaptive', 'Depois de algumas falhas (recomendado)'],
        ['always', 'Sempre'],
      ],
      c.mode,
    ),
    provider = sel(
      [
        ['builtin', 'Embutido: funciona sem internet e sem conta'],
        ['turnstile', 'Cloudflare Turnstile'],
        ['hcaptcha', 'hCaptcha'],
        ['recaptcha', 'Google reCAPTCHA v2'],
      ],
      c.provider,
    ),
    after = h('input', { type: 'number', min: 1, max: 4, value: c.after }),
    site = h('input', { value: c.site_key, placeholder: 'chave do site (pública)', autocomplete: 'off' });
  const values = (extra?) => ({
    captcha: { mode: mode.value, provider: provider.value, after: Number(after.value), site_key: site.value, ...extra },
  });
  const external = h(
    'div',
    { class: 'stack mt4' },
    field('Chave do site', site),
    credential({
      name: 'Chave secreta',
      owner: 'captcha',
      info: c.credential,
      placeholder: 'chave secreta do provedor',
      saveLabel: 'Salvar captcha',
      onSave: secret => putAccess(values({ secret }), 'Captcha salvo'),
      onRemove: () => putAccess({ captcha: { clear_secret: true } }, 'Chave removida. O captcha embutido voltou'),
      removeText: 'Remover a chave secreta? O login volta a usar o captcha embutido.',
    }),
    h('p', { class: 'hint' }, 'Se o provedor sair do ar, o login fica bloqueado. A saída é iniciar o painel com PANEL_CAPTCHA=off.'),
  );
  const save = h(
    'div',
    { class: 'mt4' },
    btn('Salvar captcha', () => putAccess(values(), 'Captcha salvo'), 'pri'),
  );
  const sync = () => {
    external.hidden = provider.value === 'builtin';
    save.hidden = !external.hidden && !c.has_secret; // sem chave salva, quem grava é o botão ao lado do campo da chave
  };
  provider.onchange = sync;
  sync();
  return block('captcha', 'Captcha no login', 'Confirma que não é um robô.', state(c.mode !== 'off' && !c.env_off), [
    h('p', { class: 'hint mb4' }, 'É pedido antes de conferir a senha. O bloqueio de 15 minutos após 5 falhas continua valendo.'),
    c.env_off &&
      h('div', { class: 'mb4' }, alertBox('warn', 'Desligado por PANEL_CAPTCHA=off', 'A variável de ambiente vence o que está aqui.')),
    h('div', { class: 'form' }, field('Quando exigir', mode), field('Após quantas falhas', after, '', 'De 1 a 4, no modo por falhas.')),
    field('Provedor', provider, 'mt4'),
    external,
    save,
  ]);
}

function resetSection(r) {
  const [row, on] = toggle(
    'Permitir “Esqueci minha senha” por e-mail',
    'Link de uso único, válido por 30 minutos. Trocar a senha encerra todas as sessões da pessoa.',
    r.enabled,
  );
  const tag = !r.enabled ? state(false) : badge(r.active ? 'success' : 'warning', r.active ? 'ativo' : 'incompleto');
  return block('recuperacao', 'Recuperação de senha', '“Esqueci minha senha”, por e-mail.', tag, [
    row,
    !r.active && [
      h('div', {}, mark(r.smtp_ready ? 'ok' : 'bad', 'Servidor de e-mail configurado')),
      h('div', {}, mark(r.public_url ? 'ok' : 'bad', 'Endereço do painel definido')),
      h(
        'p',
        { class: 'hint mt2' },
        'O e-mail fica em ',
        h('a', { href: '#/integrations/canais' }, 'Integrações, Canais de aviso'),
        ', e o endereço em ',
        h('a', { href: '#/network/dominios' }, 'Rede, Domínios'),
        '. Enquanto isso, gere um link de senha em ',
        h('a', { href: '#/users' }, 'Usuários'),
        '.',
      ),
    ],
    h(
      'div',
      { class: 'mt4' },
      btn('Salvar', () => putAccess({ reset: { enabled: on.checked } }, 'Salvo'), 'pri'),
    ),
    h('p', { class: 'hint mt4' }, 'Sem acesso ao painel? No servidor: ', h('code', {}, 'python -m panel reset-password USUARIO')),
  ]);
}

function otpSection(o) {
  const mode = sel(
    [
      ['off', 'Desligado'],
      ['google', 'Só em quem entra com o Google'],
      ['all', 'Em todo login'],
    ],
    o.mode,
  );
  return block('codigo', 'Código por e-mail', 'Uma segunda etapa, sem instalar aplicativo.', state(o.mode !== 'off'), [
    h(
      'p',
      { class: 'hint mb4' },
      'Depois da senha, a pessoa digita um código de 6 dígitos enviado ao e-mail confirmado. Quem usa aplicativo autenticador não recebe.',
    ),
    !o.smtp_ready &&
      h(
        'p',
        {},
        mark('bad', 'Falta configurar o servidor de e-mail em ', h('a', { href: '#/integrations/canais' }, 'Integrações, Canais de aviso')),
      ),
    field('Quando exigir', mode, '', 'Ao salvar, o painel envia um e-mail de teste. Se o e-mail falhar depois, o login é negado.'),
    h(
      'div',
      { class: 'mt4' },
      btn('Salvar', () => putAccess({ email_otp: { mode: mode.value } }, 'Salvo'), 'pri'),
    ),
    h('p', { class: 'hint mt4' }, 'Preso fora por falha no e-mail? No servidor: ', h('code', {}, 'python -m panel email-otp off')),
  ]);
}

function newInvite(clients) {
  const mail = h('input', { type: 'email', placeholder: 'pessoa@gmail.com', autocomplete: 'off' }),
    role = sel(PROFILES, 'viewer'),
    note = h('input', { placeholder: 'opcional', maxlength: 80 }),
    client = sel([['', 'Equipe da plataforma'], ...clients.map(c => [c.id, c.name])], ''),
    [sendRow, send] = chk('Enviar o convite por e-mail', false);
  modal(
    'Convidar pessoa',
    h(
      'div',
      {},
      h('p', { class: 'muted' }, 'O primeiro login com esta conta Google cria o usuário com o perfil escolhido.'),
      field('E-mail da conta Google', mail),
      field('Perfil', role),
      clients.length > 0 && field('Organização', client),
      field('Quem é', note),
      sendRow,
    ),
    async () => {
      if (!mail.value.trim()) {
        return invalid(mail, 'Informe o e-mail');
      }
      const body = { email: mail.value, role: role.value, note: note.value, send: send.checked, client_id: client.value };
      if (!(await act(() => api('POST', '/api/access/invites', body), 'Convite criado'))) return false;
      render();
    },
    'Convidar',
  );
}

function invitesTable(invites, clients, googleOn) {
  const clientName = id => (clients.find(c => c.id === id) || {}).name;
  const remove = async i => {
    if (!(await ask('Remover o convite de ' + i.email + '?'))) return;
    if (await act(() => api('POST', '/api/access/invites/remove', { email: i.email }), 'Convite removido')) render();
  };
  const waiting = invites.filter(i => !i.used_at).length;
  return block(
    'convites',
    'Convites',
    'Quem pode entrar com o Google mesmo sem ter usuário.',
    waiting > 0 && badge('warning', count(waiting, 'pendente', 'pendentes')),
    [
      !googleOn && h('p', { class: 'hint' }, 'O login com o Google está inativo. Os convites passam a valer quando ele for ativado.'),
      dataTable({
        key: 'invites',
        rows: invites,
        search: i => i.email + ' ' + (i.note || ''),
        placeholder: 'Buscar convite',
        actions: invites.length > 0 && btn('Convidar', () => newInvite(clients), 'sm'),
        columns: [
          { name: 'E-mail', sort: i => i.email, cell: i => [h('b', {}, i.email), i.note && h('div', { class: 'hint' }, i.note)] },
          {
            name: 'Perfil',
            sort: i => i.role,
            cell: i => [ROLE[i.role] || i.role, i.client_id && h('div', { class: 'hint' }, clientName(i.client_id))],
          },
          {
            name: 'Situação',
            sort: i => i.used_at || 0,
            cell: i =>
              i.used_at
                ? badge('success', 'usado ' + new Date(i.used_at * 1000).toLocaleDateString('pt-BR'))
                : badge('warning', 'pendente'),
          },
          {
            name: '',
            cls: 'act',
            cell: i =>
              menu(
                'Ações do convite de ' + i.email,
                item('trash', 'Remover convite', () => remove(i), { danger: true }),
              ),
          },
        ],
        none: empty(
          'Nenhum convite ainda',
          'Convide quem ainda não tem usuário.',
          btn('Convidar', () => newInvite(clients), 'pri'),
        ),
      }),
    ],
  );
}

async function passwordRules() {
  const p = await api('GET', '/api/security/password-policy');
  const len = h('input', { type: 'number', min: 8, max: 64, value: p.min_length });
  const [symRow, sym] = toggle('Exigir um símbolo', '! @ # - _', p.require_symbol),
    [comRow, com] = toggle('Bloquear senhas comuns', '123456, senha123 e caracteres repetidos demais.', p.block_common),
    [usrRow, usr] = toggle('Recusar senha com o nome do usuário', null, p.block_username);
  const save = async () => {
    const body = { min_length: Number(len.value), require_symbol: sym.checked, block_common: com.checked, block_username: usr.checked };
    if (await act(() => api('POST', '/api/security/password-policy', body), 'Política salva')) render();
  };
  return block('senhas', 'Política de senhas', 'O que uma senha nova precisa ter.', badge('info', `${p.min_length} ou mais caracteres`), [
    field('Tamanho mínimo', len, '', 'De 8 a 64 caracteres. Maiúscula, minúscula e número são sempre exigidos.'),
    symRow,
    comRow,
    usrRow,
    btn('Salvar política', save, 'pri'),
  ]);
}

async function twoStepRules() {
  const p = await api('GET', '/api/security/policy');
  const [row, on] = toggle(
    'Exigir duas etapas dos administradores',
    'Quem ainda não ativou só vê a tela de configuração ao entrar.',
    p.require_2fa,
  );
  const save = async () => {
    if (await act(() => api('PUT', '/api/security/policy', { require_2fa: on.checked }), 'Política salva')) render();
  };
  return block('politica', 'Duas etapas e sessões', 'Aplicativo autenticador obrigatório e tempo de sessão.', state(p.require_2fa), [
    row,
    h(
      'div',
      { class: 'kv mt4' },
      h('div', {}, 'Sessão sem uso'),
      h('div', {}, `encerra em ${p.idle_minutes} min, e em ${p.session_hours} h no máximo`),
      h('div', {}, 'Proxy confiável'),
      h('div', {}, p.trusted_proxies || 'nenhum'),
      h('div', {}, 'TLS direto'),
      h('div', {}, p.tls ? 'sim' : 'não'),
    ),
    h('div', { class: 'mt4' }, btn('Salvar', save, 'pri')),
  ]);
}

EXTRA.views.access = async parts => {
  const [st, inv, clients, passwords, twoSteps] = await Promise.all([
    api('GET', '/api/auth/settings'),
    api('GET', '/api/access/invites').catch(() => ({ invites: [] })),
    api('GET', '/api/clients').catch(() => []),
    passwordRules(),
    twoStepRules(),
  ]);
  const node = h(
    'div',
    {},
    head('Acesso e login', 'Todas as regras para entrar no painel'),
    passwords,
    twoSteps,
    googleRules(st.google),
    invitesTable(inv.invites || [], clients, st.google.active),
    otpSection(st.email_otp || { mode: 'off', smtp_ready: false }),
    captchaSection(st.captcha),
    resetSection(st.reset),
  );
  landOn(node, parts[1]);
  return { node };
};
