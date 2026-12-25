/* Ansible: aba Playbooks (os da própria pessoa, escritos aqui ou vindos do Git). */
import { act, api } from '../../core/api.js';
import { h } from '../../core/dom.js';
import { ago, count, sha7 } from '../../core/format.js';
import { go, render } from '../../core/router.js';
import { secret } from '../../core/secret.js';
import { can } from '../../core/state.js';
import { dataTable } from '../../core/table.js';
import { alertBox, ask, btn, divider, drawer, empty, field, item, mark, menu, modal, toast } from '../../core/ui.js';
import { fileHref, runPlaybook, writePlaybook } from './files.js';

function form(r) {
  const name = h('input', { value: r ? r.name : '', placeholder: 'Playbooks da empresa', maxlength: 60 }),
    url = h('input', {
      value: r ? r.url : '',
      class: 'mono',
      placeholder: 'https://github.com/empresa/playbooks.git',
      spellcheck: 'false',
    }),
    branch = h('input', { value: r ? r.branch : 'main', class: 'mono', spellcheck: 'false' }),
    token = secret({ saved: r && r.token_set, placeholder: 'só se o repositório for privado', label: 'Token de acesso' }),
    vault = secret({ saved: r && r.vault_set, placeholder: 'só se houver arquivos cifrados', label: 'Senha do ansible-vault' });
  drawer(
    r ? 'Editar repositório' : 'Adicionar repositório',
    'O painel baixa o código e lista os playbooks que encontrar.',
    h(
      'div',
      {},
      h(
        'div',
        { class: 'mb4' },
        alertBox(
          'warn',
          'Use só repositórios em que você confia',
          'Um playbook muda os servidores e pode rodar comandos na máquina do painel. O OpsHub roda sempre o commit que você trouxe; novidades só valem depois de você atualizar.',
        ),
      ),
      field('Nome', name),
      field('Endereço Git', url),
      field('Branch', branch),
      field('Token de acesso', token, '', 'Token com permissão só de leitura. Fica cifrado.'),
      field('Senha do ansible-vault', vault),
    ),
    {
      okLabel: r ? 'Salvar alterações' : 'Adicionar',
      onOk: async () => {
        const body = { name: name.value, url: url.value, branch: branch.value, token: token.value, vault_password: vault.value };
        const ok = await act(
          () => api(r ? 'PUT' : 'POST', '/api/ansible/repos' + (r ? '/' + r.id : ''), body),
          r ? 'Repositório salvo' : 'Repositório adicionado',
        );
        if (!ok) return false;
        render();
      },
    },
  );
}

function rename(r) {
  const name = h('input', { value: r.name, maxlength: 60 });
  modal('Mudar o nome', field('Nome', name), async () => {
    if (!(await act(() => api('PUT', '/api/ansible/repos/' + r.id, { name: name.value }), 'Nome salvo'))) return false;
    render();
  });
}

async function news(r) {
  const n = await act(() => api('GET', `/api/ansible/repos/${r.id}/news`));
  if (!n) return;
  const current = n.head === n.sha;
  if (current && !r.deps_error) return toast('Já está no commit mais novo');
  drawer(
    current ? 'Tentar de novo: ' + r.name : 'Novidades em ' + r.name,
    current
      ? 'O código já é o mais novo. Isto baixa de novo as dependências.'
      : `De ${sha7(n.sha)} para ${sha7(n.head)}. Confira antes de usar.`,
    h(
      'div',
      { class: 'rows' },
      n.commits.map(c =>
        h(
          'div',
          { class: 'check' },
          h(
            'div',
            {},
            h('b', { class: 'block' }, c.subject),
            h('span', { class: 'hint block' }, `${sha7(c.sha)} · ${c.author} · ${ago(c.at)}`),
            c.files.length > 0 && h('span', { class: 'hint mono block wrap' }, c.files.join(', ')),
          ),
        ),
      ),
      !current && !n.commits.length && h('p', { class: 'muted' }, 'Não deu para listar os commits, mas a atualização funciona.'),
    ),
    {
      okLabel: current ? 'Baixar de novo' : 'Usar este código',
      onOk: async () => {
        if (!(await act(() => api('POST', `/api/ansible/repos/${r.id}/sync`, { sha: n.head }), 'Repositório atualizado'))) return false;
        render();
      },
    },
  );
}

async function remove(r) {
  const text = r.local
    ? `Apagar "${r.name}" e os playbooks escritos nele? O texto não fica guardado em outro lugar.`
    : `Remover o repositório "${r.name}"? O código continua no Git; só a cópia do painel é apagada.`;
  if (!(await ask(text))) return;
  if (await act(() => api('DELETE', '/api/ansible/repos/' + r.id), 'Removido')) render();
}

