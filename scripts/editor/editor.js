/* Editor de código do painel (CodeMirror 6). Compilado por scripts/build-editor.sh em panel/static/vendor/editor.js e aberto só quando uma tela
   de código aparece. Quem usa é panel/static/js/core/editor.js; as cores vêm das variáveis de panel/static/css/tokens.css. */
import { autocompletion, closeBrackets, closeBracketsKeymap, completionKeymap } from '@codemirror/autocomplete';
import { defaultKeymap, history, historyKeymap, indentWithTab } from '@codemirror/commands';
import { bracketMatching, foldGutter, foldKeymap, foldService, HighlightStyle, indentOnInput, indentUnit, StreamLanguage, syntaxHighlighting } from '@codemirror/language';
import { dockerFile } from '@codemirror/legacy-modes/mode/dockerfile';
import { javascript, json } from '@codemirror/legacy-modes/mode/javascript';
import { python } from '@codemirror/legacy-modes/mode/python';
import { shell } from '@codemirror/legacy-modes/mode/shell';
import { toml } from '@codemirror/legacy-modes/mode/toml';
import { yaml } from '@codemirror/legacy-modes/mode/yaml';
import { lintGutter, setDiagnostics } from '@codemirror/lint';
import { highlightSelectionMatches, openSearchPanel, search, searchKeymap } from '@codemirror/search';
import { Compartment, EditorState } from '@codemirror/state';
import {
  drawSelection,
  EditorView,
  highlightActiveLine,
  highlightActiveLineGutter,
  highlightSpecialChars,
  keymap,
  lineNumbers,
  placeholder,
} from '@codemirror/view';
import { tags as t } from '@lezer/highlight';

// no YAML e no TOML, o leitor chama de "atom" tanto o nome da chave quanto true e false: aqui cada um ganha a sua cor
const recolor = (mode, name) => ({
  ...mode,
  token: (stream, state) => {
    const kind = mode.token(stream, state);
    return kind === 'atom' ? name(stream) : kind;
  },
});
const MODES = {
  toml: recolor(toml, s => (s.string.trimStart().startsWith('[') ? 'heading' : 'atom')),
  yaml: recolor(yaml, () => 'propertyName'),
  json,
  javascript,
  python,
  shell,
  dockerfile: dockerFile,
};

const WORDS = {
  Find: 'Buscar',
  Replace: 'Trocar por',
  next: 'próximo',
  previous: 'anterior',
  all: 'todos',
  'match case': 'diferenciar maiúsculas',
  regexp: 'expressão regular',
  'by word': 'palavra inteira',
  replace: 'trocar',
  'replace all': 'trocar todos',
  close: 'fechar',
  'current match': 'resultado atual',
  'on line': 'na linha',
  'replaced match on line $': 'trocado na linha $',
  'replaced $ matches': '$ trocas feitas',
  'Go to line': 'Ir para a linha',
  go: 'ir',
  'Folded lines': 'Linhas recolhidas',
  'Unfolded lines': 'Linhas abertas',
  to: 'até',
  'folded code': 'código recolhido',
  unfold: 'abrir',
  'Fold line': 'Recolher',
  'Unfold line': 'Abrir',
  'Control character': 'Caractere de controle',
  Completions: 'Sugestões',
  Diagnostics: 'Problemas',
  'No diagnostics': 'Nenhum problema',
};

const colors = HighlightStyle.define([
  { tag: t.comment, color: 'var(--faint)', fontStyle: 'italic' },
  { tag: t.meta, color: 'var(--muted)' },
  { tag: [t.heading, t.keyword, t.operatorKeyword, t.modifier], color: 'var(--purple)', fontWeight: '600' },
  { tag: [t.propertyName, t.attributeName, t.definition(t.variableName), t.typeName], color: 'var(--blue)' },
  { tag: [t.string, t.special(t.string), t.regexp], color: 'var(--green)' },
  { tag: [t.number, t.bool, t.atom, t.null, t.escape], color: 'var(--amber)' },
  { tag: [t.standard(t.variableName), t.function(t.variableName)], color: 'var(--src-ci)' },
  { tag: t.invalid, color: 'var(--red)' },
]);

