/* Campo de código: cores, linhas numeradas, busca, sugestões e o erro na linha. O editor (vendor/editor.js, 0,14 MB) só é baixado quando um
   campo destes aparece; até chegar, ou se não chegar, o campo é uma caixa de texto comum com as mesmas funções. */
import { h, loadScript } from './dom';
import { icon } from './icons';
import { btn } from './ui';
import { follow } from './unsaved';

const LINE = 20; // altura de cada linha, igual a .codebox no CSS
const live = new Set<any>(); // editores abertos: os que saíram da tela são desligados quando outro abre

const nthLine = (text, n) => {
  const start = n > 1 ? text.split('\n', n - 1).join('\n').length + 1 : 0,
    end = text.indexOf('\n', start);
  return [start, end < 0 ? text.length : end];
};

/** Caixa de texto com as mesmas funções do editor. */
function plain({ value, label, readOnly, hint, onChange }) {
  const area = h(
    'textarea',
    { class: 'mono code', 'aria-label': label, spellcheck: 'false', wrap: 'off', readOnly, placeholder: hint, oninput: onChange },
    value,
  );
  return {
    node: area,
    read: () => area.value,
    write: text => ((area.value = text), onChange()),
    focus: () => area.focus(),
    hasFocus: () => document.activeElement === area,
    selection: () => [area.selectionStart, area.selectionEnd],
    goTo: n => {
      area.focus();
      area.setSelectionRange(...(nthLine(area.value, n) as [number, number]));
      area.scrollTop = Math.max(0, (n - 5) * LINE);
    },
    append: piece => {
      const now = area.value;
      area.value += (!now.trim() || now.endsWith('\n\n') ? '' : now.endsWith('\n') ? '\n' : '\n\n') + piece;
      area.scrollTop = area.scrollHeight;
      area.focus();
      onChange();
    },
    problems: list => area.setAttribute('aria-invalid', String(list.length > 0)),
  };
}

/**
 * value, label e lang: toml, yaml, json, javascript, python, shell ou dockerfile. onChange() roda a cada mudança e onSave() no Ctrl+S.
 * suggest(linhaAtéOCursor, linhasDeCima) devolve { from, options: [{ label, detail }] } ou null.
 * Devolve { node, read(), write(texto), clean() (o texto atual é o que está salvo), goTo(linha), append(texto), problems([{ line, text }]) }.
 */
interface CodeOptions {
  value?: string;
  label: string;
  lang: string;
  readOnly?: boolean;
  hint?: string;
  height?: number;
  suggest?: ((before: any, above: any, asked: any) => unknown) | null;
  onChange?: () => unknown;
  onSave?: () => unknown;
}

export function codeField({
  value = '',
  label,
  lang,
  readOnly = false,
  hint = '',
  height,
  suggest,
  onChange = () => {},
  onSave,
}: CodeOptions) {
  const typed = () => {
    if (edits) edits.changed();
    onChange();
  };
  const options = { value, label, lang, readOnly, hint, suggest, onChange: typed, onSave };
  let field: any = plain(options), // trocado pelo editor completo quando ele termina de carregar
    marked = [],
    edits;
  const box = h('div', { class: 'codebox', style: height ? `height:${height}px` : null }, field.node);
  const wide = on => {
    box.parentElement!.classList.toggle('code-wide', on);
    full.setAttribute('aria-pressed', String(on));
    full.replaceChildren(icon(on ? 'shrink' : 'expand'), on ? 'Sair da tela cheia' : 'Tela cheia');
  };
  const find = btn('Buscar', () => field.find(), 'sm ghost', { icon: 'search', hidden: true }),
    full = h('button', {
      type: 'button',
      class: 'btn sm ghost',
      'aria-pressed': 'false',
      onclick: () => wide(!node.classList.contains('code-wide')),
    });
  const keys = h(
    'span',
    { class: 'hint', hidden: true },
    readOnly ? '' : 'Ctrl+F busca, Ctrl+espaço sugere. Esc e depois Tab sai do campo.',
  );
  const node = h('div', { class: 'code-field' }, box, h('div', { class: 'code-foot' }, keys, h('span', { class: 'row' }, find, full)));
  wide(false);
  node.addEventListener('keydown', e => {
    if (e.key !== 'Escape' || !node.classList.contains('code-wide') || e.defaultPrevented) return;
    e.stopPropagation();
    wide(false);
  });
  edits = follow(node, () => field.read());
  loadScript('/vendor/editor.js')!
    .then(() => {
      live.forEach(e => e.node.isConnected || (e.destroy(), live.delete(e)));
      const focused = field.hasFocus(),
        [from, to] = field.selection();
      const rich = window.OpsEditor.create({ ...options, value: field.read() });
      box.replaceChildren(rich.node);
      field = rich;
      live.add(rich);
      if (marked.length) rich.problems(marked);
      if (focused) {
        rich.focus();
        rich.select(from, to);
      }
      find.hidden = keys.hidden = false;
    })
    .catch(() => {}); // sem o editor, a caixa de texto continua valendo
  return {
    node,
    read: () => field.read(),
    write: text => field.write(text),
    clean: () => edits.clean(),
    goTo: n => field.goTo(n),
    append: piece => field.append(piece),
    problems: list => {
      marked = list;
      field.problems(list);
    },
  };
}
