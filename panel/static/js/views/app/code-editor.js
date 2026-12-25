/* Editor do código da pipeline: linhas numeradas, conferência enquanto digita e o erro na linha certa. Na aplicação e na Pipeline padrão. */
import { api } from '../../core/api.js';
import { fill, h } from '../../core/dom.js';
import { count } from '../../core/format.js';
import { badge, item, menuBtn } from '../../core/ui.js';
import { PRESETS } from './stage-editor.js';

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

const LINE = 20; // altura de cada linha, igual a .codebox no CSS

/**
 * url: quem confere o código. onValid(resposta) roda quando ele está certo; onEmpty, quando está vazio.
 * describe(resposta) escreve a frase acima do editor. Devolve { node, read(), write(texto), check() }.
 */
function codeEditor(text, { url, label, readOnly, emptyText, describe, onValid = () => {} }) {
  let timer,
    turn = 0;
  const nums = h('div', { class: 'code-n', 'aria-hidden': 'true' }),
    result = h('div', { class: 'code-r', role: 'status' });
  const area = h('textarea', { class: 'mono code', 'aria-label': label, rows: 18, spellcheck: 'false', wrap: 'off', readOnly }, text);
  const goTo = line => {
    const before =
        area.value
          .split('\n')
          .slice(0, line - 1)
          .join('\n').length + (line > 1 ? 1 : 0),
      end = area.value.indexOf('\n', before);
    area.focus();
    area.setSelectionRange(before, end < 0 ? area.value.length : end);
    area.scrollTop = Math.max(0, (line - 5) * LINE);
  };
  const paint = (bad = []) => {
    const total = area.value.split('\n').length;
    while (nums.children.length > total) nums.lastChild.remove();
    while (nums.children.length < total) nums.append(h('span', {}, String(nums.children.length + 1)));
    [...nums.children].forEach((n, i) => (n.className = bad.includes(i + 1) ? 'bad' : ''));
    if (nums.scrollTop !== area.scrollTop) nums.scrollTop = area.scrollTop; // rolar fecha os menus abertos
  };
  const check = async () => {
    clearTimeout(timer);
    const mine = ++turn,
      code = area.value;
    if (!code.trim() && emptyText) {
      paint();
      fill(result, h('span', { class: 'hint' }, emptyText));
      return { ok: true, empty: true };
    }
    let r;
    try {
      r = await api('POST', url, { code });
    } catch (e) {
      if (mine === turn) fill(result, h('span', { class: 't-bad' }, e.message));
      return null;
    }
    if (mine !== turn) return r;
    area.setAttribute('aria-invalid', String(!r.ok));
    paint(r.problems.map(p => p.line));
    if (r.ok) {
      fill(result, badge('success', 'válido'), ' ', describe(r));
      onValid(r);
    } else
      fill(
        result,
        badge('failed', count(r.problems.length, 'erro', 'erros')),
        h(
          'ul',
          {},
          r.problems.map(p =>
            h(
              'li',
              {},
              p.line && [h('button', { type: 'button', class: 'linkish a', onclick: () => goTo(p.line) }, `Linha ${p.line}`), ': '],
              p.text,
            ),
          ),
        ),
      );
    return r;
  };
  const changed = () => {
    paint();
    clearTimeout(timer);
    turn++;
    timer = setTimeout(check, 350);
  };
  // execCommand mantém o Ctrl+Z funcionando depois de inserir
  const type = piece => {
    if (!document.execCommand('insertText', false, piece)) {
      area.setRangeText(piece, area.selectionStart, area.selectionEnd, 'end');
      changed();
    }
  };
  const insert = piece => {
    area.focus();
    area.setSelectionRange(area.value.length, area.value.length);
    type((!area.value.trim() ? '' : area.value.endsWith('\n\n') ? '' : area.value.endsWith('\n') ? '\n' : '\n\n') + piece);
    area.scrollTop = area.scrollHeight;
  };
  // seção que só pode aparecer uma vez: se já existe, vai até ela
  const once = (name, piece) => {
    const at = area.value.split('\n').findIndex(l => l.trim().startsWith(`[${name}]`));
    if (at >= 0) goTo(at + 1);
    else insert(piece);
  };
  area.oninput = changed;
  area.onscroll = () => (nums.scrollTop = area.scrollTop);
  let leave = false; // Esc e depois Tab sai do campo, para quem usa só o teclado
  area.onkeydown = e => {
    if (e.key === 'Tab' && !e.shiftKey && !leave && !readOnly) {
      e.preventDefault();
      type('  ');
    }
    leave = e.key === 'Escape';
  };
  const examples =
    !readOnly &&
    menuBtn(
      'Inserir exemplo',
      ...PRESETS.map(([name, stage]) => item('plus', name, () => insert(stageCode(stage)))),
      item('plus', 'Testes', () => once('test', '[test]\nimage = "node:22-alpine"\ncommand = "npm ci && npm test"\n')),
      item('plus', 'Comando de release', () => once('release', '[release]\ncommand = "npm run migrate"\n')),
    );
  paint();
  return {
    node: h('div', {}, h('div', { class: 'code-bar' }, result, examples), h('div', { class: 'codebox' }, nums, area)),
    read: () => area.value,
    write: value => {
      area.value = value;
      paint();
      return check();
    },
    check,
  };
}

export { codeEditor, quote, stageCode };
