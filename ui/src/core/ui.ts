/* Componentes compartilhados do Design System (OPSTEIRA_DESIGN_SYSTEM.md). Tabelas ficam em table.js e credenciais em credential.js. */
import { edges } from './edges';
import { h } from './dom';
import { LABEL, outcome, outcomeText } from './format';
import { icon, stateIcon } from './icons';
import { linked } from './places';
import type { Attrs, Deployment, Kid, Stage, Tone } from './types';

type Run = (e?: any) => unknown;
type Option = readonly any[]; // [valor, texto]

function toast(msg: Kid, err?: boolean) {
  const t = h('div', { class: 'toast' + (err ? ' err' : '') }, icon(err ? 'bad' : 'ok'), h('span', {}, linked(msg)));
  document.getElementById('toasts')!.append(t);
  setTimeout(() => t.remove(), err ? 7000 : 3500);
}

function badge(st: string, txt?: Kid): HTMLSpanElement;
function badge(...pair: string[]): HTMLSpanElement;
function badge(st: string, txt?: Kid) {
  return h('span', { class: 'badge b-' + st }, txt || LABEL[st] || st);
}

/** O resultado de uma publicação: verde só quando nenhuma etapa ficou em aviso. */
const resultBadge = (d: Deployment) => badge(outcome(d), outcomeText(d));

// etapas de um pipeline em miniatura; o texto completo vai para a dica e para o leitor de tela
const chain = (stages?: Stage[]) => {
  const say = (s: Stage) => (s.label || s.name) + ': ' + (LABEL[s.status] || s.status);
  return h(
    'span',
    { class: 'chain', role: 'img', 'aria-label': (stages || []).map(say).join('; ') },
    (stages || []).map(s => h('i', { class: s.status, title: say(s) })),
  );
};

// clicar no rótulo leva ao campo (o nome para o leitor de tela é posto por core/a11y.js)
const field = (label: Kid, input: any, cls?: string, hint?: Kid) =>
  h(
    'div',
    { class: 'fld ' + (cls || '') },
    h('label', { onclick: () => input.focus && input.focus() }, label),
    input,
    hint && h('div', { class: 'hint' }, hint),
  );

// Nada para mostrar: título, explicação e o próximo passo
const empty = (title: Kid, text?: Kid, ...actions: Kid[]) =>
  h(
    'div',
    { class: 'empty' },
    text ? [h('b', {}, title), h('p', {}, linked(text))] : h('p', {}, title),
    actions.some(Boolean) && h('div', { class: 'row' }, actions),
  );

/** Texto com ícone de estado na frente. kind: ok, warn, bad, info ou muted. */
const MARK = {
  ok: ['check', 't-ok'],
  warn: ['warn', 't-warn'],
  bad: ['x', 't-bad'],
  info: ['info', 'muted'],
  muted: ['minus', 'muted'],
  next: ['next', 'muted'],
};
const mark = (kind: keyof typeof MARK, ...text: Kid[]) => {
  const [name, cls] = MARK[kind];
  return h('span', { class: 'mark' }, h('span', { class: cls }, icon(name)), h('span', {}, text));
};

/** Link para fora do painel, sempre em outra aba. */
const ext = (href: string, text: Kid, cls?: string) =>
  h('a', { class: 'ext ' + (cls || ''), href, target: '_blank', rel: 'noopener noreferrer' }, text, icon('external'));

/** Barra de progresso ou de uso, de 0 a 100. */
const meter = (pct: number, label: string, kind?: string) =>
  h(
    'div',
    {
      class: 'pbar ' + (kind || ''),
      role: 'progressbar',
      'aria-label': label,
      'aria-valuenow': Math.round(pct),
      'aria-valuemin': 0,
      'aria-valuemax': 100,
    },
    h('i', { style: `width:${Math.max(0, Math.min(100, pct))}%` }),
  );

const skeleton = (lines = 3) =>
  h(
    'div',
    { class: 'skel', role: 'status', 'aria-label': 'Carregando' },
    Array.from({ length: lines }, () => h('i')),
  );

