/* Acesso: login com captcha, entrada com Google, esqueci minha senha, redefinição, confirmação de e-mail e a página Acesso e login. Carregado depois de app5.js. */
(function () {
'use strict';
const { h, api, act, toast, badge, field, modal, head, can, S, IC, EXTRA, boot, renderLogin } = window.TB;
const fill = (el, ...kids) => { el.replaceChildren(); kids.flat(9).forEach(c => c != null && c !== false && el.append(c.nodeType ? c : document.createTextNode(String(c)))); return el; };
IC['#/access'] = 'M15 7a4 4 0 1 1-3.4 6.1L4 20.7V22H2v-2l8.6-8.6A4 4 0 0 1 15 7z M16 9h.01';
const $app = () => document.getElementById('app');
const hashQuery = () => { const i = location.hash.indexOf('?'); return new URLSearchParams(i < 0 ? '' : location.hash.slice(i + 1)); };
const hashPath = () => location.hash.replace(/^#\/?/, '').split('?')[0];
const cleanUrl = () => { try { history.replaceState(null, '', location.pathname); } catch { /* ignore */ } };
const GLOGO = () => { const s = document.createElementNS('http://www.w3.org/2000/svg', 'svg'); s.setAttribute('viewBox', '0 0 48 48'); s.setAttribute('width', 18); s.setAttribute('height', 18); s.setAttribute('aria-hidden', 'true');
  [['#EA4335', 'M24 9.5c3.54 0 6.71 1.22 9.21 3.6l6.85-6.85C35.9 2.38 30.47 0 24 0 14.62 0 6.51 5.38 2.56 13.22l7.98 6.19C12.43 13.72 17.74 9.5 24 9.5z'], ['#4285F4', 'M46.98 24.55c0-1.57-.15-3.09-.38-4.55H24v9.02h12.94c-.58 2.96-2.26 5.48-4.78 7.18l7.73 6c4.51-4.18 7.09-10.36 7.09-17.65z'],
    ['#FBBC05', 'M10.53 28.59c-.48-1.45-.76-2.99-.76-4.59s.27-3.14.76-4.59l-7.98-6.19C.92 16.46 0 20.12 0 24c0 3.88.92 7.54 2.56 10.78l7.97-6.19z'], ['#34A853', 'M24 48c6.48 0 11.93-2.13 15.89-5.81l-7.73-6c-2.15 1.45-4.92 2.3-8.16 2.3-6.26 0-11.57-4.22-13.47-9.91l-7.98 6.19C6.51 42.62 14.62 48 24 48z']]
    .forEach(([c, d]) => { const p = document.createElementNS('http://www.w3.org/2000/svg', 'path'); p.setAttribute('fill', c); p.setAttribute('d', d); s.append(p); }); return s; };

// ------------------------------------------------------------------ captcha (embutido ou externo)
const loadScript = (src) => new Promise((res, rej) => { if (document.querySelector(`script[src="${src}"]`)) return res(); const s = document.createElement('script'); s.src = src; s.async = true; s.onload = res; s.onerror = () => rej(new Error('não consegui carregar o captcha')); document.head.append(s); });
function captchaBox(cap) {
  const box = h('div', { class: 'captcha', style: 'display:none;margin-top:12px' });
  let id = '', token = '', widget = null;
  const api_ = {
    node: box, shown: false,
    async show() { this.shown = true; box.style.display = ''; await this.reset(); },
    value() { return !this.shown ? undefined : (cap.provider === 'builtin' ? { id, answer: ans.value } : { answer: token }); },
    async reset() {
      token = ''; if (cap.provider === 'builtin') { ans.value = ''; try { const c = await api('GET', '/api/auth/captcha'); id = c.id; img.src = c.image; } catch (e) { toast(e.message, true); } return; }
      if (widget !== null && window.turnstile && cap.provider === 'turnstile') return window.turnstile.reset(widget);
      if (widget !== null && window.hcaptcha && cap.provider === 'hcaptcha') return window.hcaptcha.reset(widget);
      if (widget !== null && window.grecaptcha && cap.provider === 'recaptcha') return window.grecaptcha.reset(widget);
      const cb = (t) => { token = t; }, o = { sitekey: cap.site_key, callback: cb, 'expired-callback': () => { token = ''; } };
      try {
        if (cap.provider === 'turnstile') { await loadScript('https://challenges.cloudflare.com/turnstile/v0/api.js?render=explicit'); widget = window.turnstile.render(ext, o); }
        else if (cap.provider === 'hcaptcha') { await loadScript('https://js.hcaptcha.com/1/api.js?render=explicit'); widget = window.hcaptcha.render(ext, o); }
        else { await loadScript('https://www.google.com/recaptcha/api.js?render=explicit'); await new Promise(r => window.grecaptcha.ready(r)); widget = window.grecaptcha.render(ext, o); }
      } catch (e) { toast(e.message, true); }
    },
  };
  const img = h('img', { alt: 'Captcha', width: 230, height: 74, style: 'display:block;border-radius:8px;border:1px solid var(--line);max-width:100%;height:auto' });
  const ans = h('input', { placeholder: 'digite os caracteres da imagem', autocomplete: 'off', autocapitalize: 'characters', spellcheck: false, maxlength: 8, 'aria-label': 'Captcha' });
  const ext = h('div');
  if (cap.provider === 'builtin') box.append(h('div', { class: 'row', style: 'gap:10px;align-items:center' }, img, h('button', { type: 'button', class: 'btn sm', title: 'Gerar outra imagem', 'aria-label': 'Gerar outra imagem', onclick: () => api_.reset() }, '↻')), h('div', { style: 'margin-top:8px' }, ans));
  else box.append(ext);
  api_.input = ans;
  return api_;
}

// ------------------------------------------------------------------ tela de entrada
EXTRA.login = async (note) => {
  const app = $app(); app.replaceChildren();
  let cfg = { captcha: { mode: 'off', provider: 'builtin', required: false }, google: { enabled: false }, reset: { enabled: false, captcha: false } };
  try { cfg = await api('GET', '/api/auth/config'); } catch { /* segue sem recursos extras */ }
  const card = h('div', { class: 'card' }); app.append(h('div', { class: 'login' }, card));
  const BR = () => { const b = S.brand || {}; return b; };
  const top = (title, sub) => [window.TB.brandEl(true),
    title && h('h2', { style: 'margin:4px 0 2px;font-size:17px' }, title), sub && h('p', { class: 'muted', style: 'margin:0 0 6px' }, sub)];
  const foot = () => BR().footer && h('div', { class: 'foot' }, BR().footer);
  const finish = (r) => { window.TB.startSession(r); boot(); };
  const eye = (inp) => h('button', { type: 'button', class: 'btn sm', style: 'margin-left:6px', 'aria-label': 'Mostrar ou ocultar a senha', onclick: (e) => { inp.type = inp.type === 'password' ? 'text' : 'password'; e.target.textContent = inp.type === 'password' ? 'mostrar' : 'ocultar'; } }, 'mostrar');
  const pwRow = (inp) => h('div', { class: 'row', style: 'flex-wrap:nowrap;gap:0' }, h('div', { style: 'flex:1;min-width:0' }, inp), eye(inp));

  // ---- 1) usuário e senha (+ Google) --------------------------------------------------
  const viewLogin = (prefill) => {
    const cap = captchaBox(cfg.captcha);
    const u = h('input', { placeholder: 'usuário ou e-mail', autocomplete: 'username', value: prefill || '', autocapitalize: 'none' }), p = h('input', { type: 'password', placeholder: 'senha', autocomplete: 'current-password' });
    const btn = h('button', { class: 'btn pri', style: 'width:100%;margin-top:18px', onclick: () => go() }, 'Entrar');
    const go = async () => {
      if (!u.value || !p.value) return toast('Informe usuário e senha', true);
      btn.disabled = true;
      try {
        const r = await api('POST', '/api/login', { username: u.value, password: p.value, captcha: cap.value() });
        finish(r);
      } catch (e) {
        const d = e.data || {};
        if (d.need_2fa && d.mfa_ticket) return view2fa(d.mfa_ticket);
        if (d.need_email_otp && d.otp_ticket) return viewOtp(d);
        if (d.captcha_required) { if (cap.shown) { await cap.reset(); } else { await cap.show(); } cap.input && cap.input.focus && cap.input.focus(); }
        else if (cap.shown) await cap.reset();     // o desafio é de uso único
        else { try { const c = await api('GET', '/api/auth/config'); if (c.captcha.required) await cap.show(); } catch { /* ignore */ } }   // depois de algumas falhas o captcha passa a ser exigido: mostra já
        toast(e.message, true);
      } finally { btn.disabled = false; }
    };
    p.onkeydown = u.onkeydown = cap.input.onkeydown = (e) => { if (e.key === 'Enter') go(); };
    fill(card, top(), S.brand && S.brand.tagline && h('p', { class: 'muted', style: 'margin:0 0 6px' }, S.brand.tagline), note && h('div', { class: 'note ok', role: 'status', style: 'margin:8px 0;padding:8px 10px;border-radius:8px;background:var(--glass);border:1px solid var(--line)' }, note),
      field('Usuário ou e-mail', u), field('Senha', pwRow(p)), cap.node, btn,
      cfg.reset.enabled && h('div', { style: 'text-align:right;margin-top:10px' }, h('a', { href: '#', onclick: (e) => { e.preventDefault(); viewForgot(u.value); } }, 'Esqueci minha senha')),
      cfg.google.enabled && [h('div', { class: 'row', style: 'margin:16px 0 4px;color:var(--muted);font-size:12px;gap:10px' }, h('hr', { style: 'flex:1;border:0;border-top:1px solid var(--line)' }), 'ou', h('hr', { style: 'flex:1;border:0;border-top:1px solid var(--line)' })),
        h('button', { class: 'btn', style: 'width:100%;display:flex;gap:10px;align-items:center;justify-content:center', onclick: googleStart }, GLOGO(), 'Entrar com o Google')],
      foot());
    if (cfg.captcha.required) cap.show();
    (prefill ? p : u).focus();
  };
  const googleStart = async () => { try { const r = await api('POST', '/api/auth/google/start'); sessionStorage.setItem('tb_gstate', r.state); location.href = r.url; } catch (e) { toast(e.message, true); } };

  // ---- 2) código da verificação em duas etapas ----------------------------------------
  const view2fa = (ticket) => {
    const code = h('input', { placeholder: '000000 ou código de recuperação', autocomplete: 'one-time-code', inputmode: 'numeric', maxlength: 16 });
    const go = async () => { try { finish(await api('POST', '/api/login/mfa', { ticket, code: code.value })); } catch (e) { if (e.data && e.data.restart) { toast(e.message, true); return viewLogin(); } toast(e.message, true); code.select(); } };
    code.onkeydown = (e) => { if (e.key === 'Enter') go(); };
    fill(card, top('Verificação em duas etapas', 'Digite o código do aplicativo autenticador (ou um código de recuperação).'), field('Código', code),
      h('button', { class: 'btn pri', style: 'width:100%;margin-top:18px', onclick: go }, 'Verificar'), h('div', { style: 'text-align:center;margin-top:12px' }, h('a', { href: '#', onclick: (e) => { e.preventDefault(); viewLogin(); } }, 'Voltar')), foot());
    code.focus();
  };

  // ---- 2b) código de 6 dígitos enviado por e-mail ---------------------------------------
  const viewOtp = (d) => {
    let ticket = d.otp_ticket, left = d.resend_in || 45, timer = null;
    const code = h('input', { placeholder: '000000', autocomplete: 'one-time-code', inputmode: 'numeric', maxlength: 7, 'aria-label': 'Código de 6 dígitos', style: 'font-size:22px;letter-spacing:6px;text-align:center' });
    const stop = () => { if (timer) clearInterval(timer); };
    const again = () => { stop(); viewLogin(); };
    const resend = h('button', { type: 'button', class: 'btn', style: 'width:100%;margin-top:8px', disabled: true }, '');
    const paint = () => { resend.disabled = left > 0; resend.textContent = left > 0 ? 'Reenviar código em ' + left + ' s' : 'Reenviar código'; };
    const tick = () => { left = Math.max(0, left - 1); paint(); };
    timer = setInterval(() => { if (!document.body.contains(resend)) return stop(); tick(); }, 1000); paint();
    resend.onclick = async () => {
      resend.disabled = true;
      try { const r = await api('POST', '/api/login/otp/resend', { ticket }); left = r.resend_in || 45; toast('Enviamos um novo código'); code.value = ''; code.focus(); }
      catch (e) { if (e.data && e.data.restart) { toast(e.message, true); return again(); } toast(e.message, true); left = 10; }
      paint();
    };
    const go = async () => {
      if (!/^\s*\d{3}\s?\d{3}\s*$/.test(code.value)) return toast('Digite os 6 números do código', true);
      try { stop(); finish(await api('POST', '/api/login/otp', { ticket, code: code.value })); }
      catch (e) {
        if (e.data && e.data.restart) { toast(e.message, true); return again(); }
        toast(e.message, true); code.select(); stop(); timer = setInterval(() => { if (!document.body.contains(resend)) return stop(); tick(); }, 1000);
      }
    };
    code.onkeydown = (e) => { if (e.key === 'Enter') go(); };
    fill(card, top('Confira o seu e-mail', 'Enviamos um código de 6 dígitos para ' + (d.hint || 'o seu e-mail') + '. Ele vale por 5 minutos.'), field('Código', code),
      h('button', { class: 'btn pri', style: 'width:100%;margin-top:18px', onclick: go }, 'Entrar'), resend,
      h('div', { style: 'text-align:center;margin-top:12px' }, h('a', { href: '#', onclick: (e) => { e.preventDefault(); again(); } }, 'Voltar')),
      h('p', { class: 'hint', style: 'margin-top:12px' }, 'Não chegou? Veja a caixa de spam. Nunca informe este código a ninguém.'), foot());
    code.focus();
  };
  EXTRA._toOtp = viewOtp;

  // ---- 3) esqueci minha senha ----------------------------------------------------------
  const viewForgot = (prefill) => {
    const cap = captchaBox(cfg.captcha), id = h('input', { placeholder: 'usuário ou e-mail', value: (prefill || '').trim(), autocapitalize: 'none' });
    const send = h('button', { class: 'btn pri', style: 'width:100%;margin-top:18px', onclick: async () => {
      if (!id.value.trim()) return toast('Informe seu usuário ou e-mail', true);
      send.disabled = true;
      try { const r = await api('POST', '/api/auth/forgot', { identifier: id.value, captcha: cap.value() });
        fill(card, top('Verifique seu e-mail'), h('p', {}, r.message), h('button', { class: 'btn', style: 'width:100%;margin-top:10px', onclick: () => viewLogin() }, 'Voltar ao login'), foot());
      } catch (e) { toast(e.message, true); if (cap.shown) await cap.reset(); send.disabled = false; }
    } }, 'Enviar link');
    id.onkeydown = cap.input.onkeydown = (e) => { if (e.key === 'Enter') send.click(); };
    fill(card, top('Esqueci minha senha', 'Enviaremos um link, válido por 30 minutos, para o e-mail confirmado da sua conta.'), field('Usuário ou e-mail', id), cap.node, send,
      h('div', { style: 'text-align:center;margin-top:12px' }, h('a', { href: '#', onclick: (e) => { e.preventDefault(); viewLogin(); } }, 'Voltar')),
      h('p', { class: 'hint', style: 'margin-top:12px' }, 'Sem e-mail cadastrado ou sem acesso a ele? Peça a um administrador para gerar um link de redefinição.'), foot());
    if (cfg.reset.captcha) cap.show();
    id.focus();
  };
  EXTRA._toMfa = view2fa;
  viewLogin();
};

// ------------------------------------------------------------------ telas públicas por link (#/reset, #/verify-email, #/auth/done)
EXTRA.publicRoute = () => {
  const path = hashPath();
  if (!['reset', 'verify-email', 'auth/done'].includes(path)) return false;
  const q = hashQuery(), app = $app(); app.replaceChildren();
  const card = h('div', { class: 'card' }); app.append(h('div', { class: 'login' }, card));
  const b = S.brand || {};
  const top = (t) => [window.TB.brandEl(true), h('h2', { style: 'margin:4px 0 6px;font-size:17px' }, t)];
  const toLogin = (msg) => { cleanUrl(); S.user = null; EXTRA.login(msg); };
  const back = h('button', { class: 'btn', style: 'width:100%;margin-top:14px', onclick: () => toLogin() }, 'Ir para o login');

  if (path === 'verify-email') {
    const token = q.get('token') || ''; cleanUrl();
    fill(card, top('Confirmando seu e-mail…'));
    api('POST', '/api/auth/verify-email', { token }).then(() => fill(card, top('E-mail confirmado'), h('p', {}, 'Pronto! Agora você pode recuperar a senha por e-mail e entrar com o Google.'), back)).catch(e => fill(card, top('Não foi possível confirmar'), h('p', {}, e.message), back));
    return true;
  }
  if (path === 'auth/done') {
    const x = q.get('x'), s = q.get('s'), e = q.get('e'); cleanUrl();
    if (e) { toLogin(null); setTimeout(() => toast(e, true), 50); return true; }
    const mine = sessionStorage.getItem('tb_gstate'); sessionStorage.removeItem('tb_gstate');
    if (!x || !s || s !== mine) { toLogin(null); setTimeout(() => toast('Esta tentativa de login com o Google não foi iniciada neste navegador; comece de novo.', true), 50); return true; }
    fill(card, top('Entrando com o Google…'));
    api('POST', '/api/auth/google/finish', { x }).then(async (r) => {
      if (r.need_2fa) { await EXTRA.login(); return EXTRA._toMfa(r.mfa_ticket); }
      if (r.need_email_otp) { await EXTRA.login(); return EXTRA._toOtp(r); }
      window.TB.startSession(r); boot();
    }).catch(err => { toLogin(null); setTimeout(() => toast(err.message, true), 50); });
    return true;
  }
  // redefinir senha
  const token = q.get('token') || ''; cleanUrl();
  fill(card, top('Criar nova senha'), h('p', { class: 'muted' }, 'Verificando o link…'));
  api('POST', '/api/auth/reset/check', { token }).then((chk) => {
    if (!chk.valid) return fill(card, top('Link inválido ou expirado'), h('p', {}, 'Este link já foi usado ou passou de 30 minutos. Peça um novo em “Esqueci minha senha”.'), back);
    const p1 = h('input', { type: 'password', autocomplete: 'new-password', placeholder: 'nova senha' }), p2 = h('input', { type: 'password', autocomplete: 'new-password', placeholder: 'repita a senha' }), code = h('input', { inputmode: 'numeric', autocomplete: 'one-time-code', placeholder: '000000 ou código de recuperação', maxlength: 16 });
    const rule = (ok, t) => h('li', { style: `color:${ok ? 'var(--ok, #0a7d4f)' : 'var(--muted)'}` }, (ok ? '✓ ' : '• ') + t), rules = h('ul', { class: 'hint', style: 'list-style:none;padding:0;margin:8px 0 0' });
    const paint = () => fill(rules, rule(p1.value.length >= 10, '10 ou mais caracteres'), rule(/[a-z]/.test(p1.value) && /[A-Z]/.test(p1.value), 'letras maiúsculas e minúsculas'), rule(/\d/.test(p1.value), 'pelo menos um número'), rule(p1.value !== '' && p1.value === p2.value, 'as duas senhas iguais'));
    p1.oninput = p2.oninput = paint; paint();
    const go = async () => {
      if (p1.value !== p2.value) return toast('As senhas não são iguais', true);
      try { await api('POST', '/api/auth/reset', { token, password: p1.value, code: code.value }); toLogin('Senha alterada. Entre com a nova senha.'); }
      catch (err) { toast(err.message, true); if (err.data && err.data.invalid_link) fill(card, top('Link inválido ou expirado'), h('p', {}, err.message), back); }
    };
    p2.onkeydown = code.onkeydown = (e) => { if (e.key === 'Enter') go(); };
    fill(card, top('Criar nova senha'), field('Nova senha', p1), field('Repita a senha', p2), rules, chk.needs_code && field('Código da verificação em duas etapas', code),
      h('button', { class: 'btn pri', style: 'width:100%;margin-top:18px', onclick: go }, 'Salvar nova senha'), h('p', { class: 'hint', style: 'margin-top:10px' }, 'Por segurança, todas as sessões abertas serão encerradas.'));
    p1.focus();
  }).catch(err => fill(card, top('Não foi possível verificar'), h('p', {}, err.message), back));
  return true;
};
window.addEventListener('hashchange', () => { if (!S.user && !EXTRA.publicRoute()) { /* mantém a tela atual */ } });

// ------------------------------------------------------------------ Minha conta: e-mail e Google
EXTRA.loginCard = () => {
  const box = h('div', { class: 'card' }, h('h2', {}, 'E-mail e login com Google'), h('p', { class: 'muted' }, 'Carregando…'));
  const paint = async () => {
    const p = await api('GET', '/api/me/profile'), em = h('input', { type: 'email', value: p.email, placeholder: 'voce@empresa.com.br', autocomplete: 'email' });
    fill(box, h('h2', {}, 'E-mail e login com Google'),
      h('p', { class: 'muted' }, 'O e-mail confirmado serve para recuperar a senha e para entrar com o Google.'),
      field('E-mail', em), h('div', { class: 'row', style: 'margin-top:8px' }, p.email ? (p.email_verified ? badge('success', 'confirmado') : badge('warning', 'aguardando confirmação')) : badge('skipped', 'não cadastrado'),
        p.google_enabled && (p.google_linked ? badge('info', 'Google vinculado') : badge('skipped', 'Google não vinculado'))),
      h('div', { class: 'row', style: 'margin-top:10px' }, h('button', { class: 'btn pri', onclick: () => {
        const pw = h('input', { type: 'password', autocomplete: 'current-password' });
        modal('Salvar e-mail', h('div', {}, field('Sua senha (para confirmar que é você)', pw), h('p', { class: 'hint' }, p.mail_ready ? 'Enviaremos um link de confirmação para o novo e-mail.' : 'O envio de e-mail ainda não está configurado; peça a um administrador para confirmar este endereço.')),
          async () => { const r = await act(() => api('PUT', '/api/me/email', { email: em.value, password: pw.value }), 'E-mail salvo'); if (!r) return false; if (r.sent) toast('Enviamos o link de confirmação'); paint(); }, 'Salvar'); } }, 'Salvar e-mail'),
        p.google_linked && h('button', { class: 'btn dan', onclick: () => { const pw = h('input', { type: 'password' }); modal('Desvincular o Google', h('div', {}, field('Sua senha', pw), h('p', { class: 'hint' }, 'Depois disso, só o usuário e a senha entram. Você poderá vincular de novo entrando com o Google.')), async () => { const r = await act(() => api('POST', '/api/me/google/unlink', { password: pw.value }), 'Google desvinculado'); if (!r) return false; paint(); }, 'Desvincular'); } }, 'Desvincular Google')),
      p.google_enabled && !p.google_linked && h('p', { class: 'hint', style: 'margin-top:10px' }, p.email_verified ? 'Na próxima vez, toque em “Entrar com o Google” na tela de login usando a conta com este mesmo e-mail: o vínculo é automático.' : 'Confirme o e-mail acima para poder vincular o Google.'));
  };
  paint().catch(e => fill(box, h('h2', {}, 'E-mail e login com Google'), h('p', { class: 'muted' }, e.message)));
  return box;
};

// ------------------------------------------------------------------ Acesso e login (administração)
EXTRA.views.access = async () => {
  const st = await api('GET', '/api/auth/settings'), c = st.captcha, g = st.google, r = st.reset, eo = st.email_otp || { mode: 'off', smtp_ready: false };
  const inv = await api('GET', '/api/access/invites').catch(() => ({ invites: [] }));
  const copy = (t) => { navigator.clipboard && navigator.clipboard.writeText(t).then(() => toast('Copiado'), () => toast('Não consegui copiar; selecione e copie manualmente', true)); };
  const sw = (checked, title, hint) => { const i = h('input', { type: 'checkbox', checked }); return [i, h('label', { class: 'switch' }, i, h('span', { class: 'sw' }), h('span', {}, h('b', {}, title), hint && h('span', { class: 'hint', style: 'display:block' }, hint)))]; };

  // captcha
  const mode = h('select', {}, [['off', 'Desligado'], ['adaptive', 'Adaptativo — só depois de algumas falhas (recomendado)'], ['always', 'Sempre']].map(([v, l]) => h('option', { value: v, selected: v === c.mode }, l)));
  const prov = h('select', {}, [['builtin', 'Embutido (funciona offline, sem conta em terceiros)'], ['turnstile', 'Cloudflare Turnstile'], ['hcaptcha', 'hCaptcha'], ['recaptcha', 'Google reCAPTCHA v2 (caixa de seleção)']].map(([v, l]) => h('option', { value: v, selected: v === c.provider }, l)));
  const after = h('input', { type: 'number', min: 1, max: 4, value: c.after }), site = h('input', { value: c.site_key, placeholder: 'chave do site (pública)', autocomplete: 'off' }), sec = h('input', { type: 'password', placeholder: c.has_secret ? '•••••• (definida; deixe vazio para manter)' : 'chave secreta', autocomplete: 'new-password' });
  const ext = h('div', { class: 'form' }, field('Chave do site', site), field('Chave secreta', sec));
  const syncProv = () => { ext.style.display = prov.value === 'builtin' ? 'none' : ''; }; prov.onchange = syncProv; syncProv();
  const capCard = h('div', { class: 'card' }, h('h2', {}, 'Captcha no login'), h('p', { class: 'muted' }, 'Confirma que quem tenta entrar (ou pedir recuperação de senha) não é um robô. Vem ANTES da conferência da senha. O bloqueio por tentativas (5 falhas → 15 minutos) continua valendo.'),
    c.env_off && h('p', { class: 'hint' }, badge('warning', 'PANEL_CAPTCHA=off'), ' O captcha está desligado por variável de ambiente (saída de emergência).'),
    h('div', { class: 'form' }, field('Quando exigir', mode), field('Após quantas falhas (modo adaptativo)', after), field('Provedor', prov)), ext,
    h('p', { class: 'hint' }, 'O captcha embutido é uma imagem distorcida gerada aqui mesmo: barra robôs simples. Para proteção contra robôs avançados use Turnstile, hCaptcha ou reCAPTCHA (precisam de internet e de chaves gratuitas do provedor). Se o provedor externo sair do ar o login fica bloqueado: nesse caso inicie o painel com PANEL_CAPTCHA=off.'),
    h('button', { class: 'btn pri', style: 'margin-top:8px', onclick: async () => { const b = { mode: mode.value, provider: prov.value, after: Number(after.value), site_key: site.value }; if (sec.value) b.secret = sec.value; if (await act(() => api('PUT', '/api/auth/settings', { captcha: b }), 'Captcha salvo')) go('#/access'); } }, 'Salvar captcha'));

  // Google
  const [enI, enL] = sw(g.enabled, 'Permitir entrar com o Google'), [auI, auL] = sw(g.auto_create, 'Criar contas automaticamente para quem usar o Google', 'Só para os domínios permitidos abaixo. Sem isto, só entra quem já tem usuário com o mesmo e-mail confirmado.');
  const cid = h('input', { value: g.client_id, placeholder: '1234567890-abc.apps.googleusercontent.com', autocomplete: 'off' }), gsec = h('input', { type: 'password', placeholder: g.has_secret ? '•••••• (definido; deixe vazio para manter)' : 'segredo do cliente', autocomplete: 'new-password' });
  const doms = h('input', { value: g.domains, placeholder: 'americanobatista.com.br, outro.com.br' }), role = h('select', {}, ['viewer', 'dev'].map(v => h('option', { value: v, selected: v === g.role }, v === 'viewer' ? 'viewer (só leitura)' : 'dev (publica e edita)')));
  const gCard = h('div', { class: 'card' }, h('h2', {}, 'Entrar com o Google'), g.active ? badge('success', 'ativo') : badge('skipped', 'inativo'),
    h('p', { class: 'muted' }, 'Login por OpenID Connect (código + PKCE). A senha do Google nunca passa pelo painel. Se a pessoa tiver verificação em duas etapas no painel, o código continua sendo pedido.'),
    enL, h('div', { class: 'form' }, field('ID do cliente OAuth', cid), field('Segredo do cliente', gsec), field('Domínios permitidos (opcional; separe por vírgula)', doms)), auL, h('div', { class: 'form' }, field('Perfil das contas criadas', role)),
    h('p', { class: 'hint' }, 'Contas criadas pelo Google nunca são administradoras. Em domínio próprio só vale conta Google Workspace desse domínio.'),
    h('label', {}, 'URI de redirecionamento (cole no Google)'), h('div', { class: 'row', style: 'flex-wrap:nowrap' }, h('input', { readOnly: true, value: g.redirect_uri || '(defina a URL pública em Configurações → Notificações)', style: 'flex:1' }), g.redirect_uri && h('button', { class: 'btn sm', onclick: () => copy(g.redirect_uri) }, 'Copiar')),
    h('details', { style: 'margin-top:10px' }, h('summary', {}, 'Como criar as credenciais no Google'), h('ol', { class: 'hint', style: 'line-height:1.7' }, ['Abra console.cloud.google.com, escolha (ou crie) um projeto.', 'APIs e serviços → Tela de consentimento OAuth: tipo “Interno” se for Google Workspace da escola, ou “Externo”.', 'Credenciais → Criar credenciais → ID do cliente OAuth → Aplicativo da Web.', 'Em “URIs de redirecionamento autorizados” cole a URI acima (o Google exige HTTPS, exceto em localhost).', 'Copie o ID do cliente e o segredo para os campos acima e salve.'].map(t => h('li', {}, t)))),
    h('button', { class: 'btn pri', style: 'margin-top:10px', onclick: async () => { const b = { enabled: enI.checked, client_id: cid.value, domains: doms.value, auto_create: auI.checked, role: role.value }; if (gsec.value) b.secret = gsec.value; if (await act(() => api('PUT', '/api/auth/settings', { google: b }), 'Google salvo')) go('#/access'); } }, 'Salvar Google'));

  // recuperação
  const [rsI, rsL] = sw(r.enabled, 'Permitir “Esqueci minha senha” por e-mail');
  const rCard = h('div', { class: 'card' }, h('h2', {}, 'Recuperação de senha'), r.active ? badge('success', 'funcionando') : badge('warning', 'incompleta'),
    h('p', { class: 'muted' }, 'Envia um link de uso único (30 minutos) para o e-mail confirmado da conta. Quem tem verificação em duas etapas precisa também do código. Todas as sessões são encerradas ao trocar a senha.'),
    h('ul', { class: 'hint', style: 'list-style:none;padding:0' }, [[r.smtp_ready, 'Servidor de e-mail (SMTP) configurado'], [!!r.public_url, 'URL pública definida' + (r.public_url ? ': ' + r.public_url : '')]].map(([ok, t]) => h('li', {}, (ok ? '✓ ' : '✕ ') + t))),
    (!r.smtp_ready || !r.public_url) && h('p', { class: 'hint' }, 'Configure em Configurações → Plataforma → Notificações (SMTP e URL pública). Enquanto isso, use “link de senha” em Usuários para gerar um link e entregá-lo pessoalmente.'),
    rsL, h('button', { class: 'btn pri', style: 'margin-top:6px', onclick: async () => { if (await act(() => api('PUT', '/api/auth/settings', { reset: { enabled: rsI.checked } }), 'Salvo')) go('#/access'); } }, 'Salvar'),
    h('p', { class: 'hint', style: 'margin-top:12px' }, 'Sem acesso ao painel? No servidor: ', h('code', {}, 'python -m panel reset-password USUARIO')));

  // código por e-mail
  const otpSel = h('select', {}, [['off', 'Desligado'], ['google', 'Só em quem entra com o Google'], ['all', 'Em todo login (senha e Google)']].map(([v, l]) => h('option', { value: v, selected: v === eo.mode }, l)));
  const otpCard = h('div', { class: 'card' }, h('h2', {}, 'Verificação por e-mail (código)'), eo.mode !== 'off' ? badge('success', 'ativa') : badge('skipped', 'desligada'),
    h('p', { class: 'muted' }, 'Depois da senha (ou do Google), a pessoa recebe um código de 6 dígitos no e-mail confirmado e só entra ao digitá-lo. Vale 5 minutos, 5 tentativas, uso único; o código é guardado só como hash. Quem já usa autenticador (2 etapas) não recebe este código: o autenticador já é o segundo fator.'),
    h('ul', { class: 'hint', style: 'list-style:none;padding:0' }, h('li', {}, (eo.smtp_ready ? '✓ ' : '✕ ') + 'Servidor de e-mail (SMTP) configurado')),
    h('p', { class: 'hint' }, 'Contas sem e-mail confirmado não recebem o código (confirme o e-mail em Minha conta). Se o e-mail não puder ser enviado, o login é negado — por isso é enviado um e-mail de teste ao salvar. Sem acesso por falha no SMTP? No servidor: ', h('code', {}, 'python -m panel email-otp off')),
    field('Quando exigir', otpSel),
    h('button', { class: 'btn pri', style: 'margin-top:8px', onclick: async () => { if (await act(() => api('PUT', '/api/auth/settings', { email_otp: { mode: otpSel.value } }), 'Salvo')) go('#/access'); } }, 'Salvar'));

  // convites
  const iMail = h('input', { type: 'email', placeholder: 'pessoa@gmail.com', autocomplete: 'off' }), iRole = h('select', {}, [['viewer', 'viewer (só leitura)'], ['dev', 'dev (publica e edita)']].map(([v, l]) => h('option', { value: v }, l))), iNote = h('input', { placeholder: 'quem é (opcional)', maxlength: 80 }), iSend = h('input', { type: 'checkbox' });
  const when = (t) => t ? new Date(t * 1000).toLocaleDateString('pt-BR') : '';
  const invRows = (inv.invites || []).map(i => h('tr', {}, h('td', { style: 'word-break:break-all' }, i.email, i.note && h('span', { class: 'hint', style: 'display:block' }, i.note)), h('td', {}, i.role), h('td', {}, i.used_at ? badge('success', 'usado ' + when(i.used_at)) : badge('warning', 'pendente')),
    h('td', {}, h('button', { class: 'btn sm', onclick: async () => { if (!confirm('Remover o convite de ' + i.email + '?')) return; if (await act(() => api('POST', '/api/access/invites/remove', { email: i.email }), 'Convite removido')) go('#/access'); } }, 'Remover'))));
  const invCard = h('div', { class: 'card' }, h('h2', {}, 'Convites (e-mails autorizados)'),
    h('p', { class: 'muted' }, 'Lista de quem pode entrar com o Google mesmo sem ter usuário: o primeiro login com um e-mail convidado cria a conta com o perfil escolhido (nunca administrador). Quem não está na lista nem em um domínio permitido é recusado — desconhecidos não conseguem publicar contêineres.'),
    h('div', { class: 'form' }, field('E-mail da conta Google', iMail), field('Perfil', iRole), field('Observação', iNote)),
    h('label', { class: 'row', style: 'gap:6px;margin:8px 0' }, iSend, 'Enviar e-mail de convite (precisa de SMTP e URL pública)'),
    h('button', { class: 'btn pri', onclick: async () => { if (!iMail.value.trim()) return toast('Informe o e-mail', true); if (await act(() => api('POST', '/api/access/invites', { email: iMail.value, role: iRole.value, note: iNote.value, send: iSend.checked }), 'Convite criado')) go('#/access'); } }, 'Convidar'),
    invRows.length ? h('div', { class: 'tbl-wrap', style: 'margin-top:12px;overflow-x:auto' }, h('table', { class: 'tbl' }, h('thead', {}, h('tr', {}, ['E-mail', 'Perfil', 'Situação', ''].map(x => h('th', {}, x)))), h('tbody', {}, invRows))) : h('p', { class: 'hint', style: 'margin-top:10px' }, 'Nenhum convite ainda.'),
    !g.active && h('p', { class: 'hint' }, 'O login com o Google está inativo; os convites passam a valer quando você ativá-lo.'));
  const go = (hash) => window.TB.go(hash);
  return { node: h('div', {}, head('Acesso e login', 'Captcha, Google, código por e-mail, convites e recuperação de senha'), h('div', { class: 'grid g2' }, capCard, gCard, otpCard, invCard, rCard, window.TB.EXTRA.pwPolicyCard && await window.TB.EXTRA.pwPolicyCard())) };
};
})();
