/* Campo para chaves e tokens de outros serviços. */
// Não é um type="password" de propósito: o navegador preenche esses campos com a senha salva do painel (ignora autocomplete="off"),
// e a pessoa salvava a própria senha no lugar da chave sem perceber. Os caracteres ficam escondidos por CSS, com botão para conferir.
import { h } from './dom';

const MASKED = typeof CSS !== 'undefined' && CSS.supports('-webkit-text-security', 'disc');
let seq = 0;

/** Campo de senha com o botão Mostrar. O nó devolvido tem `value`, como um campo comum. */
type SecretField = HTMLDivElement & { value: string };

function secret({ saved = false, hint = '', placeholder = '', label = 'Chave', disabled = false } = {}): SecretField {
  const input = h('input', {
    type: MASKED ? 'text' : 'password',
    class: 'secret-in mono',
    name: `campo-${++seq}`,
    placeholder: saved ? `salvo${hint ? ' (' + hint + ')' : ''}. Preencha só para trocar` : placeholder,
    'aria-label': label,
    disabled,
  });
  const extras = {
    autocomplete: MASKED ? 'off' : 'new-password',
    autocapitalize: 'off',
    autocorrect: 'off',
    spellcheck: 'false',
    'data-lpignore': 'true',
    'data-1p-ignore': '',
    'data-bwignore': '',
    'data-form-type': 'other',
  };
  for (const [k, v] of Object.entries(extras)) input.setAttribute(k, v);
  const eye = h(
    'button',
    {
      type: 'button',
      class: 'btn sm',
      disabled,
      'aria-pressed': 'false',
      onclick: () => {
        const on = box.classList.toggle('show');
        if (!MASKED) input.type = on ? 'text' : 'password';
        eye.textContent = on ? 'Ocultar' : 'Mostrar';
        eye.setAttribute('aria-pressed', String(on));
      },
    },
    'Mostrar',
  );
  const box = h('div', { class: 'secret' }, input, eye) as SecretField;
  box.focus = () => input.focus();
  Object.defineProperty(box, 'value', {
    // o que o navegador preencheu sozinho não conta como digitado
    get: () => (input.matches(':autofill') ? '' : input.value.trim()),
    set: v => {
      input.value = v;
    },
  });
  return box;
}

export { secret };