const ALERT_ICON = { ok: 'ok', warn: 'warn', bad: 'bad', info: 'info' };
const STEP_ICON: Record<string, string> = { done: 'check', failed: 'x' };
const STEP_SAY: Record<string, string> = { done: ': feito', running: ': em andamento', failed: ': parou aqui', pending: ': falta' };
/** Etapas de uma tarefa, uma por linha. state: done, running, failed ou pending; note é opcional. */
const stepList = (list: { label: Kid; state: string; note?: Kid }[]) =>
  h(
    'ol',
    { class: 'steps' },
    list.map(s =>
      h(
        'li',
        { class: s.state },
        h('i', { 'aria-hidden': 'true' }, STEP_ICON[s.state] && icon(STEP_ICON[s.state])),
        h('span', {}, s.label, h('span', { class: 'sr-only' }, STEP_SAY[s.state])),
        s.note && h('span', { class: 'hint' }, s.note),
      ),
    ),
  );

/** Aviso dentro da página. kind: ok, warn, bad ou info. */
const alertBox = (kind: Tone, title: Kid, text?: Kid, ...actions: Kid[]) =>
  h(
    'div',
    { class: 'alert ' + kind, role: kind === 'bad' ? 'alert' : 'note' },
    icon(ALERT_ICON[kind]),
    h('div', { class: 'grow' }, h('b', {}, title), text && h('p', {}, linked(text))),
    actions.some(Boolean) && h('div', { class: 'row' }, actions),
  );

/** Seção de configurações: título e explicação de um lado, conteúdo do outro, sem caixa. */
const section = (title: Kid, sub?: Kid, ...body: Kid[]) =>
  h(
    'section',
    { class: 'sect' },
    h('div', { class: 'sect-t' }, h('h2', {}, title), sub && h('p', {}, sub)),
    h('div', { class: 'sect-b' }, body),
  );

/** Faixa de indicadores: [nome, valor, detalhe, classe (ok, warn, bad), endereço] */
const kpis = (label: string, items: any[], cls = '') =>
  h(
    'section',
    { class: 'card kpis' + cls, 'aria-label': label },
    items
      .filter(Boolean)
      .map(([name, value, sub, cls, href]) =>
        h(
          href ? 'a' : 'div',
          { class: 'k ' + (cls || ''), href },
          h('b', {}, value ?? '—'),
          h('span', {}, name),
          sub && h('small', {}, sub),
        ),
      ),
  );

/** Abas com endereço próprio: [endereço, nome, contagem]; null vira um separador. */
const tabsNav = (label: string, items: any[], current: string) =>
  edges(
    h(
      'nav',
      { class: 'tabs', 'aria-label': label },
      items.map(t =>
        t === null
          ? h('span', { class: 'sep', 'aria-hidden': 'true' })
          : h(
              'a',
              { href: t[0], class: t[0] === current ? 'on' : '' },
              t[1],
              t[2] != null && t[2] !== '' && h('span', { class: 'cnt' }, t[2]),
            ),
      ),
    ),
  );

/** Grupo de botões em que só um fica ligado (filtros e modos). */
function segments(label: string, options: readonly Option[], value: any, onPick: (value: any) => unknown) {
  const box = h(
    'div',
    { class: 'seg', role: 'group', 'aria-label': label },
    options.map(([v, text]) =>
      h(
        'button',
        {
          type: 'button',
          class: v === value ? 'on' : '',
          'aria-pressed': String(v === value),
          onclick: (e: any) => {
            box.querySelectorAll('button').forEach(b => {
              b.classList.toggle('on', b === e.currentTarget);
              b.setAttribute('aria-pressed', String(b === e.currentTarget));
            });
            onPick(v);
          },
        },
        text,
      ),
    ),
  );
  return box;
}

const iconBtn = (name: string, label: string, fn: Run, cls?: string) =>
  h('button', { type: 'button', class: 'btn icon ghost ' + (cls || ''), 'aria-label': label, title: label, onclick: fn }, icon(name));

interface ItemOptions {
  danger?: boolean;
  disabled?: boolean;
  href?: string;
  title?: string | null;
  cls?: string;
}

