/* Ansible: os arquivos de um conjunto de playbooks com o editor de código. O que veio do Git abre só para leitura. */
import { act, api } from '../../core/api.js';
import { fill, h } from '../../core/dom.js';
import { codeField } from '../../core/editor.js';
import { ago, count, sha7 } from '../../core/format.js';
import { go, render } from '../../core/router.js';
import { can } from '../../core/state.js';
import { alertBox, ask, badge, btn, crumbs, empty, field, head, item, mark, menuBtn, toast } from '../../core/ui.js';
import { keepsDraft } from '../../core/unsaved.js';
import { problemList } from '../app/code-editor.js';
import { AS } from './common.js';
import { EXAMPLES, STARTER, playbookWords } from './words.js';

const HOME = '#/ansible/repositorios';
const NEW = 'novo';
const GROUPS = [
  ['workers', 'servidores de aplicação'],
  ['control', 'servidor do OpsHub'],
];
const drafts = new Map(); // o que foi digitado e ainda não foi salvo, por arquivo: sair da tela não perde
keepsDraft(() => drafts.size > 0);

const fileHref = (rid, path) => `${HOME}/${rid}/${encodeURIComponent(path)}`;
const langOf = path => ({ json: 'json', sh: 'shell' })[path.split('.').pop()] || 'yaml';

/** Leva para a aba Executar com o playbook escolhido, no modo que só mostra o que mudaria. */
export function runPlaybook(rid, path) {
  Object.assign(AS.apply, { repo: rid, playbook: path, mode: 'check', tags: [], limit: [], groups: {}, confirm: false });
  go('#/ansible/executar');
}

function editorPane(repo, file, isNew) {
  const key = `${repo.id}/${isNew ? NEW : file.path}`,
    draft = drafts.get(key),
    canEdit = repo.local && can('admin'),
    path = h('input', {
      value: draft?.path ?? file.path,
      class: 'mono',
      placeholder: 'preparar-servidores.yml',
      spellcheck: 'false',
      disabled: !canEdit,
    });
  const result = h('div', { class: 'code-r', role: 'status' }),
    state = h('span', { class: 'hint' });
  let timer,
    turn = 0;
  const dirty = () => code.read() !== file.content || path.value !== file.path;
  const check = async () => {
    const mine = ++turn,
      name = path.value.trim() || 'novo.yml'; // sem nome ainda, confere como playbook
    if (!name.match(/\.ya?ml$/) || !code.read().trim())
      return (code.problems([]), fill(result, h('span', { class: 'hint' }, 'Só arquivos .yml são conferidos.')));
    const r = await api('POST', '/api/ansible/check', { path: name, code: code.read() }).catch(() => null);
    if (mine !== turn || !r) return;
    code.problems(r.problems);
    fill(
      result,
      r.ok ? badge('success', 'escrita certa') : badge('failed', count(r.problems.length, 'erro', 'erros')),
      r.runs_local && [' ', mark('warn', 'Também roda tarefas na máquina do painel.')],
      !r.ok && problemList(r.problems, code.goTo),
    );
  };
  const changed = () => {
    if (dirty()) drafts.set(key, { path: path.value, content: code.read() });
    else drafts.delete(key);
    fill(state, dirty() && !isNew && mark('warn', 'Não salvo'));
    clearTimeout(timer);
    timer = setTimeout(check, 350);
  };
  const save = async () => {
    const body = { path: path.value.trim(), was: isNew ? '' : file.path, content: code.read() };
    const r = await act(() => api('PUT', `/api/ansible/repos/${repo.id}/file`, body), 'Playbook salvo');
    if (!r) return false;
    drafts.delete(key);
    if (isNew || r.path !== file.path) go(fileHref(repo.id, r.path));
    else render();
    return true;
  };
  const remove = async () => {
    if (!(await ask(`Remover ${file.path}? O texto não fica guardado em outro lugar.`))) return;
    if (!(await act(() => api('DELETE', `/api/ansible/repos/${repo.id}/file?path=${encodeURIComponent(file.path)}`), 'Arquivo removido')))
      return;
    drafts.delete(key);
    go(`${HOME}/${repo.id}`);
  };
  const use = async () => {
    if (canEdit && dirty() && !(await save())) return;
    runPlaybook(repo.id, path.value.trim());
  };
  const code = codeField({
    value: draft?.content ?? file.content,
    label: `Código de ${isNew ? 'um playbook novo' : file.path}`,
    lang: langOf(file.path || 'x.yml'),
    readOnly: !canEdit,
    height: 460,
    suggest: canEdit ? playbookWords(GROUPS) : null,
    onChange: changed,
    onSave: () => canEdit && save(),
  });
  path.oninput = changed;
  if (canEdit) check();
  const isPlay = repo.playbooks.some(p => p.path === file.path);
  return h(
    'div',
    { 'data-free': true },
    canEdit
      ? h(
          'div',
          {},
          field('Nome do arquivo', path),
          h(
            'div',
            { class: 'code-bar' },
            result,
            menuBtn('Inserir exemplo', ...EXAMPLES.map(([name, text]) => item('plus', name, () => code.append(text)))),
          ),
        )
      : h(
          'p',
          { class: 'muted' },
          h('span', { class: 'mono' }, file.path),
          repo.local ? '' : ` no commit ${sha7(repo.sha)}. Este código vem do Git e só é mudado lá.`,
        ),
    file.cut && h('div', { class: 'mb4' }, alertBox('info', 'Arquivo grande', 'Aparecem só os primeiros 200 KB.')),
    code.node,
    h(
      'div',
      { class: 'row mt3' },
      canEdit && btn(isNew ? 'Criar arquivo' : 'Salvar', save, 'pri'),
      can('admin') &&
        (isNew || isPlay) &&
        btn(canEdit ? 'Salvar e escolher servidores' : 'Escolher servidores e rodar', use, '', { icon: 'play' }),
      canEdit && !isNew && btn('Remover', remove, 'ghost'),
      state,
    ),
  );
}

