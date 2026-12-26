/* Servidores Docker por SSH e clusters Kubernetes. */
import { act, api } from '../core/api.js';
import { h } from '../core/dom.js';
import { named } from '../core/form.js';
import { ago } from '../core/format.js';
import { render } from '../core/router.js';
import { can } from '../core/state.js';
import { dataTable } from '../core/table.js';
import { ask, badge, btn, divider, drawer, empty, field, head, item, menu, sel } from '../core/ui.js';

const LOAD_MODES = [
  ['', 'Automático'],
  ['registry', 'Registry (docker push)'],
  ['kind', 'kind load'],
  ['minikube', 'minikube image load'],
  ['none', 'Nenhum (imagem já acessível)'],
];

const isCluster = sv => sv.kind === 'kubernetes';
const address = sv => (isCluster(sv) ? `${sv.kube_context}, namespace ${sv.kube_namespace}` : `${sv.ssh_user}@${sv.host}:${sv.ssh_port}`);

function addForm(title, sub, path, inputs, note, okMsg) {
  named(Object.fromEntries(inputs.map(([, input, key]) => [key, input])));
  drawer(
    title,
    sub,
    h(
      'div',
      {},
      inputs.map(([label, input, , hint]) => field(label, input, '', hint)),
      h('p', { class: 'hint mt4' }, note),
    ),
    {
      okLabel: 'Adicionar e testar',
      onOk: async () => {
        const body = Object.fromEntries(inputs.map(([, input, key]) => [key, input.type === 'number' ? Number(input.value) : input.value]));
        if (!(await act(() => api('POST', path, body), okMsg))) return false;
        render();
      },
    },
  );
}

const addServer = () =>
  addForm(
    'Adicionar servidor',
    'Uma máquina com Docker, acessada por SSH.',
    '/api/servers',
    [
      ['Nome', h('input', { placeholder: 'servidor-2' }), 'name'],
      ['Endereço', h('input', { placeholder: '192.168.0.20 ou srv.empresa.com' }), 'host'],
      ['Usuário SSH', h('input', { placeholder: 'deploy' }), 'ssh_user', 'Precisa estar no grupo docker.'],
      ['Porta SSH', h('input', { type: 'number', value: 22 }), 'ssh_port'],
    ],
    'O acesso usa a chave SSH que já está na máquina do painel, sem senha. A identidade do servidor é guardada na primeira conexão; se ela mudar depois, o painel recusa. Nenhuma chave ou senha SSH é guardada aqui.',
    'Servidor adicionado',
  );

const addCluster = () =>
  addForm(
    'Adicionar cluster Kubernetes',
    'Usa o kubectl e um contexto do kubeconfig desta máquina.',
    '/api/clusters',
    [
      ['Nome no painel', h('input', { placeholder: 'k8s-lab' }), 'name'],
      ['Contexto do kubeconfig', h('input', { placeholder: 'kind-opshub' }), 'context', 'Para ver a lista: kubectl config get-contexts'],
      ['Namespace', h('input', { value: 'opshub' }), 'namespace'],
      ['Registry de imagens', h('input', { placeholder: 'ghcr.io/empresa' }), 'registry', 'Deixe vazio para kind ou minikube local.'],
      ['Como enviar a imagem', sel(LOAD_MODES, ''), 'load_mode'],
      ['Classe do Ingress', h('input', { placeholder: 'nginx' }), 'ingress_class'],
      ['ClusterIssuer (HTTPS, opcional)', h('input', { placeholder: 'letsencrypt' }), 'issuer', 'Precisa do cert-manager no cluster.'],
    ],
    'Nenhuma credencial do cluster é guardada pelo painel. Ao criar uma aplicação, escolha só este cluster em Servidores: ela vira um Deployment com as réplicas, um Service e, se houver domínio, um Ingress.',
    'Cluster adicionado',
  );

async function check(sv) {
  await act(() => api('POST', `/api/servers/${sv.id}/check`), 'Verificado');
  render();
}

async function remove(sv) {
  if (!(await ask(`Remover ${sv.name}? A máquina não é alterada, ela só sai do painel.`))) return;
  await act(() => api('DELETE', '/api/servers/' + sv.id), 'Removido');
  render();
}

async function viewServers() {
  const list = await api('GET', '/api/servers');
  const admin = can('admin');
  const table = dataTable({
    key: 'servers',
    rows: list,
    search: sv => [sv.name, address(sv), sv.apps.join(' ')].join(' '),
    placeholder: 'Buscar servidor',
    order: [0, 'asc'],
    none: empty(
      'Nenhum servidor extra',
      'As aplicações rodam neste computador. Adicione outra máquina para dividir a carga ou ter réplicas.',
      admin && btn('Adicionar servidor', addServer, 'pri', { icon: 'plus' }),
    ),
    columns: [
      { name: 'Nome', sort: sv => sv.name, cell: sv => h('b', {}, sv.name) },
      { name: 'Tipo', sort: sv => sv.kind, cell: sv => (isCluster(sv) ? 'Kubernetes' : 'Docker por SSH') },
      { name: 'Endereço', cell: sv => h('span', { class: 'mono wrap' }, address(sv)) },
      {
        name: 'Estado',
        sort: sv => sv.status,
        cell: sv => [
          badge(sv.status === 'online' ? 'success' : 'failed', sv.status),
          sv.status !== 'online' && sv.detail && h('div', { class: 'hint' }, sv.detail.slice(0, 160)),
        ],
      },
      { name: 'Aplicações', cell: sv => (sv.apps.length ? sv.apps.join(', ') : h('span', { class: 'muted' }, 'nenhuma')) },
      { name: 'Verificado', sort: sv => sv.checked_at || 0, cell: sv => h('span', { class: 'muted' }, ago(sv.checked_at)) },
      {
        name: '',
        cls: 'act',
        cell: sv =>
          menu(
            'Ações de ' + sv.name,
            can('dev') && item('refresh', 'Testar conexão', () => check(sv)),
            admin && [divider(), item('trash', 'Remover do painel', () => remove(sv), { danger: true })],
          ),
      },
    ],
  });
  return {
    node: h(
      'div',
      {},
      head(
        'Servidores',
        'Máquinas com Docker e clusters Kubernetes onde as aplicações podem rodar',
        admin && [
          btn('Cluster Kubernetes', addCluster, '', { icon: 'plus' }),
          list.length > 0 && btn('Adicionar servidor', addServer, 'pri', { icon: 'plus' }),
        ],
      ),
      table,
    ),
  };
}

export { addServer, viewServers };
