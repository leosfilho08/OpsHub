/* Chamadas à API do painel: sessão por cookie HttpOnly, token anti-CSRF, erros e downloads. */
import { asError } from './errors';
import { logout } from './session';
import { S } from './state';
import { showInField } from './form';
import { toast } from './ui';
import type { ApiError } from './types';

// A sessão do navegador fica num cookie HttpOnly (o JavaScript não consegue lê-lo, então um XSS não leva o token embora); aqui só circula o token anti-CSRF.
const authHeaders = () => ({ ...(S.token ? { Authorization: 'Bearer ' + S.token } : {}), ...(S.csrf ? { 'X-TB-CSRF': S.csrf } : {}) });

const startSession = (r: { csrf?: string; user: any }) => {
  S.web = true;
  S.csrf = r.csrf || '';
  S.user = r.user;
  try {
    sessionStorage.removeItem('tb_token');
  } catch {
    /* ignore */
  }
};

const writing = new Set<Promise<unknown>>(); // gravações que ainda não terminaram

type Method = 'GET' | 'POST' | 'PUT' | 'PATCH' | 'DELETE';

async function api<T = any>(method: Method, path: string, body?: unknown): Promise<T> {
  if (method === 'GET') return request(method, path, body);
  const sent = request(method, path, body);
  writing.add(sent);
  try {
    const data = await sent;
    document.dispatchEvent(new CustomEvent('opsteira:saved', { detail: { method, path } }));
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

const noAnswer = (e: Error): ApiError =>
  Object.assign(
    new Error(
      e.name === 'TimeoutError'
        ? 'o painel demorou demais para responder. A internet pode estar lenta; tente de novo'
        : 'sem conexão com o painel. Confira a internet e tente de novo',
    ),
    { offline: true },
  );

async function request(method: Method, path: string, body?: unknown): Promise<any> {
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
    const e: ApiError = new Error(
      (data && data.error) || `o painel não conseguiu responder (erro ${r.status}). Tente de novo em instantes`,
    );
    e.data = data;
    e.status = r.status;
    throw e;
  }
  return data;
}

/** Envia um arquivo inteiro como corpo do pedido. `onSent` recebe quantos bytes já foram. */
function upload(path: string, file: File, onSent: (sent: number) => void): Promise<any> {
  return new Promise((resolve, reject) => {
    const x = new XMLHttpRequest();
    x.open('POST', path);
    for (const [k, v] of Object.entries({ 'Content-Type': 'application/octet-stream', 'X-TB-Client': 'web', ...authHeaders() }))
      x.setRequestHeader(k, v);
    x.upload.onprogress = e => onSent(e.loaded);
    x.upload.onload = () => onSent(file.size);
    x.onerror = () => reject(new Error('o envio foi interrompido. Confira a internet e tente de novo'));
    x.onload = () => {
      let data: any = {};
      try {
        data = JSON.parse(x.responseText);
      } catch {
        /* resposta sem JSON: vale a mensagem padrão */
      }
      if (x.status < 300) return resolve(data);
      reject(Object.assign(new Error(data.error || `o painel não conseguiu responder (erro ${x.status})`), { data, status: x.status }));
    };
    x.send(file);
  });
}

/** Roda uma ação e mostra o erro no campo certo ou em um aviso. Devolve `undefined` se ela falhou. */
const act = async <T>(fn: () => T | Promise<T>, okMsg?: string | null): Promise<T | undefined> => {
  try {
    const r = await fn();
    if (okMsg) toast(okMsg);
    return r;
  } catch (e) {
    if (!showInField(e)) toast(asError(e).message, true);
  }
};

function saveBlob(blob: Blob, name: string) {
  const a = document.createElement('a');
  a.href = URL.createObjectURL(blob);
  a.download = name;
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 5000);
}

async function download(path: string, name: string) {
  try {
    const r = await fetch(path, { credentials: 'same-origin', headers: authHeaders() });
    if (!r.ok) throw new Error((await r.json()).error || 'falha');
    saveBlob(await r.blob(), name);
  } catch (e) {
    toast(asError(e).message, true);
  }
}

const saveJson = (obj: unknown, name: string) => saveBlob(new Blob([JSON.stringify(obj, null, 2)], { type: 'application/json' }), name);
const saveText = (name: string, text: string) => saveBlob(new Blob([text], { type: 'text/plain' }), name);

export { act, api, authHeaders, download, saveJson, saveText, startSession, upload, written };