const theme = EditorView.theme({
  '&': { height: '100%', color: 'var(--text)', backgroundColor: 'transparent', fontSize: '12.5px' },
  '&.cm-focused': { outline: 'none' },
  '.cm-scroller': { fontFamily: 'var(--mono)', lineHeight: '20px' },
  '.cm-content': { padding: '10px 0', caretColor: 'var(--text)' },
  '.cm-line': { padding: '0 12px' },
  '.cm-gutters': { backgroundColor: 'var(--surface-2)', color: 'var(--faint)', borderRight: '1px solid var(--line)' },
  '.cm-lineNumbers .cm-gutterElement': { minWidth: '30px', padding: '0 4px 0 8px' },
  '.cm-activeLine': { backgroundColor: 'var(--hover)' },
  '.cm-activeLineGutter': { backgroundColor: 'var(--hover)', color: 'var(--text)' },
  '.cm-cursor': { borderLeftColor: 'var(--text)' },
  '&.cm-focused > .cm-scroller > .cm-selectionLayer .cm-selectionBackground, .cm-selectionBackground, .cm-content ::selection': {
    backgroundColor: 'color-mix(in srgb, var(--acc) 30%, transparent)',
  },
  '.cm-selectionMatch': { backgroundColor: 'var(--info-bg)' },
  '&.cm-focused .cm-matchingBracket': { backgroundColor: 'var(--info-bg)', outline: '1px solid var(--line2)' },
  '.cm-searchMatch': { backgroundColor: 'color-mix(in srgb, var(--amber) 28%, transparent)' },
  '.cm-searchMatch-selected': { backgroundColor: 'color-mix(in srgb, var(--amber) 55%, transparent)' },
  '.cm-foldPlaceholder': { backgroundColor: 'var(--neutral-bg)', color: 'var(--muted)', border: '0', padding: '0 6px' },
  '.cm-placeholder': { color: 'var(--faint)' },
  '.cm-panels': { backgroundColor: 'var(--surface-2)', color: 'var(--text)' },
  '.cm-panels.cm-panels-top': { borderBottom: '1px solid var(--line2)' },
  '.cm-panel.cm-search': { padding: '8px 36px 8px 10px', font: 'var(--t-sm)/1.6 var(--sans)' },
  '.cm-panel.cm-search label': { display: 'inline-flex', alignItems: 'center', gap: '4px', fontSize: 'var(--t-sm)', color: 'var(--muted)' },
  '.cm-panel.cm-search input[type=checkbox]': { width: 'auto', height: 'auto', margin: '0' },
  '.cm-panel.cm-search [name=close]': { color: 'var(--muted)', fontSize: '18px', width: '28px', height: '28px', cursor: 'pointer' },
  '.cm-textfield': {
    width: '200px',
    height: '28px',
    padding: '0 8px',
    border: '1px solid var(--line2)',
    borderRadius: 'var(--r-s)',
    background: 'var(--inp)',
    color: 'var(--text)',
    fontSize: 'var(--t-sm)',
  },
  '.cm-button': {
    height: '28px',
    padding: '0 10px',
    border: '1px solid var(--line2)',
    borderRadius: 'var(--r-s)',
    background: 'var(--surface)',
    color: 'var(--text)',
    fontSize: 'var(--t-sm)',
    cursor: 'pointer',
  },
  '.cm-tooltip': {
    border: '1px solid var(--line2)',
    borderRadius: 'var(--rs)',
    background: 'var(--raised)',
    color: 'var(--text)',
    boxShadow: 'var(--shadow-pop)',
    overflow: 'hidden',
  },
  '.cm-tooltip.cm-tooltip-autocomplete > ul': { fontFamily: 'var(--mono)', fontSize: '12.5px', maxHeight: '220px' },
  '.cm-tooltip.cm-tooltip-autocomplete > ul > li': { padding: '4px 10px' },
  '.cm-tooltip-autocomplete ul li[aria-selected]': { background: 'var(--acc-soft)', color: 'var(--text)' },
  '.cm-completionDetail': { color: 'var(--muted)', fontStyle: 'normal', fontFamily: 'var(--sans)' },
  '.cm-completionMatchedText': { textDecoration: 'none', fontWeight: '700' },
  '.cm-diagnostic': { padding: '6px 10px', fontSize: 'var(--t-sm)' },
  '.cm-diagnostic-error': { borderLeft: '3px solid var(--red)' },
  '.cm-lintRange-error': { backgroundImage: 'none', textDecoration: 'underline wavy var(--red) 1px', textUnderlineOffset: '3px' },
  '.cm-gutter-lint': { width: '14px' },
  '.cm-lint-marker': { width: '8px', height: '8px', margin: '6px 3px' },
  '.cm-lint-marker-error': { content: 'none', borderRadius: '50%', background: 'var(--red)' },
});

