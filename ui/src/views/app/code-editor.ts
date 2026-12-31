/* Editor do código da pipeline: conferência enquanto digita, o erro na linha certa e exemplos prontos. Na aplicação e na Pipeline padrão. */
import { asError } from '../../core/errors';
import { api } from '../../core/api';
import { fill, h } from '../../core/dom';
import { codeField } from '../../core/editor';
import { count } from '../../core/format';
import { badge, item, menuBtn } from '../../core/ui';
import { PRESETS } from './stage-editor';
import { tomlWords } from './toml-words';

const quote = v => JSON.stringify(v);

/** Uma etapa extra escrita em TOML. */
const stageCode = s =>
  [
    '[[stage]]',
    `name = ${quote(s.name)}`,
    `image = ${quote(s.image)}`,
    `command = ${quote(s.command)}`,
    ...(s.allow_failure ? ['allow_failure = true'] : []),
    '',
  ].join('\n');

/**
 * url: quem confere o código. onValid(resposta) roda quando ele está certo; emptyText é a frase de quando está vazio. words: o que sugerir.
 * describe(resposta) escreve a frase acima do editor. Devolve { node, read(), write(texto), clean(), check() }.
 */
interface CodeEditorOptions {
  url: string;
  label: string;
  readOnly?: boolean;
  emptyText?: string;
  words: any;
  describe: (answer: any) => any;
  onSave?: () => unknown;
  onValid?: (answer: any) => unknown;
}

function codeEditor(text, { url, label, readOnly, emptyText, words, describe, onSave, onValid = () => {} }: CodeEditorOptions) {
  let timer,
    turn = 0;
  const result = h('div', { class: 'code-r', role: 'status' });
  const check = async () => {
    clearTimeout(timer);
    const mine = ++turn,
      code = field.read();
    if (!code.trim() && emptyText) {
      field.problems([]);
      fill(result, h('span', { class: 'hint' }, emptyText));
      return { ok: true, empty: true };
    }
    let r;
    try {
      r = await api('POST', url, { code });
    } catch (e) {
      if (mine === turn) fill(result, h('span', { class: 't-bad' }, asError(e).message));
      return null;
    }
    if (mine !== turn) return r;
    field.problems(r.problems);
    if (r.ok) {
      fill(result, badge('success', 'válido'), ' ', describe(r));
      onValid(r);
    } else fill(result, badge('failed', count(r.problems.length, 'erro', 'erros')), problemList(r.problems, field.goTo));
    return r;
  };
  const field = codeField({
    value: text,
    label,
    lang: 'toml',
    readOnly,
    suggest: words && tomlWords(words),
    onSave,
    onChange: () => {
      clearTimeout(timer);
      turn++;
      timer = setTimeout(check, 350);
    },
  });
  // seção que só pode aparecer uma vez: se já existe, vai até ela
  const once = (name, piece) => {
    const at = field
      .read()
      .split('\n')
      .findIndex(l => l.trim().startsWith(`[${name}]`));
    if (at >= 0) field.goTo(at + 1);
    else field.append(piece);
  };
  const examples =
    !readOnly &&
    menuBtn(
      'Inserir exemplo',
      ...PRESETS.map(([name, stage]) => item('plus', name, () => field.append(stageCode(stage)))),
      item('plus', 'Testes', () => once('test', '[test]\nimage = "node:22-alpine"\ncommand = "npm ci && npm test"\n')),
      item('plus', 'Comando de release', () => once('release', '[release]\ncommand = "npm run migrate"\n')),
    );
  return {
    node: h('div', {}, h('div', { class: 'code-bar' }, result, examples), field.node),
    read: field.read,
    write: value => {
      field.write(value);
      return check();
    },
    clean: field.clean,
    check,
  };
}

/** Lista de problemas do código; clicar leva até a linha. */
const problemList = (problems, goTo) =>
  h(
    'ul',
    {},
    problems.map(p =>
      h(
        'li',
        {},
        p.line && [h('button', { type: 'button', class: 'linkish a', onclick: () => goTo(p.line) }, `Linha ${p.line}`), ': '],
        p.text,
      ),
    ),
  );

export { codeEditor, problemList, quote, stageCode };