export async function pageFiles(rid, wanted) {
  const repo = (await api('GET', '/api/ansible/repos')).find(r => r.id === Number(rid));
  if (!repo) throw new Error('Estes playbooks não existem mais.');
  const files = repo.local ? (await api('GET', `/api/ansible/repos/${repo.id}/file`)).files : repo.playbooks,
    edit = repo.local && can('admin'),
    isNew = edit && (wanted === NEW || !files.length),
    path = isNew ? NEW : wanted || files[0]?.path;
  const file = isNew
    ? { path: '', content: STARTER }
    : path && (await api('GET', `/api/ansible/repos/${repo.id}/file?path=${encodeURIComponent(path)}`));
  const link = (to, on, label, hint) =>
    h(
      'a',
      { href: to, class: on ? 'on' : '', 'aria-current': on ? 'page' : null },
      h('span', { class: 'mono' }, label),
      hint && h('span', { class: 'hint' }, hint),
    );
  const node = h(
    'div',
    {},
    crumbs([HOME, 'Ansible'], [null, repo.name]),
    head(
      repo.name,
      repo.local ? 'Playbooks escritos no OpsHub. Ficam no backup do painel.' : `${repo.url}, commit ${sha7(repo.sha)}`,
      edit && !isNew && btn('Novo arquivo', () => go(`${HOME}/${repo.id}/${NEW}`), '', { icon: 'plus' }),
    ),
    !file
      ? empty(
          'Nenhum playbook aqui',
          repo.local ? 'Um administrador ainda não escreveu nenhum.' : 'O painel não encontrou playbooks neste repositório.',
        )
      : h(
          'div',
          { class: 'code-2' },
          h(
            'nav',
            { class: 'code-files', 'aria-label': 'Arquivos' },
            isNew && link(`${HOME}/${repo.id}/${NEW}`, true, 'novo arquivo'),
            files.map(f =>
              link(fileHref(repo.id, f.path), f.path === path, f.path, f.updated_at ? `${f.updated_by}, ${ago(f.updated_at)}` : f.title),
            ),
          ),
          editorPane(repo, file, isNew),
        ),
  );
  return { node, poll: false };
}

/** Cria o conjunto na primeira vez e abre o editor. */
export async function writePlaybook(repos) {
  const mine = repos.find(r => r.local);
  const rid = mine ? mine.id : (await act(() => api('POST', '/api/ansible/repos', { name: 'Escritos aqui', local: true })))?.id;
  if (rid) go(`${HOME}/${rid}/${NEW}`);
  else toast('Não deu para criar', true);
}

export { fileHref };