/** Dobra por título no TOML e por recuo no resto. */
const folds = lang =>
  foldService.of((state, from) => {
    const line = state.doc.lineAt(from),
      depth = s => s.search(/\S/);
    if (!line.text.trim() || (lang === 'toml' && !line.text.startsWith('['))) return null;
    let last = null;
    for (let n = line.number + 1; n <= state.doc.lines; n++) {
      const next = state.doc.line(n);
      if (!next.text.trim()) continue;
      if (lang === 'toml' ? next.text.startsWith('[') : depth(next.text) <= depth(line.text)) break;
      last = next;
    }
    return last && { from: line.to, to: last.to };
  });

/** Sugestões: `suggest(linhaAtéOCursor, linhasAnteriores)` devolve { from: colunas a trocar, options } ou null. */
const suggestions = suggest => context => {
  const line = context.state.doc.lineAt(context.pos),
    before = line.text.slice(0, context.pos - line.from),
    above = [];
  for (let n = 1; n < line.number; n++) above.push(context.state.doc.line(n).text);
  const r = suggest(before, above, context.explicit);
  return r && { from: line.from + r.from, options: r.options, validFor: r.validFor };
};

function create({ value, lang, label, readOnly, hint, suggest, onChange, onSave }) {
  const bad = new Compartment(),
    attrs = invalid => EditorView.contentAttributes.of({ 'aria-invalid': String(invalid) });
  const view = new EditorView({
    state: EditorState.create({
      doc: value,
      extensions: [
        lineNumbers(),
        lintGutter(),
        foldGutter({ openText: '▾', closedText: '▸' }),
        folds(lang),
        highlightSpecialChars(),
        history(),
        drawSelection(),
        EditorState.allowMultipleSelections.of(true),
        indentOnInput(),
        indentUnit.of('  '),
        bracketMatching(),
        closeBrackets(),
        highlightActiveLine(),
        highlightActiveLineGutter(),
        highlightSelectionMatches(),
        search({ top: true }),
        suggest ? autocompletion({ override: [suggestions(suggest)], icons: false }) : [],
        MODES[lang] ? StreamLanguage.define(MODES[lang]) : [],
        syntaxHighlighting(colors),
        theme,
        EditorState.phrases.of(WORDS),
        EditorState.readOnly.of(!!readOnly),
        hint ? placeholder(hint) : [],
        bad.of(attrs(false)),
        EditorView.contentAttributes.of({ 'aria-label': label, tabindex: '0', autocapitalize: 'off', autocorrect: 'off', spellcheck: 'false' }),
        keymap.of([
          { key: 'Mod-s', preventDefault: true, run: () => (onSave && onSave(), true) },
          ...closeBracketsKeymap,
          ...defaultKeymap,
          ...searchKeymap,
          ...historyKeymap,
          ...foldKeymap,
          ...completionKeymap,
          indentWithTab, // Esc e depois Tab sai do campo, para quem usa só o teclado
        ]),
        EditorView.updateListener.of(u => u.docChanged && onChange()),
      ],
    }),
  });
  const lineAt = n => view.state.doc.line(Math.min(Math.max(1, n), view.state.doc.lines));
  return {
    node: view.dom,
    read: () => view.state.doc.toString(),
    write: text => view.dispatch({ changes: { from: 0, to: view.state.doc.length, insert: text } }),
    focus: () => view.focus(),
    hasFocus: () => view.hasFocus,
    select: (from, to) => view.dispatch({ selection: { anchor: from, head: to ?? from }, scrollIntoView: true }),
    goTo: n => {
      const line = lineAt(n);
      view.dispatch({ selection: { anchor: line.from, head: line.to }, effects: EditorView.scrollIntoView(line.from, { y: 'center' }) });
      view.focus();
    },
    /** Coloca o texto no fim, com uma linha em branco antes, e deixa o cursor nele. */
    append: piece => {
      const now = view.state.doc.toString(),
        gap = !now.trim() || now.endsWith('\n\n') ? '' : now.endsWith('\n') ? '\n' : '\n\n',
        at = now.length;
      view.dispatch({ changes: { from: at, insert: gap + piece }, selection: { anchor: at + gap.length + piece.length }, scrollIntoView: true, userEvent: 'input' });
      view.focus();
    },
    /** [{ line, text }]: marca cada linha com problema. */
    problems: list => {
      const marks = list.filter(p => p.line).map(p => ({ from: lineAt(p.line).from, to: lineAt(p.line).to, severity: 'error', message: p.text }));
      view.dispatch(setDiagnostics(view.state, marks));
      view.dispatch({ effects: bad.reconfigure(attrs(list.length > 0)) });
    },
    find: () => (openSearchPanel(view), true),
    destroy: () => view.destroy(),
  };
}

window.OpsEditor = { create };