/** Item de menu: ícone, texto e ação. */
const item = (name: string, label: Kid, fn?: Run | null, { danger, disabled, href, title, cls = '' }: ItemOptions = {}) =>
  href
    ? h('a', { class: 'btn ' + cls, href, target: /^https?:/.test(href) ? '_blank' : null, rel: 'noopener', title }, icon(name), label)
    : h(
        'button',
        { type: 'button', class: 'btn ' + cls + (danger ? ' dan' : ''), disabled: !!disabled, title, onclick: fn },
        icon(name),
        label,
      );

const divider = () => h('hr');

// A lista sai do fluxo (position: fixed) para não ser cortada pela rolagem da tabela, e abre para cima se faltar espaço embaixo
function placeMenu(box: HTMLElement) {
  const list = box.lastElementChild as HTMLElement,
    r = box.firstElementChild!.getBoundingClientRect(),
    z = Number(getComputedStyle(document.body).zoom) || 1;
  Object.assign(list.style, { position: 'fixed', right: 'auto', bottom: 'auto', left: '0', top: '0' });
  const m = list.getBoundingClientRect(),
    below = r.bottom + 4 + m.height <= innerHeight - 8;
  list.style.top = Math.max(8, below ? r.bottom + 4 : r.top - 4 - m.height) / z + 'px';
  list.style.left = Math.max(8, r.right - m.width) / z + 'px';
}
addEventListener(
  'scroll',
  e =>
    document.querySelectorAll<HTMLDetailsElement>('details.menu[open]').forEach(d => {
      if (!d.contains(e.target as Node)) d.open = false;
    }),
  { capture: true, passive: true },
);

// Peça comum dos dois menus (details/summary: abre com Enter ou Espaço; Esc, clique fora ou rolagem fecham)
function menuBox(cls: string, summary: HTMLElement, items: Kid[]) {
  const list = h('div', { class: 'menu-list' }, items);
  if (!list.querySelector('.btn')) return null;
  list.addEventListener('click', e => {
    if ((e.target as HTMLElement).closest('.btn')) box.open = false;
  });
  const box = h('details', { class: cls, ontoggle: () => box.open && placeMenu(box) }, summary, list);
  return box;
}

/** Menu de uma linha ou item de lista: só os três pontos, porque o contexto está ao lado. */
const menu = (label: string, ...items: Kid[]) =>
  menuBox('menu', h('summary', { class: 'btn icon sm ghost', 'aria-label': label, title: label }, icon('dots')), items);

/** As etapas em miniatura; o toque (ou Enter) abre a lista com o nome e o resultado de cada uma. */
const chainMenu = (label: string, stages: Stage[], href: string) =>
  menuBox('menu steps-menu', h('summary', { 'aria-label': label, title: 'Ver o nome e o resultado de cada etapa' }, chain(stages)), [
    h(
      'ul',
      {},
      stages.map(s =>
        h(
          'li',
          {},
          h('span', { class: 'st-' + s.status }, stateIcon(s.status, 15)),
          h('span', { class: 'grow' }, s.label || s.name),
          h('span', { class: 'hint' }, LABEL[s.status] || s.status),
        ),
      ),
    ),
    divider(),
    item('logs', 'Ver etapas e log', null, { href }),
  ]);

/** Menu do cabeçalho de uma tela ou seção: botão com nome e seta. */
const menuBtn = (text: Kid, ...items: Kid[]) => menuBox('menu named', h('summary', { class: 'btn' }, text, icon('down')), items);

// Botão que confirma uma janela: desliga e mostra o andamento enquanto a ação roda, sem criar duas vezes com clique duplo
async function hold(b: HTMLButtonElement, fn: Run) {
  if (b.disabled) return;
  const focused = document.activeElement === b;
  b.disabled = true;
  b.setAttribute('aria-busy', 'true');
  try {
    return await fn();
  } finally {
    b.disabled = false;
    b.removeAttribute('aria-busy');
    if (focused && b.isConnected && document.activeElement === document.body) b.focus({ preventScroll: true });
  }
}

