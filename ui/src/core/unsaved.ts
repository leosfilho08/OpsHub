/* Avisa antes de sair de uma tela com mudança que ainda não foi salva.
   Vale sozinho para todo campo que tem um botão "Salvar" por perto (btn() marca esses botões com data-save). Só o que não é um campo comum,
   como o editor de código ou uma lista que ganha linhas, precisa avisar com edited(elemento). */
import { written } from './api';
import { ask } from './ui';

const FREE = '[type=search],[type=file],.search *,.modal *,[data-free],[data-free] *'; // buscas, janelas e telas que guardam rascunho
const CHECKS = /\/(preview|code|check|test|validate)$/; // endereços que só conferem o que foi digitado, sem gravar
const FIELD = 'input,select,textarea,.seg';
const EDITED = Symbol('editado');
const before = new WeakMap(); // valor do campo quando a pessoa chegou nele
const readers = new WeakMap(); // campos que não são do navegador: como ler o valor
const changed = new Map(); // elemento → valor de antes
const drafts = new Set<() => boolean>(); // quem guarda sozinho o que foi digitado: só fechar a aba perde

function value(el: any) {
  if (readers.has(el)) return readers.get(el)();
  if (el.matches('.seg')) return el.querySelector('.on')?.textContent;
  return /^(checkbox|radio)$/.test(el.type) ? el.checked : el.value;
}

/** O menor pedaço da tela que tem o elemento e um botão que salva. */
function formOf(el: Element) {
  let box = el.parentElement;
  while (box && box.id !== 'main' && !box.querySelector('[data-save]')) box = box.parentElement;
  return box && box.id !== 'main' ? box : null;
}

/** Há mudança que se perde ao trocar de tela? */
function unsaved() {
  for (const [el, old] of changed) if (!el.isConnected || value(el) === old) changed.delete(el);
  return changed.size > 0;
}

function note(el, old) {
  if (!changed.has(el) && !el.closest(FREE) && formOf(el)) changed.set(el, old);
}

/** Marca como mudado algo que não é um campo, como uma lista que perdeu uma linha. */
const edited = (el: Element) => (changed.delete(el), note(el, EDITED));

/** Acompanha um campo que não é do navegador. Chame changed() a cada mudança e clean() quando o valor atual passar a ser o salvo. */
function follow(el, read) {
  readers.set(el, read);
  const clean = () => (before.set(el, read()), changed.delete(el));
  clean();
  return { changed: () => note(el, before.get(el)), clean };
}

const keepsDraft = hasDraft => drafts.add(hasDraft);

/** Pode sair da tela? Pergunta só se houver algo a perder. */
async function mayLeave() {
  if (unsaved()) await written(); // clicou em Salvar e já saiu: a resposta diz se ainda há algo a perder
  if (removed || !unsaved()) return true;
  const yes = await ask('Sair sem salvar? O que você mudou nesta tela será perdido.', { ok: 'Sair sem salvar', cancel: 'Continuar aqui' });
  if (yes) changed.clear();
  return yes;
}

const fieldOf = (target: any) => (target.closest('label')?.control || target).closest(FIELD);
const arrive = (e: { target: any }) => {
  const el = fieldOf(e.target);
  if (el && !before.has(el)) before.set(el, value(el));
};
document.addEventListener('pointerdown', arrive, true);
document.addEventListener('focusin', arrive);
const touched = (e: { target: any }) => {
  const el = e.target.closest(FIELD);
  if (el) note(el, before.has(el) ? before.get(el) : EDITED);
};
document.addEventListener('input', touched);
document.addEventListener('change', touched);
document.addEventListener('click', e => (e.target as HTMLElement).closest('.seg') && touched(e));

// O que foi gravado deixa de contar: o formulário do botão clicado ou, numa opção que grava na hora, só ela.
let last: any = null;
let removed = false; // o item da tela acabou de ser apagado: a volta para a lista não pergunta
document.addEventListener(
  'click',
  e => {
    removed = false;
    const button = (e.target as HTMLElement).closest('#main button');
    if (button) last = button.matches('[data-save]') ? button : null;
  },
  true,
);
document.addEventListener('change', e => (last = e.target), true);
document.addEventListener('opsteira:saved', (e: CustomEventInit) => {
  const { method, path } = e.detail;
  removed = method === 'DELETE';
  if (!last || CHECKS.test(path)) return;
  for (const el of [...changed.keys()])
    if (last === el || formOf(el)?.contains(last)) {
      changed.delete(el);
      before.set(el, value(el));
    }
});

addEventListener('beforeunload', e => {
  if (unsaved() || [...drafts].some(has => has())) e.preventDefault();
});

export { edited, follow, keepsDraft, mayLeave, unsaved };
