/* Entrada e saída: inicialização do painel, login e logout. */
import { asError } from './errors';
import { api, startSession } from './api';
import { h } from './dom';
import { brandEl, loadBrand, shell } from './layout';
import { render } from './router';
import { EXTRA, S } from './state';
import { field, toast } from './ui';

function logout(silent?: boolean) {
  if (!silent && (S.token || S.web)) api('POST', '/api/logout').catch(() => {});
  S.token = null;
  S.web = false;
  S.csrf = '';
  S.user = null;
  try {
    sessionStorage.removeItem('tb_token');
  } catch {
    /* ignore */
  }
  renderLogin();
}

function renderLogin() {
  if (EXTRA.login) return EXTRA.login();
  const app = document.getElementById('app');
  app!.replaceChildren();
  const u = h('input', { placeholder: 'usuário', autocomplete: 'username' }),
    p = h('input', { type: 'password', placeholder: 'senha', autocomplete: 'current-password' });
  const code = h('input', {
      placeholder: '000000 ou código de recuperação',
      autocomplete: 'one-time-code',
      inputmode: 'numeric',
      maxlength: 16,
    }),
    codeBox = h('div', { style: 'display:none' }, field('Código de verificação', code));
  const go = async () => {
    try {
      const r = await api('POST', '/api/login', { username: u.value, password: p.value, code: code.value });
      startSession(r);
      boot();
    } catch (e) {
      if (asError(e).data && asError(e).data.need_2fa) {
        codeBox.style.display = '';
        code.focus();
        if (code.value) toast(asError(e).message, true);
      } else toast(asError(e).message, true);
    }
  };
  p.onkeydown = code.onkeydown = e => {
    if (e.key === 'Enter') go();
  };
  app!.append(
    h(
      'div',
      { class: 'login' },
      h(
        'div',
        { class: 'card' },
        brandEl(true),
        S.brand.tagline && h('p', { class: 'muted mt0 mb2' }, S.brand.tagline),
        field('Usuário', u),
        field('Senha', p),
        codeBox,
        h('button', { class: 'btn pri w-full mt5', onclick: go }, 'Entrar'),
        S.brand.footer && h('div', { class: 'foot' }, S.brand.footer),
      ),
    ),
  );
  u.focus();
}

async function boot() {
  // Os três pedidos saem juntos: em fila, cada um custava uma viagem de rede antes da primeira tela
  const me = api('GET', '/api/me'),
    settings = api('GET', '/api/settings');
  me.catch(() => {});
  settings.catch(() => {});
  await loadBrand();
  if (EXTRA.publicRoute && EXTRA.publicRoute()) return;
  try {
    sessionStorage.removeItem('tb_token');
  } catch {
    /* ignore */
  } // resto de versões antigas, que guardavam o token no JavaScript
  try {
    S.user = await me;
    if (S.user!.csrf) {
      S.csrf = S.user!.csrf;
      S.web = true;
    } else if (!S.token) return renderLogin();
    if (!S.user!.must_2fa && !S.user!.client) S.settings = await settings;
  } catch {
    return renderLogin();
  }
  if (S.user!.must_2fa) return EXTRA.force2fa();
  shell();
  render();
  EXTRA.ready.forEach(fn => fn());
}

export { boot, logout };
