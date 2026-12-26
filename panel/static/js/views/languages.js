/* Pipeline padrão, Linguagens: o que o painel reconhece de fábrica e as linguagens que um administrador cadastra. */
import { act, api } from '../core/api.js';
import { h } from '../core/dom.js';
import { codeField } from '../core/editor.js';
import { render } from '../core/router.js';
import { can } from '../core/state.js';
import { alertBox, ask, btn, drawer, empty, field, item, menu, section, segments, toast } from '../core/ui.js';

const HOW = 'O painel troca {{PORT}} pela porta de cada aplicação e {{HEALTH}} pelo caminho de verificação dela.';

function recipeForm(recipe, examples) {
  const start = recipe || examples[0] || { name: '', files: [], dockerfile: '' },
    name = h('input', { value: start.name, autocomplete: 'off', maxlength: 40 }),
    files = h('input', { value: start.files.join(', '), class: 'mono', autocomplete: 'off', placeholder: 'mix.exs, *.nim' }),
    code = codeField({ value: start.dockerfile, label: 'Dockerfile da linguagem', lang: 'dockerfile', height: 340 });
  const load = e => {
    name.value = e.name;
    files.value = e.files.join(', ');
    code.write(e.dockerfile);
  };
  return drawer(
    recipe ? 'Editar ' + recipe.name : 'Cadastrar uma linguagem',
    'Vale para todas as aplicações sem Dockerfile próprio, a partir da próxima publicação.',
    h(
      'div',
      { class: 'form' },
      !recipe &&
        h(
          'div',
          { class: 'mb4' },
          h('div', { class: 'hint mb2' }, 'Comece por um exemplo:'),
          segments(
            'Exemplo',
            examples.map((e, i) => [String(i), e.name]),
            '0',
            i => load(examples[i]),
          ),
        ),
      field('Nome', name),
      field(
        'Arquivos que identificam',
        files,
        '',
        'Nomes na raiz do projeto, separados por vírgula. O * vale por qualquer texto. Basta existir um.',
      ),
      field('Como montar e ligar', code.node, '', HOW),
    ),
    {
      okLabel: 'Salvar',
      onOk: async () => {
        const body = { name: name.value, files: files.value, dockerfile: code.read() },
          r = await act(
            () => (recipe ? api('PUT', '/api/languages/' + recipe.id, body) : api('POST', '/api/languages', body)),
            'Linguagem salva',
          );
        if (!r) return false;
        r.warnings.forEach(w => toast(w, true));
        render();
      },
    },
  );
}

async function remove(r) {
  if (
    !(await ask(
      `Remover ${r.name}? As aplicações no ar continuam; a próxima publicação delas vai precisar de um Dockerfile no repositório.`,
    ))
  )
    return;
  if (await act(() => api('DELETE', '/api/languages/' + r.id), 'Linguagem removida')) render();
}

const recipeRow = r =>
  h(
    'div',
    { class: 'it it-p row' },
    h('span', { class: 'grow' }, h('b', {}, r.name), h('span', { class: 'hint block mono' }, r.files.join(', '))),
    can('admin') &&
      h(
        'div',
        { class: 'row end nw' },
        btn('Editar', () => recipeForm(r, []), 'sm'),
        menu(
          'Ações de ' + r.name,
          item('trash', 'Remover', () => remove(r), 'danger'),
        ),
      ),
  );

async function languagesTab() {
  const d = await api('GET', '/api/languages');
  const add = can('admin') && btn('Cadastrar uma linguagem', () => recipeForm(null, d.examples), 'pri', { icon: 'plus' });
  return h(
    'div',
    { class: 'sections' },
    section(
      'Cadastradas por vocês',
      'Para uma linguagem que o painel ainda não conhece, ou para trocar o Dockerfile que ele montaria. Têm prioridade sobre as de fábrica.',
      d.recipes.length
        ? [h('div', { class: 'items' }, d.recipes.map(recipeRow)), add && h('div', { class: 'mt4' }, add)]
        : empty(
            'Nenhuma linguagem cadastrada',
            can('admin') ? 'As da lista abaixo já funcionam sozinhas.' : 'Um administrador pode cadastrar.',
            add,
          ),
    ),
    section(
      'Reconhecidas de fábrica',
      'O painel olha os arquivos do projeto e monta a imagem sozinho. Se o repositório tiver um Dockerfile, vale o dele.',
      h(
        'div',
        { class: 'items' },
        d.builtin.map(b =>
          h(
            'div',
            { class: 'it it-p row' },
            h('span', { class: 'grow' }, h('b', {}, b.name), h('span', { class: 'hint block' }, 'Reconhece por: ' + b.files)),
          ),
        ),
      ),
      h(
        'div',
        { class: 'mt4' },
        alertBox(
          'info',
          'O que não roda aqui',
          'Programa com tela do Windows (Delphi VCL, WinForms, WPF, .NET Framework, Visual Basic 6) e aplicativo de celular. O painel publica a API que eles usam, e o guia explica o caminho quando encontra um projeto assim.',
        ),
      ),
    ),
  );
}

export { languagesTab };