function modal(title: Kid, body: Kid, onOk?: Run | null, okLabel?: Kid, cls?: string) {
  const close = () => m.remove();
  const m = h(
    'div',
    {
      class: 'modal',
      onclick: (e: any) => {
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
        { class: 'modal-foot' },
        h('button', { class: 'btn', 'data-esc': '', onclick: close }, onOk ? 'Cancelar' : 'Fechar'),
        onOk &&
          h(
            'button',
            { class: 'btn pri', onclick: (e: any) => hold(e.currentTarget, onOk).then(r => r !== false && close()) },
            okLabel || 'Salvar',
          ),
      ),
    ),
  );
  document.body.append(m);
  const first = m.querySelector<HTMLElement>('input:not([type=checkbox],[type=radio]),select,textarea');
  if (first) first.focus();
  return close;
}

/** Painel lateral para editar um item sem sair da lista. `foot` são os botões; sem ele, só o de fechar. */
function drawer(title: Kid, sub: Kid, body: Kid, { onOk, okLabel, foot }: { onOk?: Run; okLabel?: Kid; foot?: Kid } = {}) {
  const close = () => m.remove();
  const m = h(
    'div',
    {
      class: 'modal drawer',
      onclick: (e: any) => {
        if (e.target === m && !onOk) close(); // com chaves: devolver false cancelaria os cliques em caixas e opções lá dentro
      },
    },
    h(
      'div',
      { class: 'card' },
      h(
        'div',
        { class: 'dw-h' },
        h('div', { class: 'grow' }, h('h2', {}, title), sub && h('div', { class: 'hint' }, sub)),
        iconBtn('x', 'Fechar', close, 'sm'),
      ),
      h('div', { class: 'dw-b' }, body),
      h(
        'div',
        { class: 'modal-foot' },
        foot,
        h('button', { class: 'btn', 'data-esc': '', onclick: close }, onOk ? 'Cancelar' : 'Fechar'),
        onOk &&
          h(
            'button',
            { class: 'btn pri', onclick: (e: any) => hold(e.currentTarget, onOk).then(r => r !== false && close()) },
            okLabel || 'Salvar',
          ),
      ),
    ),
  );
  document.body.append(m);
  return close;
}

// Pergunta de confirmação no próprio painel. Devolve uma promessa: true (confirmou) ou false (cancelou, Esc).
// Com `type`, a pessoa precisa digitar aquele texto; o valor digitado volta em vez de true.
function ask(message: string, { ok, cancel: no = 'Cancelar', type }: { ok?: string; cancel?: string; type?: string } = {}): Promise<any> {
  const [question, ...rest] = String(message).split(/(?<=[?.])\s+/);
  const verb = (question.match(
    /^(Remover|Excluir|Apagar|Revogar|Desativar|Encerrar|Desligar|Descartar|Reiniciar|Redefinir|Parar|Publicar|Aplicar|Rotacionar|Ligar|Mostrar|Voltar|Rejeitar)\b/,
  ) || [])[0];
  const danger = /Remover|Excluir|Apagar|Revogar|Rejeitar|Desativar|Encerrar|DESTRÓI/.test(message);
  return new Promise(resolve => {
    const input = type ? h('input', { 'aria-label': 'Digite para confirmar', autocomplete: 'off', placeholder: type }) : null;
    const done = value => {
      m.remove();
      resolve(value);
    };
    const confirmBtn = h(
      'button',
      { class: 'btn ' + (danger ? 'dan solid' : 'pri'), disabled: !!type, onclick: () => done(input ? input.value.trim() : true) },
      ok || verb || 'Continuar',
    );
    if (input) {
      input.oninput = () => (confirmBtn.disabled = input.value.trim() !== type);
      input.onkeydown = e => {
        if (e.key === 'Enter' && !confirmBtn.disabled) confirmBtn.click();
      };
    }
    const cancel = h('button', { class: 'btn', 'data-esc': '', onclick: () => done(false) }, no);
    const m = h(
      'div',
      { class: 'modal' },
      h(
        'div',
        { class: 'card ask' },
        h('h2', {}, question),
        rest.length ? h('p', { class: 'muted' }, rest.join(' ')) : null,
        input,
        h('div', { class: 'modal-foot' }, cancel, confirmBtn),
      ),
    );
    document.body.append(m);
    (input || cancel).focus();
  });
}

/** Caminho de volta em telas internas: [[endereço, nome], …]; o último item é a própria tela. */
const crumbs = (...path: [href: string | null, name: Kid][]) =>
  h(
    'nav',
    { class: 'crumbs', 'aria-label': 'Caminho' },
    path.flatMap(([href, name], i) => [i > 0 && icon('next'), href ? h('a', { href }, name) : h('span', { 'aria-current': 'page' }, name)]),
  );

