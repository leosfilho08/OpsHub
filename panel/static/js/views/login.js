/* Telas públicas: entrar, recuperar e redefinir senha, confirmar e-mail. */
import { api, startSession } from '../core/api.js';
import { fill, h, loadScript } from '../core/dom.js';
import { brandEl } from '../core/layout.js';
import { boot } from '../core/session.js';
import { EXTRA, S } from '../core/state.js';
import { field, toast } from '../core/ui.js';

const $app = () => document.getElementById('app');

const hashQuery = () => {
  const i = location.hash.indexOf('?');
  return new URLSearchParams(i < 0 ? '' : location.hash.slice(i + 1));
};

const hashPath = () => location.hash.replace(/^#\/?/, '').split('?')[0];

const cleanUrl = () => {
  try {
    history.replaceState(null, '', location.pathname);
  } catch {
    /* ignore */
  }
};

const GLOGO = () => {
  const s = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
  s.setAttribute('viewBox', '0 0 48 48');
  s.setAttribute('width', 18);
  s.setAttribute('height', 18);
  s.setAttribute('aria-hidden', 'true');
  [
    [
      '#EA4335',
      'M24 9.5c3.54 0 6.71 1.22 9.21 3.6l6.85-6.85C35.9 2.38 30.47 0 24 0 14.62 0 6.51 5.38 2.56 13.22l7.98 6.19C12.43 13.72 17.74 9.5 24 9.5z',
    ],
    [
      '#4285F4',
      'M46.98 24.55c0-1.57-.15-3.09-.38-4.55H24v9.02h12.94c-.58 2.96-2.26 5.48-4.78 7.18l7.73 6c4.51-4.18 7.09-10.36 7.09-17.65z',
    ],
    [
      '#FBBC05',
      'M10.53 28.59c-.48-1.45-.76-2.99-.76-4.59s.27-3.14.76-4.59l-7.98-6.19C.92 16.46 0 20.12 0 24c0 3.88.92 7.54 2.56 10.78l7.97-6.19z',
    ],
    [
      '#34A853',
      'M24 48c6.48 0 11.93-2.13 15.89-5.81l-7.73-6c-2.15 1.45-4.92 2.3-8.16 2.3-6.26 0-11.57-4.22-13.47-9.91l-7.98 6.19C6.51 42.62 14.62 48 24 48z',
    ],
  ].forEach(([c, d]) => {
    const p = document.createElementNS('http://www.w3.org/2000/svg', 'path');
    p.setAttribute('fill', c);
    p.setAttribute('d', d);
    s.append(p);
  });
  return s;
};

function captchaBox(cap) {
  const box = h('div', { class: 'captcha', style: 'display:none;margin-top:12px' });
  let id = '',
    token = '',
    widget = null;
  const api_ = {
    node: box,
    shown: false,
    async show() {
      this.shown = true;
      box.style.display = '';
      await this.reset();
    },
    value() {
      return !this.shown ? undefined : cap.provider === 'builtin' ? { id, answer: ans.value } : { answer: token };
    },
    async reset() {
      token = '';
      if (cap.provider === 'builtin') {
        ans.value = '';
        try {
          const c = await api('GET', '/api/auth/captcha');
          id = c.id;
          img.src = c.image;
        } catch (e) {
          toast(e.message, true);
        }
        return;
      }
      if (widget !== null && window.turnstile && cap.provider === 'turnstile') return window.turnstile.reset(widget);
      if (widget !== null && window.hcaptcha && cap.provider === 'hcaptcha') return window.hcaptcha.reset(widget);
      if (widget !== null && window.grecaptcha && cap.provider === 'recaptcha') return window.grecaptcha.reset(widget);
      const cb = t => {
          token = t;
        },
        o = {
          sitekey: cap.site_key,
          callback: cb,
          'expired-callback': () => {
            token = '';
          },
        };
      try {
        if (cap.provider === 'turnstile') {
          await loadScript('https://challenges.cloudflare.com/turnstile/v0/api.js?render=explicit');
          widget = window.turnstile.render(ext, o);
        } else if (cap.provider === 'hcaptcha') {
          await loadScript('https://js.hcaptcha.com/1/api.js?render=explicit');
          widget = window.hcaptcha.render(ext, o);
        } else {
          await loadScript('https://www.google.com/recaptcha/api.js?render=explicit');
          await new Promise(r => window.grecaptcha.ready(r));
          widget = window.grecaptcha.render(ext, o);
        }
      } catch (e) {
        toast(e.message, true);
      }
    },
  };
  const img = h('img', {
    alt: 'Captcha',
    width: 230,
    height: 74,
    style: 'display:block;border-radius:8px;border:1px solid var(--line);max-width:100%;height:auto',
  });
  const ans = h('input', {
    placeholder: 'digite os caracteres da imagem',
    autocomplete: 'off',
    autocapitalize: 'characters',
    spellcheck: false,
    maxlength: 8,
    'aria-label': 'Captcha',
  });
  const ext = h('div');
  if (cap.provider === 'builtin')
    box.append(
      h(
        'div',
        { class: 'row', style: 'gap:10px;align-items:center' },
        img,
        h(
          'button',
          { type: 'button', class: 'btn sm', title: 'Gerar outra imagem', 'aria-label': 'Gerar outra imagem', onclick: () => api_.reset() },
          '↻',
        ),
      ),
      h('div', { style: 'margin-top:8px' }, ans),
    );
  else box.append(ext);
  api_.input = ans;
  return api_;
}

EXTRA.login = async note => {
  const app = $app();
  app.replaceChildren();
  let cfg = {
    captcha: { mode: 'off', provider: 'builtin', required: false },
    google: { enabled: false },
    reset: { enabled: false, captcha: false },
  };
  try {
    cfg = await api('GET', '/api/auth/config');
  } catch {
    /* segue sem recursos extras */
  }
  const card = h('div', { class: 'card' });
  app.append(h('div', { class: 'login' }, card));
  const BR = () => {
    const b = S.brand || {};
    return b;
  };
  const top = (title, sub) => [
    brandEl(true),
    title && h('h2', { style: 'margin:4px 0 2px;font-size:17px' }, title),
    sub && h('p', { class: 'muted', style: 'margin:0 0 6px' }, sub),
  ];
  const foot = () => BR().footer && h('div', { class: 'foot' }, BR().footer);
  const finish = r => {
    startSession(r);
    boot();
  };
  const eye = inp =>
    h(
      'button',
      {
        type: 'button',
        class: 'btn sm',
        style: 'margin-left:6px',
        'aria-label': 'Mostrar ou ocultar a senha',
        onclick: e => {
          inp.type = inp.type === 'password' ? 'text' : 'password';
          e.target.textContent = inp.type === 'password' ? 'mostrar' : 'ocultar';
        },
      },
      'mostrar',
    );
  const pwRow = inp =>
    h('div', { class: 'row', style: 'flex-wrap:nowrap;gap:0' }, h('div', { style: 'flex:1;min-width:0' }, inp), eye(inp));

  // ---- 1) usuário e senha (+ Google) --------------------------------------------------
  const viewLogin = prefill => {
    const cap = captchaBox(cfg.captcha);
    const u = h('input', { placeholder: 'usuário ou e-mail', autocomplete: 'username', value: prefill || '', autocapitalize: 'none' }),
      p = h('input', { type: 'password', placeholder: 'senha', autocomplete: 'current-password' });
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
        if (d.captcha_required) {
          if (cap.shown) {
            await cap.reset();
          } else {
            await cap.show();
          }
          cap.input && cap.input.focus && cap.input.focus();
        } else if (cap.shown)
          await cap.reset(); // o desafio é de uso único
        else {
          try {
            const c = await api('GET', '/api/auth/config');
            if (c.captcha.required) await cap.show();
          } catch {
            /* ignore */
          }
        } // depois de algumas falhas o captcha passa a ser exigido: mostra já
        toast(e.message, true);
      } finally {
        btn.disabled = false;
      }
    };
    p.onkeydown =
      u.onkeydown =
      cap.input.onkeydown =
        e => {
          if (e.key === 'Enter') go();
        };
    fill(
      card,
      top(),
      S.brand && S.brand.tagline && h('p', { class: 'muted', style: 'margin:0 0 6px' }, S.brand.tagline),
      note &&
        h(
          'div',
          {
            class: 'note ok',
            role: 'status',
            style: 'margin:8px 0;padding:8px 10px;border-radius:8px;background:var(--glass);border:1px solid var(--line)',
          },
          note,
        ),
      field('Usuário ou e-mail', u),
      field('Senha', pwRow(p)),
      cap.node,
      btn,
      cfg.reset.enabled &&
        h(
          'div',
          { style: 'text-align:right;margin-top:10px' },
          h(
            'a',
            {
              href: '#',
              onclick: e => {
                e.preventDefault();
                viewForgot(u.value);
              },
            },
            'Esqueci minha senha',
          ),
        ),
      cfg.google.enabled && [
        h(
          'div',
          { class: 'row', style: 'margin:16px 0 4px;color:var(--muted);font-size:12px;gap:10px' },
          h('hr', { style: 'flex:1;border:0;border-top:1px solid var(--line)' }),
          'ou',
          h('hr', { style: 'flex:1;border:0;border-top:1px solid var(--line)' }),
        ),
        h(
          'button',
          { class: 'btn', style: 'width:100%;display:flex;gap:10px;align-items:center;justify-content:center', onclick: googleStart },
          GLOGO(),
          'Entrar com o Google',
        ),
      ],
      foot(),
    );
    if (cfg.captcha.required) cap.show();
    (prefill ? p : u).focus();
  };
  const googleStart = async () => {
    try {
      const r = await api('POST', '/api/auth/google/start');
      sessionStorage.setItem('tb_gstate', r.state);
      location.href = r.url;
    } catch (e) {
      toast(e.message, true);
    }
  };

  // ---- 2) código da verificação em duas etapas ----------------------------------------
  const view2fa = ticket => {
    const code = h('input', {
      placeholder: '000000 ou código de recuperação',
      autocomplete: 'one-time-code',
      inputmode: 'numeric',
      maxlength: 16,
    });
    const go = async () => {
      try {
        finish(await api('POST', '/api/login/mfa', { ticket, code: code.value }));
      } catch (e) {
        if (e.data && e.data.restart) {
          toast(e.message, true);
          return viewLogin();
        }
        toast(e.message, true);
        code.select();
      }
    };
    code.onkeydown = e => {
      if (e.key === 'Enter') go();
    };
    fill(
      card,
      top('Verificação em duas etapas', 'Digite o código do aplicativo autenticador (ou um código de recuperação).'),
      field('Código', code),
      h('button', { class: 'btn pri', style: 'width:100%;margin-top:18px', onclick: go }, 'Verificar'),
      h(
        'div',
        { style: 'text-align:center;margin-top:12px' },
        h(
          'a',
          {
            href: '#',
            onclick: e => {
              e.preventDefault();
              viewLogin();
            },
          },
          'Voltar',
        ),
      ),
      foot(),
    );
    code.focus();
  };

  // ---- 2b) código de 6 dígitos enviado por e-mail ---------------------------------------
  const viewOtp = d => {
    let ticket = d.otp_ticket,
      left = d.resend_in || 45,
      timer = null;
    const code = h('input', {
      placeholder: '000000',
      autocomplete: 'one-time-code',
      inputmode: 'numeric',
      maxlength: 7,
      'aria-label': 'Código de 6 dígitos',
      style: 'font-size:22px;letter-spacing:6px;text-align:center',
    });
    const stop = () => {
      if (timer) clearInterval(timer);
    };
    const again = () => {
      stop();
      viewLogin();
    };
    const resend = h('button', { type: 'button', class: 'btn', style: 'width:100%;margin-top:8px', disabled: true }, '');
    const paint = () => {
      resend.disabled = left > 0;
      resend.textContent = left > 0 ? 'Reenviar código em ' + left + ' s' : 'Reenviar código';
    };
    const tick = () => {
      left = Math.max(0, left - 1);
      paint();
    };
    timer = setInterval(() => {
      if (!document.body.contains(resend)) return stop();
      tick();
    }, 1000);
    paint();
    resend.onclick = async () => {
      resend.disabled = true;
      try {
        const r = await api('POST', '/api/login/otp/resend', { ticket });
        left = r.resend_in || 45;
        toast('Enviamos um novo código');
        code.value = '';
        code.focus();
      } catch (e) {
        if (e.data && e.data.restart) {
          toast(e.message, true);
          return again();
        }
        toast(e.message, true);
        left = 10;
      }
      paint();
    };
    const go = async () => {
      if (!/^\s*\d{3}\s?\d{3}\s*$/.test(code.value)) return toast('Digite os 6 números do código', true);
      try {
        stop();
        finish(await api('POST', '/api/login/otp', { ticket, code: code.value }));
      } catch (e) {
        if (e.data && e.data.restart) {
          toast(e.message, true);
          return again();
        }
        toast(e.message, true);
        code.select();
        stop();
        timer = setInterval(() => {
          if (!document.body.contains(resend)) return stop();
          tick();
        }, 1000);
      }
    };
    code.onkeydown = e => {
      if (e.key === 'Enter') go();
    };
    fill(
      card,
      top('Confira o seu e-mail', 'Enviamos um código de 6 dígitos para ' + (d.hint || 'o seu e-mail') + '. Ele vale por 5 minutos.'),
      field('Código', code),
      h('button', { class: 'btn pri', style: 'width:100%;margin-top:18px', onclick: go }, 'Entrar'),
      resend,
      h(
        'div',
        { style: 'text-align:center;margin-top:12px' },
        h(
          'a',
          {
            href: '#',
            onclick: e => {
              e.preventDefault();
              again();
            },
          },
          'Voltar',
        ),
      ),
      h('p', { class: 'hint', style: 'margin-top:12px' }, 'Não chegou? Veja a caixa de spam. Nunca informe este código a ninguém.'),
      foot(),
    );
    code.focus();
  };
  EXTRA._toOtp = viewOtp;

  // ---- 3) esqueci minha senha ----------------------------------------------------------
  const viewForgot = prefill => {
    const cap = captchaBox(cfg.captcha),
      id = h('input', { placeholder: 'usuário ou e-mail', value: (prefill || '').trim(), autocapitalize: 'none' });
    const send = h(
      'button',
      {
        class: 'btn pri',
        style: 'width:100%;margin-top:18px',
        onclick: async () => {
          if (!id.value.trim()) return toast('Informe seu usuário ou e-mail', true);
          send.disabled = true;
          try {
            const r = await api('POST', '/api/auth/forgot', { identifier: id.value, captcha: cap.value() });
            fill(
              card,
              top('Verifique seu e-mail'),
              h('p', {}, r.message),
              h('button', { class: 'btn', style: 'width:100%;margin-top:10px', onclick: () => viewLogin() }, 'Voltar ao login'),
              foot(),
            );
          } catch (e) {
            toast(e.message, true);
            if (cap.shown) await cap.reset();
            send.disabled = false;
          }
        },
      },
      'Enviar link',
    );
    id.onkeydown = cap.input.onkeydown = e => {
      if (e.key === 'Enter') send.click();
    };
    fill(
      card,
      top('Esqueci minha senha', 'Enviaremos um link, válido por 30 minutos, para o e-mail confirmado da sua conta.'),
      field('Usuário ou e-mail', id),
      cap.node,
      send,
      h(
        'div',
        { style: 'text-align:center;margin-top:12px' },
        h(
          'a',
          {
            href: '#',
            onclick: e => {
              e.preventDefault();
              viewLogin();
            },
          },
          'Voltar',
        ),
      ),
      h(
        'p',
        { class: 'hint', style: 'margin-top:12px' },
        'Sem e-mail cadastrado ou sem acesso a ele? Peça a um administrador para gerar um link de redefinição.',
      ),
      foot(),
    );
    if (cfg.reset.captcha) cap.show();
    id.focus();
  };
  EXTRA._toMfa = view2fa;
  viewLogin();
};

