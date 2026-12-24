/* Componentes compartilhados: botões, selos, campos, menus, janelas, avisos e cópia para a área de transferência. */
import { h } from './dom.js';
import { LABEL } from './format.js';

function toast(msg, err) {
  const t = h('div', { class: 'toast' + (err ? ' err' : '') }, msg);
  document.getElementById('toasts').append(t);
  setTimeout(() => t.remove(), err ? 7000 : 3500);
}

const badge = (st, txt) => h('span', { class: 'badge b-' + st }, txt || LABEL[st] || st);

const chain = stages =>
  h(
    'span',
    { class: 'chain' },
    (stages || []).flatMap((s, i) => [
      i ? h('u', { class: s.status === 'pending' || s.status === 'skipped' ? '' : 'on' }) : null,
      h('i', { class: s.status, title: (s.label || s.name) + ': ' + (LABEL[s.status] || s.status) }),
    ]),
  );

// clicar no rótulo leva ao campo (o nome para o leitor de tela é posto por core/a11y.js)
const field = (label, input, cls) =>
  h('div', { class: cls || '' }, h('label', { onclick: () => input.focus && input.focus() }, label), input);

const empty = t => h('div', { class: 'empty' }, t);

// menu "⋯" para ações secundárias (details/summary: abre com Enter/Espaço; Esc ou clique fora fecha)
const menu = (label, ...items) =>
  h(
    'details',
    { class: 'menu' },
    h('summary', { class: 'btn sm', 'aria-label': label, title: label }, '⋯'),
    h('div', { class: 'menu-list' }, items),
  );

function modal(title, body, onOk, okLabel, cls) {
  const close = () => m.remove();
  const m = h(
    'div',
    {
      class: 'modal',
      onclick: e => {
        if (e.target === m && !onOk) close(); // com formulário aberto, um clique fora não joga fora o que foi digitado
      },
    },
    h(
      'div',
      { class: 'card ' + (cls || '') },
      h('h2', {}, title),
      body,
      h(
        'div',
        { class: 'row modal-foot', style: 'margin-top:16px;justify-content:flex-end' },
        h('button', { class: 'btn', onclick: close }, onOk ? 'Cancelar' : 'Fechar'),
        onOk &&
          h(
            'button',
            {
              class: 'btn pri',
              onclick: async e => {
                const b = e.currentTarget;
                b.disabled = true; // evita criar duas vezes com clique duplo
                b.setAttribute('aria-busy', 'true');
                try {
                  if ((await onOk()) !== false) close();
                } finally {
                  b.disabled = false;
                  b.removeAttribute('aria-busy');
                }
              },
            },
            okLabel || 'Salvar',
          ),
      ),
    ),
  );
  document.body.append(m);
  const first = m.querySelector('input,select');
  if (first) first.focus();
  return close;
}

// Pergunta de confirmação no próprio painel. Devolve uma promessa: true (confirmou) ou false (cancelou, Esc).
// Com `type`, a pessoa precisa digitar aquele texto; o valor digitado volta em vez de true.
function ask(message, { ok, type } = {}) {
  const [question, ...rest] = String(message).split(/(?<=[?.])\s+/);
  const verb = (question.match(/^(Remover|Apagar|Revogar|Parar|Publicar|Aplicar|Rotacionar|Ligar|Mostrar|Voltar|Rejeitar)\b/) || [])[0];
  const danger = /Remover|Apagar|Revogar|Rejeitar|DESTRÓI/.test(message);
  return new Promise(resolve => {
    const input = type && h('input', { 'aria-label': 'Digite para confirmar', autocomplete: 'off', placeholder: type });
    const done = value => {
      m.remove();
      resolve(value);
    };
    const confirmBtn = h(
      'button',
      { class: 'btn ' + (danger ? 'dan' : 'pri'), disabled: !!type, onclick: () => done(type ? input.value.trim() : true) },
      ok || verb || 'Continuar',
    );
    if (input) {
      input.oninput = () => (confirmBtn.disabled = input.value.trim() !== type);
      input.onkeydown = e => e.key === 'Enter' && !confirmBtn.disabled && confirmBtn.click();
    }
    const cancel = h('button', { class: 'btn', onclick: () => done(false) }, 'Cancelar');
    const m = h(
      'div',
      { class: 'modal' },
      h(
        'div',
        { class: 'card ask' },
        h('h2', {}, question),
        rest.length ? h('p', { class: 'muted' }, rest.join(' ')) : null,
        input,
        h('div', { class: 'row', style: 'margin-top:16px;justify-content:flex-end' }, cancel, confirmBtn),
      ),
    );
    document.body.append(m);
    (input || cancel).focus();
  });
}

const head = (title, sub, ...actions) =>
  h('div', { class: 'bar' }, h('div', { class: 'grow' }, h('h1', {}, title), sub && h('div', { class: 'muted' }, sub)), actions);

function decorateTables(root) {
  root.querySelectorAll('table').forEach(t => {
    const hs = [...t.querySelectorAll('thead th')].map(x => x.textContent);
    if (!hs.length) return;
    t.classList.add('rt');
    t.querySelectorAll('tbody tr').forEach(tr => [...tr.children].forEach((td, i) => td.setAttribute('data-label', hs[i] || '')));
  });
}

const kv = obj =>
  h(
    'div',
    { class: 'kv' },
    Object.entries(obj).flatMap(([k, v]) => [h('div', {}, k), h('div', {}, v == null || v === '' ? '—' : v)]),
  );

// Botão que se desliga sozinho enquanto a ação roda (sem clique duplo) e volta ao normal no fim.
const btn = (label, fn, cls, attrs) => {
  const b = h('button', { class: 'btn ' + (cls || ''), ...(attrs || {}) }, label);
  b.onclick = async () => {
    if (b.disabled) return;
    b.disabled = true;
    const old = b.textContent;
    b.textContent = '…';
    try {
      await fn();
    } finally {
      b.disabled = false;
      b.textContent = old;
    }
  };
  return b;
};

const sel = (opts, val, dis, label) =>
  h(
    'select',
    { disabled: !!dis, ...(label && { 'aria-label': label }) },
    opts.map(([v, l]) => h('option', { value: v, selected: String(v) === String(val) }, l)),
  );

const chk = (label, on, dis) => {
  const i = h('input', { type: 'checkbox', checked: !!on, style: 'width:auto', disabled: !!dis });
  return [h('label', { class: 'opt' }, i, h('span', {}, label)), i];
};

// O navegador só libera navigator.clipboard em https ou localhost; por IP na rede interna vale o jeito antigo.
function copyLegacy(text) {
  const t = h('textarea', { value: text, style: 'position:fixed;opacity:0', 'aria-hidden': 'true' });
  const back = document.activeElement;
  document.body.append(t);
  t.select();
  const ok = document.execCommand('copy');
  t.remove();
  if (back && back.focus) back.focus();
  return ok;
}

async function copy(text, okMsg = 'Copiado') {
  let ok = true;
  try {
    await navigator.clipboard.writeText(text);
  } catch {
    ok = copyLegacy(text);
  }
  toast(ok ? okMsg : 'Não foi possível copiar: selecione o texto e use Ctrl+C', !ok);
}

export { ask, badge, btn, chain, chk, copy, decorateTables, empty, field, head, kv, menu, modal, sel, toast };