function books(r) {
  const close = drawer(
    'Playbooks de ' + r.name,
    r.local ? 'Escritos no OpsHub' : `Commit ${sha7(r.sha)}`,
    h(
      'div',
      { class: 'rows' },
      r.playbooks.map(p =>
        h(
          'div',
          { class: 'row between nw mb4' },
          h(
            'div',
            {},
            h('span', { class: 'mono block wrap' }, p.path),
            h('span', { class: 'hint' }, [p.title, p.hosts.length && 'servidores: ' + p.hosts.join(', ')].filter(Boolean).join(' · ')),
          ),
          h(
            'span',
            { class: 'row nw' },
            can('dev') &&
              btn('Ver código', () => (close(), go(fileHref(r.id, p.path))), 'sm ghost', { 'aria-label': 'Ver código de ' + p.path }),
            can('admin') && btn('Usar', () => (close(), runPlaybook(r.id, p.path)), 'sm', { 'aria-label': 'Usar ' + p.path }),
          ),
        ),
      ),
    ),
  );
}

export async function tabRepositorios() {
  const repos = await api('GET', '/api/ansible/repos');
  const admin = can('admin');
  const add = () => form(null),
    write = () => writePlaybook(repos);
  const node = dataTable({
    key: 'ansible-repos',
    rows: repos,
    search: r => [r.name, r.url, r.branch, ...r.playbooks.map(p => p.path)].join(' '),
    placeholder: 'Buscar repositório ou playbook',
    order: [0, 'asc'],
    actions: admin &&
      repos.length > 0 && [
        btn('Adicionar repositório', add, '', { icon: 'plus' }),
        btn('Escrever playbook', write, 'pri', { icon: 'edit' }),
      ],
    none: empty(
      'Nenhum playbook seu ainda',
      'Escreva um aqui mesmo, com exemplos prontos, ou traga os que você já tem em um repositório Git. Eles rodam com os servidores já cadastrados.',
      admin && [btn('Escrever playbook', write, 'pri', { icon: 'edit' }), btn('Adicionar repositório', add, '', { icon: 'plus' })],
    ),
    columns: [
      {
        name: 'De onde vêm',
        sort: r => r.name,
        cell: r => [
          h('b', { class: 'block' }, r.name),
          r.local ? h('span', { class: 'hint block' }, 'Escritos no OpsHub') : h('span', { class: 'hint mono block wrap' }, r.url),
          r.deps_error && h('span', { class: 'hint block wrap' }, mark('warn', r.deps_error)),
        ],
      },
      {
        name: 'Playbooks',
        sort: r => r.playbooks.length,
        cell: r =>
          r.playbooks.length
            ? h(
                'button',
                { type: 'button', class: 'linkish a', 'aria-label': 'Ver playbooks de ' + r.name, onclick: () => books(r) },
                count(r.playbooks.length, 'encontrado', 'encontrados'),
              )
            : r.local
              ? h('span', { class: 'muted' }, 'nenhum ainda')
              : mark('warn', 'nenhum encontrado'),
      },
      {
        name: 'Versão em uso',
        cell: r => [
          h('span', { class: 'mono block' }, r.local ? sha7(r.sha) || 'vazio' : `${r.branch} · ${sha7(r.sha)}`),
          h('span', { class: 'hint' }, r.commit_msg),
        ],
      },
      { name: 'Atualizado', sort: r => r.synced_at || 0, cell: r => h('span', { class: 'muted' }, ago(r.synced_at)) },
      {
        name: '',
        cls: 'act',
        cell: r =>
          admin && [
            r.local
              ? btn('Abrir editor', () => go('#/ansible/repositorios/' + r.id), 'sm', { 'aria-label': 'Abrir editor de ' + r.name })
              : btn('Ver novidades', () => news(r), 'sm', { 'aria-label': 'Ver novidades de ' + r.name }),
            menu(
              'Mais ações de ' + r.name,
              item('edit', r.local ? 'Mudar o nome' : 'Editar', () => (r.local ? rename(r) : form(r))),
              divider(),
              item('trash', 'Remover', () => remove(r), {
                danger: true,
                disabled: r.tasks > 0,
                title: r.tasks ? `Em uso por ${count(r.tasks, 'modelo', 'modelos')}` : null,
              }),
            ),
          ],
      },
    ],
  });
  return { node, poll: false };
}
