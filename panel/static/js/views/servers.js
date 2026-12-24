/* Servidores Docker por SSH e clusters Kubernetes. */
import { act, api } from '../core/api.js';
import { h } from '../core/dom.js';
import { ago } from '../core/format.js';
import { render } from '../core/router.js';
import { can } from '../core/state.js';
import { ask, badge, empty, field, head } from '../core/ui.js';

function clusterCard() {
  const f = {
    name: h('input', { placeholder: 'k8s-lab' }),
    context: h('input', { placeholder: 'kind-terabits' }),
    namespace: h('input', { value: 'terabits' }),
    registry: h('input', { placeholder: 'ghcr.io/empresa (vazio = kind/minikube local)' }),
    ingress_class: h('input', { placeholder: 'nginx' }),
    issuer: h('input', { placeholder: 'letsencrypt (cert-manager, opcional)' }),
    load_mode: h(
      'select',
      {},
      ...[
        ['', 'automático'],
        ['registry', 'registry (docker push)'],
        ['kind', 'kind load'],
        ['minikube', 'minikube image load'],
        ['none', 'nenhum (imagem já acessível)'],
      ].map(([v, t]) => h('option', { value: v }, t)),
    ),
  };
  const add = async () => {
    const r = await act(
      () =>
        api('POST', '/api/clusters', {
          name: f.name.value,
          context: f.context.value,
          namespace: f.namespace.value,
          registry: f.registry.value,
          ingress_class: f.ingress_class.value,
          issuer: f.issuer.value,
          load_mode: f.load_mode.value,
        }),
      'Cluster adicionado',
    );
    if (r) render();
  };
  return h(
    'details',
    { class: 'adv' },
    h(
      'summary',
      {},
      '+ Adicionar cluster Kubernetes',
      h('span', { class: 'hint' }, 'usa o kubectl e um contexto do kubeconfig desta máquina'),
    ),
    h(
      'div',
      { class: 'in' },
      h(
        'div',
        { class: 'form' },
        field('Nome no painel', f.name),
        field('Contexto do kubeconfig', f.context),
        field('Namespace', f.namespace),
        field('Registry de imagens', f.registry),
        field('Como enviar a imagem', f.load_mode),
        field('Classe do Ingress', f.ingress_class),
        field('ClusterIssuer (HTTPS)', f.issuer),
      ),
      h(
        'p',
        { class: 'muted', style: 'margin-top:10px' },
        'O painel usa o kubectl da própria máquina e o contexto escolhido (veja ',
        h('span', { class: 'mono' }, 'kubectl config get-contexts'),
        '). Nenhuma credencial do cluster é guardada pelo painel. Ao criar uma aplicação, escolha só este cluster em Servidores: ela vira um Deployment com as réplicas, Service e, se houver domínio, Ingress.',
      ),
      h('button', { class: 'btn pri', style: 'margin-top:8px', onclick: add }, 'Adicionar e testar'),
    ),
  );
}

async function viewServers() {
  const list = await api('GET', '/api/servers');
  const f = {
    name: h('input', { placeholder: 'servidor-2' }),
    host: h('input', { placeholder: '192.168.0.20 ou srv.empresa.com' }),
    ssh_user: h('input', { placeholder: 'deploy' }),
    ssh_port: h('input', { type: 'number', value: 22 }),
  };
  const add = async () => {
    const r = await act(
      () =>
        api('POST', '/api/servers', {
          name: f.name.value,
          host: f.host.value,
          ssh_user: f.ssh_user.value,
          ssh_port: Number(f.ssh_port.value),
        }),
      'Servidor adicionado',
    );
    if (r) render();
  };
  const node = h(
    'div',
    {},
    head('Servidores', 'Máquinas (Docker via SSH) e clusters Kubernetes onde as aplicações podem rodar'),
    h(
      'div',
      { class: 'card', style: 'margin-bottom:16px' },
      list.length
        ? h(
            'table',
            {},
            h(
              'thead',
              {},
              h(
                'tr',
                {},
                ['Nome', 'Endereço', 'Status', 'Aplicações', 'Verificado', ''].map(x => h('th', {}, x)),
              ),
            ),
            h(
              'tbody',
              {},
              list.map(sv =>
                h(
                  'tr',
                  {},
                  h('td', {}, h('b', {}, sv.name)),
                  h(
                    'td',
                    { class: 'mono' },
                    sv.kind === 'kubernetes'
                      ? h('span', {}, badge('running', 'Kubernetes'), ` ${sv.kube_context} · ns ${sv.kube_namespace}`)
                      : `${sv.ssh_user}@${sv.host}:${sv.ssh_port}`,
                  ),
                  h(
                    'td',
                    {},
                    badge(sv.status === 'online' ? 'success' : 'failed', sv.status),
                    sv.status !== 'online' && sv.detail ? h('div', { class: 'muted' }, sv.detail.slice(0, 90)) : '',
                  ),
                  h('td', {}, sv.apps.join(', ') || '—'),
                  h('td', { class: 'muted' }, ago(sv.checked_at)),
                  h(
                    'td',
                    {},
                    can('dev') &&
                      h(
                        'button',
                        {
                          class: 'btn sm',
                          onclick: async () => {
                            await act(() => api('POST', `/api/servers/${sv.id}/check`), 'Verificado');
                            render();
                          },
                        },
                        'Testar',
                      ),
                    ' ',
                    can('admin') &&
                      h(
                        'button',
                        {
                          class: 'btn sm dan',
                          onclick: async () => {
                            if (await ask(`Remover o servidor ${sv.name}?`)) {
                              await act(() => api('DELETE', '/api/servers/' + sv.id), 'Removido');
                              render();
                            }
                          },
                        },
                        'Remover',
                      ),
                  ),
                ),
              ),
            ),
          )
        : empty('Nenhum servidor extra. As aplicações rodam neste computador.'),
    ),
    can('admin') &&
      h(
        'details',
        { class: 'adv', open: !list.length },
        h('summary', {}, '+ Adicionar servidor', h('span', { class: 'hint' }, 'máquina com Docker, acessada por SSH')),
        h(
          'div',
          { class: 'in' },
          h(
            'div',
            { class: 'form' },
            field('Nome', f.name),
            field('Endereço', f.host),
            field('Usuário SSH', f.ssh_user),
            field('Porta SSH', f.ssh_port),
          ),
          h(
            'p',
            { class: 'muted', style: 'margin-top:10px' },
            'Pré-requisitos no servidor: Docker instalado e o usuário no grupo docker. No computador do painel: acesso por chave SSH (sem senha) e o servidor já conhecido em ~/.ssh/known_hosts (rode ',
            h('span', { class: 'mono' }, 'ssh usuario@servidor'),
            ' uma vez). O painel não guarda chaves nem senhas SSH.',
          ),
          h('button', { class: 'btn pri', style: 'margin-top:8px', onclick: add }, 'Adicionar e testar'),
        ),
      ),
    can('admin') && clusterCard(),
  );
  return { node };
}

export { viewServers };
