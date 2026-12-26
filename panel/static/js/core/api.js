/* Chamadas à API do painel: sessão por cookie HttpOnly, token anti-CSRF, erros e downloads. */
import { logout } from './session.js';
import { S } from './state.js';
import { showInField } from './form.js';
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

const writing = new Set(); // gravações que ainda não terminaram

async function api(method, path, body) {
  if (method === 'GET') return request(method, path, body);
  const sent = request(method, path, body);
  writing.add(sent);
  try {
    const data = await sent;
    document.dispatchEvent(new CustomEvent('opshub:saved', { detail: { method, path } }));
    return data;
  } finally {
    writing.delete(sent);
  }
}

/** Espera as gravações em andamento terminarem, no máximo `ms`. Quem salva em duas etapas começa a segunda logo depois da primeira. */
async function written(ms = 4000) {
  const limit = Date.now() + ms;
  while (writing.size && Date.now() < limit) await new Promise(done => setTimeout(done, 40));
}

const READ_LIMIT = 90000; // uma leitura que passa disso não volta mais; gravar pode demorar (deploy, backup) e não tem limite

const noAnswer = e =>
  Object.assign(
    new Error(
      e.name === 'TimeoutError'
        ? 'o painel demorou demais para responder. A internet pode estar lenta; tente de novo'
        : 'sem conexão com o painel. Confira a internet e tente de novo',
    ),
    { offline: true },
  );

async function request(method, path, body) {
  const r = await fetch(path, {
    method,
    signal: method === 'GET' ? AbortSignal.timeout(READ_LIMIT) : undefined,
    credentials: 'same-origin',
    headers: { 'Content-Type': 'application/json', 'X-TB-Client': 'web', ...authHeaders() },
    body: body === undefined ? undefined : JSON.stringify(body),
  }).catch(e => {
    throw noAnswer(e);
  });
  const ct = r.headers.get('content-type') || '';
  const data = ct.includes('json') ? await r.json() : await r.text();
  // Só a sessão vencida desloga. Um 401 de "senha atual incorreta" ou "código inválido" é erro do formulário, não da sessão.
  if (r.status === 401 && data && data.session_expired && (S.token || S.web)) {
    logout(true);
    throw new Error('sessão expirada');
  }
  if (!r.ok) {
    const e = new Error((data && data.error) || `o painel não conseguiu responder (erro ${r.status}). Tente de novo em instantes`);
    e.data = data;
    e.status = r.status;
    throw e;
  }
  return data;
}

const act = async (fn, okMsg) => {
  try {
    const r = await fn();
    if (okMsg) toast(okMsg);
    return r;
  } catch (e) {
    if (!showInField(e)) toast(e.message, true);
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

export { act, api, authHeaders, download, saveJson, saveText, startSession, written };
