/* Chamadas à API do painel: sessão por cookie HttpOnly, token anti-CSRF, erros e downloads. */
import { logout } from './session.js';
import { S } from './state.js';
import { toast } from './ui.js';

// A sessão do navegador fica num cookie HttpOnly (o JavaScript não consegue lê-lo, então um XSS não leva o token embora); aqui só circula o token anti-CSRF.
const authHeaders = () => ({ ...(S.token ? { Authorization: 'Bearer ' + S.token } : {}), ...(S.csrf ? { 'X-TB-CSRF': S.csrf } : {}) });

const startSession = r => {
  S.web = true;
  S.csrf = r.csrf || '';
  S.user = r.user;
  try {
    sessionStorage.removeItem('tb_token');
  } catch {
    /* ignore */
  }
};

async function api(method, path, body) {
  const r = await fetch(path, {
    method,
    credentials: 'same-origin',
    headers: { 'Content-Type': 'application/json', 'X-TB-Client': 'web', ...authHeaders() },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  const ct = r.headers.get('content-type') || '';
  const data = ct.includes('json') ? await r.json() : await r.text();
  // Só a sessão vencida desloga. Um 401 de "senha atual incorreta" ou "código inválido" é erro do formulário, não da sessão.
  if (r.status === 401 && data && data.session_expired && (S.token || S.web)) {
    logout(true);
    throw new Error('sessão expirada');
  }
  if (!r.ok) {
    const e = new Error((data && data.error) || 'erro ' + r.status);
    e.data = data;
    throw e;
  }
  if (method !== 'GET') document.dispatchEvent(new CustomEvent('opshub:saved', { detail: { method, path } }));
  return data;
}

const act = async (fn, okMsg) => {
  try {
    const r = await fn();
    if (okMsg) toast(okMsg);
    return r;
  } catch (e) {
    toast(e.message, true);
  }
};

function saveBlob(blob, name) {
  const a = document.createElement('a');
  a.href = URL.createObjectURL(blob);
  a.download = name;
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 5000);
}

async function download(path, name) {
  try {
    const r = await fetch(path, { credentials: 'same-origin', headers: authHeaders() });
    if (!r.ok) throw new Error((await r.json()).error || 'falha');
    saveBlob(await r.blob(), name);
  } catch (e) {
    toast(e.message, true);
  }
}

const saveJson = (obj, name) => saveBlob(new Blob([JSON.stringify(obj, null, 2)], { type: 'application/json' }), name);
const saveText = (name, text) => saveBlob(new Blob([text], { type: 'text/plain' }), name);

export { act, api, authHeaders, download, saveJson, saveText, startSession };
