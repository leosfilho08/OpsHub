/* Preferências de exibição e acessibilidade. Cada escolha vira um atributo data-* no <html>; o visual fica todo em a11y.css. */
// O navegador guarda uma cópia (boot.js aplica antes do primeiro desenho) e a conta guarda a oficial, que vale em qualquer computador.
import { api } from './api.js';
import { S } from './state.js';

const DEFAULTS = {
  theme: 'dark',
  text: '100',
  font: 'normal',
  contrast: 'normal',
  spacing: 'normal',
  links: 'auto',
  focus: 'normal',
  motion: 'auto',
  effects: 'full',
  targets: 'normal',
  hv_btn: 'soft',
  hv_link: 'soft',
  hv_row: 'soft',
  hv_nav: 'soft',
  hv_color: 'brand',
  tips: 'on',
  tip_size: 'normal',
  tip_delay: 'short',
};

const read = key => {
  try {
    return localStorage.getItem(key);
  } catch {
    return null;
  }
};
const write = (key, value) => {
  try {
    localStorage.setItem(key, value);
  } catch {
    /* navegação privada: vale até fechar a aba */
  }
};

const clean = p => Object.fromEntries(Object.keys(DEFAULTS).map(k => [k, String((p && p[k]) || DEFAULTS[k])]));

function stored() {
  try {
    const saved = JSON.parse(read('tb_prefs'));
    if (saved) return clean(saved);
  } catch {
    /* conteúdo estragado: volta ao padrão */
  }
  // versões antigas guardavam só o tema e o modo leve
  return clean({ theme: read('tb_theme') || DEFAULTS.theme, effects: read('tb_lite') === '1' ? 'lite' : 'full' });
}

let current = stored(),
  timer = null;

const attr = k => 'data-' + k.replace('_', '-');

function paint() {
  const on = {};
  for (const [k, v] of Object.entries(current)) {
    if (v === DEFAULTS[k]) document.documentElement.removeAttribute(attr(k));
    else document.documentElement.setAttribute(attr(k), (on[attr(k)] = v));
  }
  return on;
}

function keep(owner) {
  write('tb_html', JSON.stringify(paint()));
  write('tb_prefs', JSON.stringify(current));
  if (owner) write('tb_prefs_user', owner);
}

const prefs = () => ({ ...current });

function setPrefs(changes) {
  current = clean({ ...current, ...changes });
  keep(S.user && S.user.username);
  if (!S.user) return;
  clearTimeout(timer);
  timer = setTimeout(() => api('PUT', '/api/me/prefs', current).catch(() => {}), 250); // sem rede, vale a cópia do navegador
}

// Chamada quando a pessoa entra: o que está na conta manda. Quem nunca escolheu não herda a tela de outra pessoa do mesmo computador.
async function adoptPrefs() {
  const user = S.user;
  if (user.prefs === undefined) user.prefs = (await api('GET', '/api/me').catch(() => ({}))).prefs;
  const owner = read('tb_prefs_user');
  if (user.prefs) current = clean(user.prefs);
  else if (owner && owner !== user.username) current = clean({});
  else return;
  keep(user.username);
}

paint();

export { DEFAULTS, adoptPrefs, prefs, setPrefs };