const head = (title: Kid, sub?: Kid, ...actions: Kid[]) => {
  const list = actions.flat(3 as 1).filter(Boolean);
  return h(
    'header',
    { class: 'bar' },
    h('div', { class: 'grow' }, h('h1', {}, title), sub && h('div', { class: 'muted' }, sub)),
    list.length > 0 && h('div', { class: 'acts' }, list),
  );
};

function decorateTables(root: ParentNode) {
  root.querySelectorAll('table').forEach(t => {
    const hs = [...t.querySelectorAll('thead th')].map(x => x.textContent);
    if (!hs.length) return;
    t.classList.add('rt');
    t.querySelectorAll('tbody tr').forEach(tr => [...tr.children].forEach((td, i) => td.setAttribute('data-label', hs[i] || '')));
  });
}

/** Chave liga e desliga com título e explicação. Devolve [linha, campo]. */
const toggle = (title: Kid, hint: Kid, checked: unknown, attrs?: Attrs): [HTMLLabelElement, HTMLInputElement] => {
  const input = h('input', { type: 'checkbox', checked: !!checked, ...attrs });
  return [
    h(
      'label',
      { class: 'switch' },
      input,
      h('span', { class: 'sw' }),
      h('span', {}, h('b', {}, title), hint && h('span', { class: 'hint block' }, hint)),
    ),
    input,
  ];
};

const kv = (obj: Record<string, Kid>) =>
  h(
    'div',
    { class: 'kv' },
    Object.entries(obj).flatMap(([k, v]) => [h('div', {}, k), h('div', {}, v == null || v === '' ? '—' : v)]),
  );

/** Botão que se desliga sozinho enquanto a ação roda (sem clique duplo). `attrs.icon` põe um ícone antes do texto. */
const btn = (label: string, fn: Run, cls?: string, { icon: name, ...attrs }: Record<string, any> = {}) =>
  h(
    'button',
    {
      type: 'button',
      class: 'btn ' + (cls || ''),
      'data-save': /^Salvar\b/.test(label),
      ...attrs,
      onclick: (e: any) => hold(e.currentTarget, fn),
    },
    name && icon(name),
    label,
  );

const sel = (opts: readonly Option[], val?: unknown, dis?: unknown, label?: string) =>
  h(
    'select',
    { disabled: !!dis, ...(label && { 'aria-label': label }) },
    opts.map(([v, l]) => h('option', { value: v, selected: String(v) === String(val) }, l)),
  );

const chk = (label: Kid, on?: unknown, dis?: unknown): [HTMLLabelElement, HTMLInputElement] => {
  const i = h('input', { type: 'checkbox', checked: !!on, disabled: !!dis });
  return [h('label', { class: 'opt' }, i, h('span', {}, label)), i];
};

// O navegador só libera navigator.clipboard em https ou localhost; por IP na rede interna vale o jeito antigo.
function copyLegacy(text: string) {
  const t = h('textarea', { value: text, style: 'position:fixed;opacity:0', 'aria-hidden': 'true' });
  const back = document.activeElement as HTMLElement | null;
  document.body.append(t);
  t.select();
  const ok = document.execCommand('copy');
  t.remove();
  if (back && back.focus) back.focus();
  return ok;
}

async function copy(text: string, okMsg = 'Copiado') {
  let ok = true;
  try {
    await navigator.clipboard.writeText(text);
  } catch {
    ok = copyLegacy(text);
  }
  toast(ok ? okMsg : 'Não foi possível copiar: selecione o texto e use Ctrl+C', !ok);
}

export {
  alertBox,
  ask,
  badge,
  btn,
  chain,
  chainMenu,
  chk,
  copy,
  crumbs,
  decorateTables,
  divider,
  drawer,
  empty,
  ext,
  field,
  head,
  hold,
  iconBtn,
  item,
  kpis,
  kv,
  mark,
  menu,
  menuBtn,
  meter,
  modal,
  resultBadge,
  section,
  segments,
  sel,
  skeleton,
  stepList,
  tabsNav,
  toast,
  toggle,
};
