/* Acesso e login: captcha, Google, código por e-mail, convites e política de senhas. */
import { act, api } from '../core/api.js';
import { fill, h } from '../core/dom.js';
import { IC } from '../core/icons.js';
import { EXTRA, can } from '../core/state.js';
import { ask, badge, btn, copy, field, head, modal, toast } from '../core/ui.js';

IC['#/access'] = 'M15 7a4 4 0 1 1-3.4 6.1L4 20.7V22H2v-2l8.6-8.6A4 4 0 0 1 15 7z M16 9h.01';

EXTRA.loginCard = () => {
  const box = h('div', { class: 'card' }, h('h2', {}, 'E-mail e login com Google'), h('p', { class: 'muted' }, 'Carregando…'));
  const paint = async () => {
    const p = await api('GET', '/api/me/profile'),
      em = h('input', { type: 'email', value: p.email, placeholder: 'voce@empresa.com.br', autocomplete: 'email' });
    fill(
      box,
      h('h2', {}, 'E-mail e login com Google'),
      h('p', { class: 'muted' }, 'O e-mail confirmado serve para recuperar a senha e para entrar com o Google.'),
      field('E-mail', em),
      h(
        'div',
        { class: 'row', style: 'margin-top:8px' },
        p.email
          ? p.email_verified
            ? badge('success', 'confirmado')
            : badge('warning', 'aguardando confirmação')
          : badge('skipped', 'não cadastrado'),
        p.google_enabled && (p.google_linked ? badge('info', 'Google vinculado') : badge('skipped', 'Google não vinculado')),
      ),
      h(
        'div',
        { class: 'row', style: 'margin-top:10px' },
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
              class: 'btn dan',
              onclick: () => {
                const pw = h('input', { type: 'password' });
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
          { class: 'hint', style: 'margin-top:10px' },
          p.email_verified
            ? 'Na próxima vez, toque em “Entrar com o Google” na tela de login usando a conta com este mesmo e-mail: o vínculo é automático.'
            : 'Confirme o e-mail acima para poder vincular o Google.',
        ),
    );
  };
  paint().catch(e => fill(box, h('h2', {}, 'E-mail e login com Google'), h('p', { class: 'muted' }, e.message)));
  return box;
};

EXTRA.views.access = async () => {
  const st = await api('GET', '/api/auth/settings'),
    c = st.captcha,
    g = st.google,
    r = st.reset,
    eo = st.email_otp || { mode: 'off', smtp_ready: false };
  const [inv, clients] = await Promise.all([
    api('GET', '/api/access/invites').catch(() => ({ invites: [] })),
    api('GET', '/api/clients').catch(() => []),
  ]);
  const clientName = id => (clients.find(c => c.id === id) || {}).name;
  const sw = (checked, title, hint) => {
    const i = h('input', { type: 'checkbox', checked });
    return [
      i,
      h(
        'label',
        { class: 'switch' },
        i,
        h('span', { class: 'sw' }),
        h('span', {}, h('b', {}, title), hint && h('span', { class: 'hint', style: 'display:block' }, hint)),
      ),
    ];
  };

  // captcha
  const mode = h(
    'select',
    {},
    [
      ['off', 'Desligado'],
      ['adaptive', 'Adaptativo — só depois de algumas falhas (recomendado)'],
      ['always', 'Sempre'],
    ].map(([v, l]) => h('option', { value: v, selected: v === c.mode }, l)),
  );
  const prov = h(
    'select',
    {},
    [
      ['builtin', 'Embutido (funciona offline, sem conta em terceiros)'],
      ['turnstile', 'Cloudflare Turnstile'],
      ['hcaptcha', 'hCaptcha'],
      ['recaptcha', 'Google reCAPTCHA v2 (caixa de seleção)'],
    ].map(([v, l]) => h('option', { value: v, selected: v === c.provider }, l)),
  );
  const after = h('input', { type: 'number', min: 1, max: 4, value: c.after }),
    site = h('input', { value: c.site_key, placeholder: 'chave do site (pública)', autocomplete: 'off' }),
    sec = h('input', {
      type: 'password',
      placeholder: c.has_secret ? '•••••• (definida; deixe vazio para manter)' : 'chave secreta',
      autocomplete: 'new-password',
    });
  const ext = h('div', { class: 'form' }, field('Chave do site', site), field('Chave secreta', sec));
  const syncProv = () => {
    ext.style.display = prov.value === 'builtin' ? 'none' : '';
  };
  prov.onchange = syncProv;
  syncProv();
  const capCard = h(
    'div',
    { class: 'card' },
    h('h2', {}, 'Captcha no login'),
    h(
      'p',
      { class: 'muted' },
      'Confirma que quem tenta entrar (ou pedir recuperação de senha) não é um robô. Vem ANTES da conferência da senha. O bloqueio por tentativas (5 falhas → 15 minutos) continua valendo.',
    ),
    c.env_off &&
      h(
        'p',
        { class: 'hint' },
        badge('warning', 'PANEL_CAPTCHA=off'),
        ' O captcha está desligado por variável de ambiente (saída de emergência).',
      ),
    h(
      'div',
      { class: 'form' },
      field('Quando exigir', mode),
      field('Após quantas falhas (modo adaptativo)', after),
      field('Provedor', prov),
    ),
    ext,
    h(
      'p',
      { class: 'hint' },
      'O captcha embutido é uma imagem distorcida gerada aqui mesmo: barra robôs simples. Para proteção contra robôs avançados use Turnstile, hCaptcha ou reCAPTCHA (precisam de internet e de chaves gratuitas do provedor). Se o provedor externo sair do ar o login fica bloqueado: nesse caso inicie o painel com PANEL_CAPTCHA=off.',
    ),
    h(
      'button',
      {
        class: 'btn pri',
        style: 'margin-top:8px',
        onclick: async () => {
          const b = { mode: mode.value, provider: prov.value, after: Number(after.value), site_key: site.value };
          if (sec.value) b.secret = sec.value;
          if (await act(() => api('PUT', '/api/auth/settings', { captcha: b }), 'Captcha salvo')) go('#/access');
        },
      },
      'Salvar captcha',
    ),
  );

  // Google
  const [enI, enL] = sw(g.enabled, 'Permitir entrar com o Google'),
    [auI, auL] = sw(
      g.auto_create,
      'Criar contas automaticamente para quem usar o Google',
      'Só para os domínios permitidos abaixo. Sem isto, só entra quem já tem usuário com o mesmo e-mail confirmado.',
    );
  const cid = h('input', { value: g.client_id, placeholder: '1234567890-abc.apps.googleusercontent.com', autocomplete: 'off' }),
    gsec = h('input', {
      type: 'password',
      placeholder: g.has_secret ? '•••••• (definido; deixe vazio para manter)' : 'segredo do cliente',
      autocomplete: 'new-password',
    });
  const doms = h('input', { value: g.domains, placeholder: 'suaempresa.com.br, outra.com.br' }),
    role = h(
      'select',
      { 'aria-label': 'Perfil de quem entra' },
      ['viewer', 'dev'].map(v =>
        h('option', { value: v, selected: v === g.role }, v === 'viewer' ? 'viewer (só leitura)' : 'dev (publica e edita)'),
      ),
    );
  const gCard = h(
    'div',
    { class: 'card' },
    h('h2', {}, 'Entrar com o Google'),
    g.active ? badge('success', 'ativo') : badge('skipped', 'inativo'),
    h(
      'p',
      { class: 'muted' },
      'Login por OpenID Connect (código + PKCE). A senha do Google nunca passa pelo painel. Se a pessoa tiver verificação em duas etapas no painel, o código continua sendo pedido.',
    ),
    enL,
    h(
      'div',
      { class: 'form' },
      field('ID do cliente OAuth', cid),
      field('Segredo do cliente', gsec),
      field('Domínios permitidos (opcional; separe por vírgula)', doms),
    ),
    auL,
    h('div', { class: 'form' }, field('Perfil das contas criadas', role)),
    h(
      'p',
      { class: 'hint' },
      'Contas criadas pelo Google nunca são administradoras. Em domínio próprio só vale conta Google Workspace desse domínio.',
    ),
    h('label', {}, 'URI de redirecionamento (cole no Google)'),
    h(
      'div',
      { class: 'row', style: 'flex-wrap:nowrap' },
      h('input', {
        readOnly: true,
        'aria-label': 'Endereço de retorno para cadastrar no Google',
        value: g.redirect_uri || '(defina a URL pública em Configurações → Notificações)',
        style: 'flex:1',
      }),
      g.redirect_uri && h('button', { class: 'btn sm', onclick: () => copy(g.redirect_uri) }, 'Copiar'),
    ),
    h(
      'details',
      { style: 'margin-top:10px' },
      h('summary', {}, 'Como criar as credenciais no Google'),
      h(
        'ol',
        { class: 'hint', style: 'line-height:1.7' },
        [
          'Abra console.cloud.google.com, escolha (ou crie) um projeto.',
          'APIs e serviços → Tela de consentimento OAuth: tipo “Interno” se for Google Workspace da escola, ou “Externo”.',
          'Credenciais → Criar credenciais → ID do cliente OAuth → Aplicativo da Web.',
          'Em “URIs de redirecionamento autorizados” cole a URI acima (o Google exige HTTPS, exceto em localhost).',
          'Copie o ID do cliente e o segredo para os campos acima e salve.',
        ].map(t => h('li', {}, t)),
      ),
    ),
    h(
      'button',
      {
        class: 'btn pri',
        style: 'margin-top:10px',
        onclick: async () => {
          const b = { enabled: enI.checked, client_id: cid.value, domains: doms.value, auto_create: auI.checked, role: role.value };
          if (gsec.value) b.secret = gsec.value;
          if (await act(() => api('PUT', '/api/auth/settings', { google: b }), 'Google salvo')) go('#/access');
        },
      },
      'Salvar Google',
    ),
  );

  // recuperação
  const [rsI, rsL] = sw(r.enabled, 'Permitir “Esqueci minha senha” por e-mail');
  const rCard = h(
    'div',
    { class: 'card' },
    h('h2', {}, 'Recuperação de senha'),
    r.active ? badge('success', 'funcionando') : badge('warning', 'incompleta'),
    h(
      'p',
      { class: 'muted' },
      'Envia um link de uso único (30 minutos) para o e-mail confirmado da conta. Quem tem verificação em duas etapas precisa também do código. Todas as sessões são encerradas ao trocar a senha.',
    ),
    h(
      'ul',
      { class: 'hint', style: 'list-style:none;padding:0' },
      [
        [r.smtp_ready, 'Servidor de e-mail (SMTP) configurado'],
        [!!r.public_url, 'URL pública definida' + (r.public_url ? ': ' + r.public_url : '')],
      ].map(([ok, t]) => h('li', {}, (ok ? '✓ ' : '✕ ') + t)),
    ),
    (!r.smtp_ready || !r.public_url) &&
      h(
        'p',
        { class: 'hint' },
        'Configure em Configurações → Plataforma → Notificações (SMTP e URL pública). Enquanto isso, use “link de senha” em Usuários para gerar um link e entregá-lo pessoalmente.',
      ),
    rsL,
    h(
      'button',
      {
        class: 'btn pri',
        style: 'margin-top:6px',
        onclick: async () => {
          if (await act(() => api('PUT', '/api/auth/settings', { reset: { enabled: rsI.checked } }), 'Salvo')) go('#/access');
        },
      },
      'Salvar',
    ),
    h(
      'p',
      { class: 'hint', style: 'margin-top:12px' },
      'Sem acesso ao painel? No servidor: ',
      h('code', {}, 'python -m panel reset-password USUARIO'),
    ),
  );

  // código por e-mail
  const otpSel = h(
    'select',
    {},
    [
      ['off', 'Desligado'],
      ['google', 'Só em quem entra com o Google'],
      ['all', 'Em todo login (senha e Google)'],
    ].map(([v, l]) => h('option', { value: v, selected: v === eo.mode }, l)),
  );
  const otpCard = h(
    'div',
    { class: 'card' },
    h('h2', {}, 'Verificação por e-mail (código)'),
    eo.mode !== 'off' ? badge('success', 'ativa') : badge('skipped', 'desligada'),
    h(
      'p',
      { class: 'muted' },
      'Depois da senha (ou do Google), a pessoa recebe um código de 6 dígitos no e-mail confirmado e só entra ao digitá-lo. Vale 5 minutos, 5 tentativas, uso único; o código é guardado só como hash. Quem já usa autenticador (2 etapas) não recebe este código: o autenticador já é o segundo fator.',
    ),
    h(
      'ul',
      { class: 'hint', style: 'list-style:none;padding:0' },
      h('li', {}, (eo.smtp_ready ? '✓ ' : '✕ ') + 'Servidor de e-mail (SMTP) configurado'),
    ),
    h(
      'p',
      { class: 'hint' },
      'Contas sem e-mail confirmado não recebem o código (confirme o e-mail em Minha conta). Se o e-mail não puder ser enviado, o login é negado — por isso é enviado um e-mail de teste ao salvar. Sem acesso por falha no SMTP? No servidor: ',
      h('code', {}, 'python -m panel email-otp off'),
    ),
    field('Quando exigir', otpSel),
    h(
      'button',
      {
        class: 'btn pri',
        style: 'margin-top:8px',
        onclick: async () => {
          if (await act(() => api('PUT', '/api/auth/settings', { email_otp: { mode: otpSel.value } }), 'Salvo')) go('#/access');
        },
      },
      'Salvar',
    ),
  );

  // convites
  const iMail = h('input', { type: 'email', placeholder: 'pessoa@gmail.com', autocomplete: 'off' }),
    iRole = h(
      'select',
      {},
      [
        ['viewer', 'viewer (só leitura)'],
        ['dev', 'dev (publica e edita)'],
      ].map(([v, l]) => h('option', { value: v }, l)),
    ),
    iNote = h('input', { placeholder: 'quem é (opcional)', maxlength: 80 }),
    iClient = h(
      'select',
      {},
      h('option', { value: '' }, 'todas (equipe)'),
      clients.map(c => h('option', { value: c.id }, 'só de ' + c.name)),
    ),
    iSend = h('input', { type: 'checkbox' });
  const when = t => (t ? new Date(t * 1000).toLocaleDateString('pt-BR') : '');
  const invRows = (inv.invites || []).map(i =>
    h(
      'tr',
      {},
      h('td', { style: 'word-break:break-all' }, i.email, i.note && h('span', { class: 'hint', style: 'display:block' }, i.note)),
      h('td', {}, i.role, i.client_id && h('span', { class: 'hint', style: 'display:block' }, 'só ' + clientName(i.client_id))),
      h('td', {}, i.used_at ? badge('success', 'usado ' + when(i.used_at)) : badge('warning', 'pendente')),
      h(
        'td',
        {},
        h(
          'button',
          {
            class: 'btn sm',
            onclick: async () => {
              if (!(await ask('Remover o convite de ' + i.email + '?'))) return;
              if (await act(() => api('POST', '/api/access/invites/remove', { email: i.email }), 'Convite removido')) go('#/access');
            },
          },
          'Remover',
        ),
      ),
    ),
  );
  const invCard = h(
    'div',
    { class: 'card' },
    h('h2', {}, 'Convites (e-mails autorizados)'),
    h(
      'p',
      { class: 'muted' },
      'Lista de quem pode entrar com o Google mesmo sem ter usuário: o primeiro login com um e-mail convidado cria a conta com o perfil escolhido (nunca administrador). Quem não está na lista nem em um domínio permitido é recusado — desconhecidos não conseguem publicar contêineres.',
    ),
    h(
      'div',
      { class: 'form' },
      field('E-mail da conta Google', iMail),
      field('Perfil', iRole),
      clients.length > 0 && field('Aplicações que pode ver', iClient),
      field('Observação', iNote),
    ),
    h('label', { class: 'opt' }, iSend, 'Enviar e-mail de convite (precisa de SMTP e URL pública)'),
    h(
      'button',
      {
        class: 'btn pri',
        onclick: async () => {
          if (!iMail.value.trim()) return toast('Informe o e-mail', true);
          if (
            await act(
              () =>
                api('POST', '/api/access/invites', {
                  email: iMail.value,
                  role: iRole.value,
                  note: iNote.value,
                  send: iSend.checked,
                  client_id: iClient.value,
                }),
              'Convite criado',
            )
          )
            go('#/access');
        },
      },
      'Convidar',
    ),
    invRows.length
      ? h(
          'div',
          { class: 'tbl-wrap', style: 'margin-top:12px;overflow-x:auto' },
          h(
            'table',
            { class: 'tbl' },
            h(
              'thead',
              {},
              h(
                'tr',
                {},
                ['E-mail', 'Perfil', 'Situação', ''].map(x => h('th', {}, x)),
              ),
            ),
            h('tbody', {}, invRows),
          ),
        )
      : h('p', { class: 'hint', style: 'margin-top:10px' }, 'Nenhum convite ainda.'),
    !g.active && h('p', { class: 'hint' }, 'O login com o Google está inativo; os convites passam a valer quando você ativá-lo.'),
  );
  const go = hash => go(hash);
  return {
    node: h(
      'div',
      {},
      head('Acesso e login', 'Captcha, Google, código por e-mail, convites e recuperação de senha'),
      h('div', { class: 'grid g2' }, capCard, gCard, otpCard, invCard, rCard, EXTRA.pwPolicyCard && (await EXTRA.pwPolicyCard())),
    ),
  };
};

EXTRA.pwPolicyCard = async () => {
  let p;
  try {
    p = await api('GET', '/api/security/password-policy');
  } catch {
    return null;
  }
  const len = h('input', {
    'aria-label': 'Tamanho mínimo da senha',
    type: 'number',
    min: 8,
    max: 64,
    value: p.min_length,
    style: 'width:90px',
    disabled: !can('admin'),
  });
  const sym = h('input', { type: 'checkbox', checked: p.require_symbol, disabled: !can('admin') });
  const com = h('input', { type: 'checkbox', checked: p.block_common, disabled: !can('admin') });
  const usr = h('input', { type: 'checkbox', checked: p.block_username, disabled: !can('admin') });
  const row = (cb, t) => {
    cb.style.cssText = 'width:auto;flex:none;margin:0';
    return h('label', { class: 'opt' }, cb, h('span', { style: 'flex:1;min-width:0' }, t));
  };
  return h(
    'div',
    { class: 'card' },
    h('h2', {}, 'Política de senhas'),
    h(
      'p',
      { class: 'hint', style: 'margin:0 0 8px' },
      'Sempre exige maiúscula, minúscula e número. Vale para senhas novas (criação de usuário, troca e recuperação).',
    ),
    h('div', { class: 'row' }, h('span', {}, 'Tamanho mínimo'), len, h('span', { class: 'hint' }, 'caracteres (8 a 64)')),
    row(sym, 'Exigir pelo menos um símbolo (! @ # - _)'),
    row(com, 'Bloquear senhas comuns (123456, senha123…) e com caracteres repetidos demais'),
    row(usr, 'Não aceitar senha que contenha o nome do usuário'),
    can('admin') &&
      btn(
        'Salvar política',
        async () => {
          const r = await act(
            () =>
              api('POST', '/api/security/password-policy', {
                min_length: Number(len.value),
                require_symbol: sym.checked,
                block_common: com.checked,
                block_username: usr.checked,
              }),
            'Política salva',
          );
          if (r) len.value = r.min_length;
        },
        'pri',
      ),
  );
};