EXTRA.publicRoute = () => {
  const path = hashPath();
  if (!['reset', 'verify-email', 'auth/done'].includes(path)) return false;
  const q = hashQuery(),
    app = $app();
  app.replaceChildren();
  const card = h('div', { class: 'card' });
  app.append(h('div', { class: 'login' }, card));
  const top = t => [brandEl(true), h('h2', { style: 'margin:4px 0 6px;font-size:17px' }, t)];
  const toLogin = msg => {
    cleanUrl();
    S.user = null;
    EXTRA.login(msg);
  };
  const back = h('button', { class: 'btn', style: 'width:100%;margin-top:14px', onclick: () => toLogin() }, 'Ir para o login');

  if (path === 'verify-email') {
    const token = q.get('token') || '';
    cleanUrl();
    fill(card, top('Confirmando seu e-mail…'));
    api('POST', '/api/auth/verify-email', { token })
      .then(() =>
        fill(
          card,
          top('E-mail confirmado'),
          h('p', {}, 'Pronto! Agora você pode recuperar a senha por e-mail e entrar com o Google.'),
          back,
        ),
      )
      .catch(e => fill(card, top('Não foi possível confirmar'), h('p', {}, e.message), back));
    return true;
  }
  if (path === 'auth/done') {
    const x = q.get('x'),
      s = q.get('s'),
      e = q.get('e');
    cleanUrl();
    if (e) {
      toLogin(null);
      setTimeout(() => toast(e, true), 50);
      return true;
    }
    const mine = sessionStorage.getItem('tb_gstate');
    sessionStorage.removeItem('tb_gstate');
    if (!x || !s || s !== mine) {
      toLogin(null);
      setTimeout(() => toast('Esta tentativa de login com o Google não foi iniciada neste navegador; comece de novo.', true), 50);
      return true;
    }
    fill(card, top('Entrando com o Google…'));
    api('POST', '/api/auth/google/finish', { x })
      .then(async r => {
        if (r.need_2fa) {
          await EXTRA.login();
          return EXTRA._toMfa(r.mfa_ticket);
        }
        if (r.need_email_otp) {
          await EXTRA.login();
          return EXTRA._toOtp(r);
        }
        startSession(r);
        boot();
      })
      .catch(err => {
        toLogin(null);
        setTimeout(() => toast(err.message, true), 50);
      });
    return true;
  }
  // redefinir senha
  const token = q.get('token') || '';
  cleanUrl();
  fill(card, top('Criar nova senha'), h('p', { class: 'muted' }, 'Verificando o link…'));
  api('POST', '/api/auth/reset/check', { token })
    .then(chk => {
      if (!chk.valid)
        return fill(
          card,
          top('Link inválido ou expirado'),
          h('p', {}, 'Este link já foi usado ou passou de 30 minutos. Peça um novo em “Esqueci minha senha”.'),
          back,
        );
      const p1 = h('input', { type: 'password', autocomplete: 'new-password', placeholder: 'nova senha' }),
        p2 = h('input', { type: 'password', autocomplete: 'new-password', placeholder: 'repita a senha' }),
        code = h('input', {
          inputmode: 'numeric',
          autocomplete: 'one-time-code',
          placeholder: '000000 ou código de recuperação',
          maxlength: 16,
        });
      const rule = (ok, t) => h('li', { style: `color:${ok ? 'var(--ok, #0a7d4f)' : 'var(--muted)'}` }, (ok ? '✓ ' : '• ') + t),
        rules = h('ul', { class: 'hint', style: 'list-style:none;padding:0;margin:8px 0 0' });
      const paint = () =>
        fill(
          rules,
          rule(p1.value.length >= 10, '10 ou mais caracteres'),
          rule(/[a-z]/.test(p1.value) && /[A-Z]/.test(p1.value), 'letras maiúsculas e minúsculas'),
          rule(/\d/.test(p1.value), 'pelo menos um número'),
          rule(p1.value !== '' && p1.value === p2.value, 'as duas senhas iguais'),
        );
      p1.oninput = p2.oninput = paint;
      paint();
      const go = async () => {
        if (p1.value !== p2.value) return toast('As senhas não são iguais', true);
        try {
          await api('POST', '/api/auth/reset', { token, password: p1.value, code: code.value });
          toLogin('Senha alterada. Entre com a nova senha.');
        } catch (err) {
          toast(err.message, true);
          if (err.data && err.data.invalid_link) fill(card, top('Link inválido ou expirado'), h('p', {}, err.message), back);
        }
      };
      p2.onkeydown = code.onkeydown = e => {
        if (e.key === 'Enter') go();
      };
      fill(
        card,
        top('Criar nova senha'),
        field('Nova senha', p1),
        field('Repita a senha', p2),
        rules,
        chk.needs_code && field('Código da verificação em duas etapas', code),
        h('button', { class: 'btn pri', style: 'width:100%;margin-top:18px', onclick: go }, 'Salvar nova senha'),
        h('p', { class: 'hint', style: 'margin-top:10px' }, 'Por segurança, todas as sessões abertas serão encerradas.'),
      );
      p1.focus();
    })
    .catch(err => fill(card, top('Não foi possível verificar'), h('p', {}, err.message), back));
  return true;
};

window.addEventListener('hashchange', () => {
  if (!S.user && !EXTRA.publicRoute()) {
    /* mantém a tela atual */
  }
});
