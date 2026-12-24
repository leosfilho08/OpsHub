/* Aba Configuração da aplicação. */
import { act, api, saveJson } from '../../core/api.js';
import { h } from '../../core/dom.js';
import { go } from '../../core/router.js';
import { EXTRA, can } from '../../core/state.js';
import { ask, badge, field } from '../../core/ui.js';

async function tabConfig(a) {
  const f = {},
    compose = a.kind === 'compose';
  const I = (k, type) => (f[k] = h('input', { value: a[k] ?? '', type: type || 'text', disabled: !can('dev') }));
  const origin = location.origin,
    gl = a.git_provider === 'gitlab',
    hook = `${origin}/api/webhooks/${gl ? 'gitlab' : 'github'}/${a.id}`;
  const servers = await api('GET', '/api/servers'),
    groups = await api('GET', '/api/env-groups');
  const edit = can('dev') && !compose;
  const vrows = h('tbody');
  const addVol = (n, p) => {
    const nn = h('input', { value: n || '', placeholder: 'dados', disabled: !edit }),
      pp = h('input', { value: p || '', placeholder: '/app/uploads', class: 'mono', disabled: !edit });
    const tr = h(
      'tr',
      {},
      h('td', {}, nn),
      h('td', {}, pp),
      h('td', {}, edit && h('button', { class: 'btn sm dan', onclick: () => tr.remove() }, 'x')),
    );
    tr._g = () => ({ name: nn.value.trim(), path: pp.value.trim() });
    vrows.append(tr);
  };
  a.volumes.forEach(v => addVol(v.name, v.path));
  const gbox = groups.map(g => {
    const c = h('input', {
      type: 'checkbox',
      checked: a.env_group_ids.includes(g.id),
      style: 'width:auto',
      disabled: !can('dev'),
      onchange: e =>
        act(
          () => api(e.target.checked ? 'POST' : 'DELETE', `/api/apps/${a.id}/env-groups/${g.id}`),
          e.target.checked ? 'Grupo vinculado' : 'Grupo desvinculado',
        ),
    });
    return h('label', { class: 'opt' }, c, g.name, h('span', { class: 'muted' }, g.vars.length + ' variáveis'));
  });
  const srvBox = servers.map(sv => {
    const c = h('input', { type: 'checkbox', checked: a.server_ids.includes(sv.id), style: 'width:auto', disabled: !can('dev') });
    c.dataset.id = sv.id;
    return h(
      'label',
      { class: 'opt' },
      c,
      sv.name,
      ' ',
      badge(sv.status === 'online' ? 'success' : 'failed', sv.status),
      h('span', { class: 'muted' }, sv.host),
    );
  });
  const rep = (f.replicas = h('input', { type: 'number', min: 1, max: 10, value: a.replicas, disabled: !can('dev') }));
  const ids = () =>
    srvBox
      .map(l => l.querySelector('input'))
      .filter(c => c.checked)
      .map(c => Number(c.dataset.id));
  const apply = async () => {
    const r = await act(
      () => api('POST', `/api/apps/${a.id}/scale`, { replicas: Number(rep.value), server_ids: ids() }),
      'Aplicando réplicas',
    );
    if (r) go(r.deployment ? `#/apps/${a.id}/pipelines/${r.deployment}` : `#/apps/${a.id}/config`);
  };
  const node = h(
    'div',
    { class: 'grid g2' },
    h(
      'div',
      { class: 'card' },
      h('h2', {}, 'Configuração'),
      h(
        'fieldset',
        { class: 'fgrp' },
        h('legend', {}, 'Código'),
        h(
          'div',
          { class: 'form' },
          field('Branch', I('branch')),
          field('Pasta do código', I('context_dir')),
          !compose && field('Dockerfile', I('dockerfile')),
          field(
            'Novo token do Git (deixe vazio para manter)',
            (f.git_token = h('input', {
              type: 'password',
              placeholder: a.has_git_token ? '•••••• (definido)' : 'não definido',
              disabled: !can('dev'),
            })),
          ),
        ),
      ),
      h(
        'fieldset',
        { class: 'fgrp' },
        h('legend', {}, 'Execução'),
        h(
          'div',
          { class: 'form' },
          field('Porta do container', I('container_port', 'number')),
          field('Health check', I('health_path')),
          field('Memória (ex. 512m)', I('memory')),
          field('CPUs (ex. 1)', I('cpus')),
          field('Domínio (ex. app.empresa.com.br)', I('domain')),
        ),
      ),
      h(
        'fieldset',
        { class: 'fgrp' },
        h('legend', {}, 'Testes e publicação'),
        h(
          'div',
          { class: 'form' },
          field('Imagem de testes', I('test_image')),
          field('Comando de testes', I('test_command')),
          !compose && field('Comando de release (ex.: migração do banco; roda antes de publicar)', I('release_command')),
        ),
      ),
      h(
        'fieldset',
        { class: 'fgrp' },
        h('legend', {}, 'Automação e proteção'),
        h(
          'div',
          { class: 'row', style: 'flex-wrap:wrap' },
          h(
            'label',
            { class: 'opt' },
            (f.auto_deploy = h('input', { type: 'checkbox', checked: !!a.auto_deploy, style: 'width:auto', disabled: !can('dev') })),
            'Deploy automático a cada commit',
          ),
          h(
            'label',
            { class: 'opt' },
            (f.require_approval = h('input', {
              type: 'checkbox',
              checked: !!a.require_approval,
              style: 'width:auto',
              disabled: !can('dev'),
            })),
            'Exigir aprovação de um administrador',
          ),
          h(
            'label',
            { class: 'opt' },
            (f.backup_before_deploy = h('input', {
              type: 'checkbox',
              checked: !!a.backup_before_deploy,
              style: 'width:auto',
              disabled: !can('dev'),
            })),
            'Backup dos bancos e volumes antes de cada deploy',
          ),
          h(
            'label',
            { class: 'opt' },
            (f.trivy = h('input', { type: 'checkbox', checked: !!a.trivy, style: 'width:auto', disabled: !can('dev') })),
            'Procurar vulnerabilidades (Trivy)',
          ),
          h(
            'label',
            { class: 'opt' },
            (f.trivy_block = h('input', { type: 'checkbox', checked: !!a.trivy_block, style: 'width:auto', disabled: !can('dev') })),
            'CVE crítica bloqueia o deploy',
          ),
        ),
      ),
      can('dev') &&
        h(
          'div',
          { class: 'row', style: 'margin-top:14px' },
          h(
            'button',
            {
              class: 'btn pri',
              onclick: async () => {
                const b = {};
                for (const k of [
                  'branch',
                  'context_dir',
                  'dockerfile',
                  'health_path',
                  'test_image',
                  'test_command',
                  'memory',
                  'cpus',
                  'domain',
                  'release_command',
                ])
                  if (f[k]) b[k] = f[k].value;
                b.container_port = Number(f.container_port.value);
                b.auto_deploy = f.auto_deploy.checked;
                b.require_approval = f.require_approval.checked;
                b.backup_before_deploy = f.backup_before_deploy.checked;
                b.trivy = f.trivy.checked;
                b.trivy_block = f.trivy_block.checked;
                if (f.git_token.value) b.git_token = f.git_token.value;
                await act(() => api('PATCH', `/api/apps/${a.id}`, b), 'Configuração salva');
              },
            },
            'Salvar',
          ),
          can('admin') &&
            h(
              'button',
              {
                class: 'btn dan right',
                onclick: async () => {
                  const sure = await ask(
                    `Remover a aplicação ${a.name}? O container e o histórico saem do painel. Digite o nome para confirmar.`,
                    {
                      type: a.name,
                    },
                  );
                  if (sure && (await act(() => api('DELETE', '/api/apps/' + a.id), 'Aplicação removida'))) go('#/apps');
                },
              },
              'Remover aplicação',
            ),
        ),
    ),
    h(
      'div',
      {},
      !compose &&
        h(
          'div',
          { class: 'card', style: 'margin-bottom:16px' },
          h('h2', {}, 'Réplicas e servidores'),
          h(
            'p',
            { class: 'muted' },
            'As réplicas são distribuídas em rodízio entre os servidores marcados (nenhum marcado = este computador). A atualização é uma réplica por vez; se uma falhar, todas voltam para a versão anterior.',
          ),
          field('Número de réplicas (1 a 10)', rep),
          h(
            'div',
            { style: 'margin-top:10px' },
            servers.length ? srvBox : h('span', { class: 'muted' }, 'Nenhum servidor cadastrado — veja a aba Servidores.'),
          ),
          a.replica_list.length
            ? h(
                'table',
                { style: 'margin-top:12px' },
                h(
                  'thead',
                  {},
                  h(
                    'tr',
                    {},
                    ['Réplica', 'Servidor', 'Porta'].map(x => h('th', {}, x)),
                  ),
                ),
                h(
                  'tbody',
                  {},
                  a.replica_list.map(r => h('tr', {}, h('td', {}, '#' + r.idx), h('td', {}, r.server), h('td', { class: 'mono' }, r.port))),
                ),
              )
            : null,
          can('dev') && h('button', { class: 'btn pri', style: 'margin-top:12px', onclick: apply }, 'Aplicar agora (sem rebuild)'),
        ),
      h(
        'div',
        { class: 'card', style: 'margin-bottom:16px' },
        h('h2', {}, 'Volumes persistentes'),
        h(
          'p',
          { class: 'muted' },
          compose
            ? 'Vêm do arquivo do Compose e entram nos backups. Para mudar, edite o arquivo no repositório.'
            : 'Pastas que sobrevivem a novos deploys (uploads, arquivos). Entram nos backups. Em vários servidores, cada servidor tem o seu volume.',
        ),
        h(
          'table',
          {},
          h(
            'thead',
            {},
            h(
              'tr',
              {},
              ['Nome', 'Caminho no container', ''].map(x => h('th', {}, x)),
            ),
          ),
          vrows,
        ),
        can('dev') &&
          !compose &&
          h(
            'div',
            { class: 'row', style: 'margin-top:10px' },
            h('button', { class: 'btn sm', onclick: () => addVol('', '') }, '+ Volume'),
            h(
              'button',
              {
                class: 'btn pri sm',
                onclick: () =>
                  act(
                    () =>
                      api('PUT', `/api/apps/${a.id}/volumes`, {
                        volumes: [...vrows.children].map(t => t._g()).filter(x => x.name || x.path),
                      }),
                    'Volumes salvos (valem no próximo deploy)',
                  ),
              },
              'Salvar volumes',
            ),
          ),
      ),
      h(
        'div',
        { class: 'card', style: 'margin-bottom:16px' },
        h('h2', {}, 'Variáveis comuns'),
        groups.length
          ? [h('p', { class: 'muted' }, 'Grupos compartilhados entre aplicações. Reinicie ou faça deploy para aplicar.'), ...gbox]
          : h('span', { class: 'muted' }, 'Nenhum grupo criado — veja o menu Variáveis comuns.'),
      ),
      EXTRA.domainCard && EXTRA.domainCard(a, f.domain),
      h(
        'details',
        { class: 'adv' },
        h('summary', {}, 'Avançado', h('span', { class: 'hint' }, 'deploy a cada commit (webhook), configuração e pipeline como código')),
        h(
          'div',
          { class: 'in' },
          h(
            'div',
            { class: 'card', style: 'margin-bottom:16px' },
            h('h2', {}, 'Configuração como código'),
            h(
              'p',
              { class: 'muted' },
              'Exporta esta aplicação em JSON (sem segredos) para versionar no Git ou criar um ambiente idêntico em outro painel.',
            ),
            can('dev') &&
              h(
                'button',
                {
                  class: 'btn',
                  onclick: async () => {
                    const x = await act(() => api('GET', `/api/apps/${a.id}/export`));
                    if (x) saveJson(x, `${a.name}.terabits.json`);
                  },
                },
                'Exportar configuração',
              ),
          ),
          h(
            'div',
            { class: 'card', style: 'margin-bottom:16px' },
            h('h2', {}, 'Pipeline como código'),
            h('p', { class: 'muted' }, 'Coloque um arquivo terabits.toml na raiz do repositório. Ele sobrescreve esta tela a cada deploy:'),
            h(
              'pre',
              { class: 'log' },
              '[app]\nport = 3000\nhealth_path = "/health"\n\n[release]\ncommand = "npm run migrate"\n\n[env]\nLOG_LEVEL = "info"\n\n[test]\nimage = "node:22-alpine"\ncommand = "npm ci && npm test"\n\n[security]\ntrivy = true\n\n[deploy]\napproval = true\nbackup = true\n\n[[stage]]\nname = "lint"\nimage = "node:22-alpine"\ncommand = "npm ci && npm run lint"\nallow_failure = true',
            ),
          ),
          EXTRA.hookCard && EXTRA.hookCard(a),
          h(
            'div',
            { class: 'card' },
            h('h2', {}, 'Deploy a cada commit'),
            h(
              'p',
              { class: 'muted' },
              'Sem fazer nada, o painel consulta o repositório a cada minuto e publica commits novos. Para resposta instantânea use o webhook do ' +
                (gl ? 'GitLab' : 'GitHub') +
                ' (exige o painel acessível pela internet, por exemplo com um túnel):',
            ),
            h(
              'div',
              { class: 'kv' },
              h('div', {}, 'URL'),
              h('div', { class: 'mono' }, hook),
              ...(gl
                ? [
                    h('div', {}, 'Eventos'),
                    h('div', {}, 'Push events, Merge request events (previews) e Pipeline events (CI)'),
                    h('div', {}, 'Secret token'),
                    h('div', { class: 'mono' }, a.webhook_secret || '(visível para dev/admin)'),
                  ]
                : [
                    h('div', {}, 'Content type'),
                    h('div', {}, 'application/json'),
                    h('div', {}, 'Eventos'),
                    h('div', {}, 'Pushes, Pull requests (para previews) e Workflow runs (para o CI)'),
                    h('div', {}, 'Segredo'),
                    h('div', { class: 'mono' }, a.webhook_secret || '(visível para dev/admin)'),
                  ]),
            ),
          ),
        ),
      ),
    ),
  );
  return { node };
}

export { tabConfig };
