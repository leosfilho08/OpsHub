/* Infraestrutura como código (OpenTofu/Terraform). */
import { act, api } from '../core/api.js';
import { h } from '../core/dom.js';
import { ago, count } from '../core/format.js';
import { go } from '../core/router.js';
import { can, EXTRA } from '../core/state.js';
import { dataTable } from '../core/table.js';
import { alertBox, badge, drawer, empty, field, head, item, mark, menu } from '../core/ui.js';
import { shortPath, viewInfraWs } from './infra/workspace.js';

function create(path, copy) {
  const name = h('input', { placeholder: 'lab-aws' }),
    varFile = h('input', { placeholder: 'envs/floci.tfvars' });
  drawer(
    copy ? 'Copiar e editar' : 'Usar esta pasta',
    copy
      ? 'Cria uma cópia em data/infra-workspaces para você editar sem mexer no repositório.'
      : 'O código é usado onde está. O estado do OpenTofu fica em data/infra, fora do repositório.',
    h(
      'div',
      {},
      field('Nome do workspace', name, '', 'Minúsculas, números e hífen.'),
      field('Arquivo de variáveis padrão (opcional)', varFile),
    ),
    {
      okLabel: 'Criar workspace',
      onOk: async () => {
        const body = { name: name.value, var_file: varFile.value, [copy ? 'copy_from' : 'path']: path };
        const r = await act(() => api('POST', '/api/infra', body), 'Workspace criado');
        if (!r) return false;
        go('#/infra/' + r.id);
      },
    },
  );
}

const workspaces = list =>
  dataTable({
    key: 'infra',
    title: 'Workspaces',
    rows: list,
    search: w => w.name + ' ' + (w.path || ''),
    placeholder: 'Buscar workspace',
    none: empty('Nenhum workspace ainda', 'Escolha uma pasta de código na lista abaixo para começar.'),
    columns: [
      {
        name: 'Nome',
        sort: w => w.name || '',
        cell: w =>
          w.error
            ? mark('bad', w.error)
            : [h('a', { class: 'block', href: '#/infra/' + w.id }, w.name), h('span', { class: 'hint mono' }, shortPath(w.path))],
      },
      {
        name: 'Última execução',
        sort: w => w.last_run?.started_at || 0,
        cell: w =>
          !w.error &&
          (w.last_run
            ? h(
                'div',
                { class: 'row' },
                badge(w.last_run.status),
                h('span', { class: 'muted' }, `${w.last_run.action}, ${ago(w.last_run.started_at)}`),
              )
            : h('span', { class: 'muted' }, 'nunca executado')),
      },
      {
        name: 'Plano',
        cell: w =>
          !w.error &&
          (w.plan_ready
            ? badge('warning', count(w.plan_ready.changes, 'mudança aguardando', 'mudanças aguardando'))
            : h('span', { class: 'muted' }, 'nenhum')),
      },
      { name: 'Variáveis', sort: w => w.variables?.length || 0, cell: w => (w.error ? '' : String(w.variables.length)) },
      {
        name: 'Recursos no código',
        sort: w => w.resources_declared?.length || 0,
        cell: w => (w.error ? '' : String(w.resources_declared.length)),
      },
      { name: '', cls: 'act', cell: w => !w.error && h('a', { class: 'btn sm', href: '#/infra/' + w.id }, 'Abrir') },
    ],
  });

const folders = list =>
  dataTable({
    key: 'infra-folders',
    title: 'Código encontrado no projeto',
    rows: list,
    search: a => a.label + ' ' + a.files.join(' '),
    placeholder: 'Buscar pasta',
    none: empty('Nenhuma pasta com arquivos .tf', 'Coloque o código em infra/ no projeto e ele aparece aqui.'),
    columns: [
      { name: 'Pasta', sort: a => a.label, cell: a => h('span', { class: 'mono' }, a.label) },
      { name: 'Arquivos', cell: a => h('span', { class: 'muted' }, a.files.join(', ')) },
      { name: 'Estado', cell: a => (a.registered ? badge('success', 'em uso') : h('span', { class: 'muted' }, 'disponível')) },
      {
        name: '',
        cls: 'act',
        cell: a =>
          can('admin') &&
          menu(
            'Ações de ' + a.label,
            !a.registered && item('play', 'Usar esta pasta', () => create(a.path, false)),
            !a.registered && item('copy', 'Copiar e editar', () => create(a.path, true)),
          ),
      },
    ],
  });

async function viewInfra(parts) {
  if (parts[1]) return viewInfraWs(Number(parts[1]));
  const d = await api('GET', '/api/infra'),
    st = d.status;
  return {
    node: h(
      'div',
      {},
      head(
        'Infraestrutura como código',
        st.ready
          ? ['Cria servidores e redes a partir de arquivos. Em uso: ', st.version || 'OpenTofu ou Terraform']
          : 'Cria servidores e redes a partir de arquivos, com OpenTofu ou Terraform',
      ),
      !st.ready &&
        h(
          'div',
          { class: 'mb5' },
          alertBox(
            'warn',
            'OpenTofu ou Terraform não instalado',
            `${st.hint || ''} Você já pode cadastrar workspaces e preencher variáveis; só não consegue executar.`,
          ),
        ),
      workspaces(d.workspaces),
      folders(d.available),
      h(
        'p',
        { class: 'hint mt3' },
        'O laboratório (emulador Floci) não tem custo. Para a AWS real, preencha as variáveis e use as credenciais do ambiente.',
      ),
    ),
    poll: d.workspaces.some(w => w.busy),
  };
}

EXTRA.views.infra = viewInfra;
