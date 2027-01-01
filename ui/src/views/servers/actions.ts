/* O que dá para fazer com um servidor: cadastrar, corrigir, testar e remover. */
import { act, api } from '../../core/api';
import { h } from '../../core/dom';
import { named } from '../../core/form';
import { go, render } from '../../core/router';
import { can } from '../../core/state';
import { ask, divider, drawer, field, item, sel } from '../../core/ui';

const LOAD_MODES = [
  ['', 'Automático'],
  ['registry', 'Registry (docker push)'],
  ['kind', 'kind load'],
  ['minikube', 'minikube image load'],
  ['none', 'Nenhum (imagem já acessível)'],
];

const isCluster = sv => sv.kind === 'kubernetes';
const address = sv => (isCluster(sv) ? `${sv.kube_context}, namespace ${sv.kube_namespace}` : `${sv.ssh_user}@${sv.host}:${sv.ssh_port}`);

function form(title, sub, path, inputs, note, okMsg, saved?) {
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
      okLabel: saved ? 'Testar e salvar' : 'Adicionar e testar',
      onOk: async () => {
        const body = Object.fromEntries(inputs.map(([, input, key]) => [key, input.type === 'number' ? Number(input.value) : input.value]));
        if (!(await act(() => api(saved ? 'PUT' : 'POST', path, body), okMsg))) return false;
        render();
      },
    },
  );
}

const serverForm = (sv?) =>
  form(
    sv ? 'Corrigir o cadastro' : 'Adicionar servidor',
    sv ? 'O endereço novo só é salvo se responder.' : 'Uma máquina com Docker, acessada por SSH.',
    '/api/servers' + (sv ? '/' + sv.id : ''),
    [
      ['Nome', h('input', { placeholder: 'servidor-2', value: sv ? sv.name : '' }), 'name'],
      ['Endereço', h('input', { placeholder: '192.168.0.20 ou srv.empresa.com', value: sv ? sv.host : '' }), 'host'],
      ['Usuário SSH', h('input', { placeholder: 'deploy', value: sv ? sv.ssh_user : '' }), 'ssh_user', 'Precisa estar no grupo docker.'],
      ['Porta SSH', h('input', { type: 'number', value: sv ? sv.ssh_port : 22 }), 'ssh_port'],
    ],
    sv
      ? 'Use quando a mesma máquina mudou de endereço, de usuário ou de porta. Para outra máquina, adicione um servidor novo.'
      : 'O acesso usa a chave SSH que já está na máquina do painel, sem senha. A identidade do servidor é guardada na primeira conexão; se ela mudar depois, o painel recusa. Nenhuma chave ou senha SSH é guardada aqui.',
    sv ? 'Cadastro corrigido' : 'Servidor adicionado',
    sv,
  );

const clusterForm = (sv?) =>
  form(
    sv ? 'Corrigir o cadastro' : 'Adicionar cluster Kubernetes',
    'Usa o kubectl e um contexto do kubeconfig desta máquina.',
    sv ? '/api/servers/' + sv.id : '/api/clusters',
    [
      ['Nome no painel', h('input', { placeholder: 'k8s-lab', value: sv ? sv.name : '' }), 'name'],
      [
        'Contexto do kubeconfig',
        h('input', { placeholder: 'kind-opsteira', value: sv ? sv.kube_context : '' }),
        'context',
        'Para ver a lista: kubectl config get-contexts',
      ],
      ['Namespace', h('input', { value: sv ? sv.kube_namespace : 'opsteira' }), 'namespace'],
      [
        'Registry de imagens',
        h('input', { placeholder: 'ghcr.io/empresa', value: sv ? sv.kube_registry : '' }),
        'registry',
        'Deixe vazio para kind ou minikube local.',
      ],
      ['Como enviar a imagem', sel(LOAD_MODES, sv ? sv.kube_load_mode : ''), 'load_mode'],
      ['Classe do Ingress', h('input', { placeholder: 'nginx', value: sv ? sv.kube_ingress_class : '' }), 'ingress_class'],
      [
        'ClusterIssuer (HTTPS, opcional)',
        h('input', { placeholder: 'letsencrypt', value: sv ? sv.kube_issuer : '' }),
        'issuer',
        'Precisa do cert-manager no cluster.',
      ],
    ],
    sv
      ? 'Nenhuma credencial do cluster é guardada pelo painel.'
      : 'Nenhuma credencial do cluster é guardada pelo painel. Ao criar uma aplicação, escolha só este cluster em Servidores: ela vira um Deployment com as réplicas, um Service e, se houver domínio, um Ingress.',
    sv ? 'Cadastro corrigido' : 'Cluster adicionado',
    sv,
  );

const edit = sv => (isCluster(sv) ? clusterForm(sv) : serverForm(sv));

async function check(sv) {
  await act(() => api('POST', `/api/servers/${sv.id}/check`), 'Verificado');
  render();
}

async function remove(sv) {
  if (!(await ask(`Remover ${sv.name}? A máquina não é alterada, ela só sai do painel.`))) return;
  if (!(await act(() => api('DELETE', '/api/servers/' + sv.id), 'Removido'))) return;
  if (location.hash === '#/servers') render();
  else go('#/servers');
}

/** Os itens do menu de um servidor, iguais na lista e na página dele. */
const serverItems = sv => [
  can('dev') && item('refresh', 'Testar conexão', () => check(sv)),
  can('admin') && item('edit', 'Corrigir o cadastro', () => edit(sv)),
  can('admin') && [divider(), item('trash', 'Remover do painel', () => remove(sv), { danger: true })],
];

export { address, clusterForm, isCluster, serverForm, serverItems };
