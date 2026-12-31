/* Erros de formulário: a mensagem fica embaixo do campo que precisa mudar, e o foco vai para ele. */
import { asError } from './errors';
import { h } from './dom';
import { sentence } from './format';
import { toast } from './ui';

const CONTROL = 'input,select,textarea';
let seq = 0;

/** O campo do navegador: o próprio elemento ou o que está dentro dele (senhas e chaves têm uma caixa em volta). */
const control = (el: HTMLElement): HTMLElement => (el.matches(CONTROL) ? el : el.querySelector<HTMLElement>(CONTROL)!);

function clear(input: HTMLElement) {
  const err = document.getElementById(input.dataset.err!);
  if (err) err.remove();
  delete input.dataset.err;
  input.removeAttribute('aria-invalid');
  input.removeAttribute('aria-describedby');
}

/** Mostra o erro embaixo do campo e leva o foco para lá. Some quando a pessoa muda o valor. Sempre devolve false. */
function invalid(el: HTMLElement, message: string) {
  const input = control(el);
  for (
    let d = input.closest<HTMLDetailsElement>('details:not([open])');
    d;
    d = d.parentElement!.closest<HTMLDetailsElement>('details:not([open])')
  )
    d.open = true;
  // campo fora da vista (de outro modo do formulário): sem onde mostrar, a mensagem vai para o canto
  if (!input.offsetParent) return (toast(sentence(message), true), false);
  clear(input);
  const id = `erro-${++seq}`,
    box = input.closest('.fld');
  const err = h('div', { class: 'err field-err', id, role: 'alert' }, sentence(message));
  const after = el.closest('.secret') || input.closest('.secret') || input;
  if (box) box.append(err);
  else after.after(err);
  input.dataset.err = id;
  input.setAttribute('aria-invalid', 'true');
  input.setAttribute('aria-describedby', id);
  for (const type of ['input', 'change']) input.addEventListener(type, () => input.dataset.err === id && clear(input), { once: true });
  input.focus();
  input.scrollIntoView({ block: 'nearest' });
  return false;
}

/** Diz a cada campo o nome que o servidor usa para ele, para o erro voltar ao lugar certo: named({ name: campo }). */
function named(fields: Record<string, HTMLElement | null | undefined | false>) {
  for (const [name, el] of Object.entries(fields)) if (el) control(el).dataset.field = name;
  return fields;
}

/** Erro que o servidor ligou a um campo ({ field, value? }): mostra nele e devolve true. Sem o campo na tela, devolve false. */
function showInField(e: unknown) {
  const { field, value } = asError(e).data || {};
  if (!field) return false;
  const root = [...document.querySelectorAll('.modal')].pop() || document.getElementById('main') || document;
  const all = [...root.querySelectorAll(`[data-field="${CSS.escape(field)}"]`)],
    input = (value != null && all.find((x: any) => x.value.trim() === value)) || all[0];
  if (!input) return false;
  invalid(input as HTMLElement, asError(e).message);
  return true;
}

export { invalid, named, showInField };
