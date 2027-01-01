/* Aba Configurar, Geral: domínio, réplicas, dados e acesso ao repositório. O que muda o pipeline fica em Configurar, Pipeline. */
import { act, api, saveJson } from '../../core/api';
import { credential } from '../../core/credential';
import { h } from '../../core/dom';
import { go, render } from '../../core/router';
import { EXTRA, can } from '../../core/state';
import { badge, btn, field, iconBtn, section } from '../../core/ui';
import { browseFiles } from '../files';
import { edited } from '../../core/unsaved';
import { hasUrl } from '../../core/format';
import { accessSection, domainSection, lanSection, maintenanceSection } from './domains';
import { removeApp } from './remove';

const TOML = `[app]
port = 3000
health_path = "/health"

[release]
command = "npm run migrate"

[env]
LOG_LEVEL = "info"

[test]
image = "node:22-alpine"
command = "npm ci && npm test"

[security]
trivy = true

[deploy]
approval = true
backup = true

[[stage]]
name = "lint"
image = "node:22-alpine"
command = "npm ci && npm run lint"
allow_failure = true`;

const table = (cols, rows) =>
  h(
    'table',
    {},
    h(
      'thead',
      {},
      h(
        'tr',
        {},
        cols.map(c => h('th', {}, c || h('span', { class: 'sr-only' }, 'Ações'))),
      ),
    ),
    rows,
  );

function replicasSection(a, servers) {
  const off = !can('dev');
  const count = h('input', { type: 'number', min: 1, max: 10, value: a.replicas, disabled: off });
  const picks = servers.map(s => [s, h('input', { type: 'checkbox', checked: a.server_ids.includes(s.id), disabled: off })]);
  const apply = async () => {
    const body = { replicas: Number(count.value), server_ids: picks.filter(([, i]) => i.checked).map(([s]) => s.id) };
    const r = await act(() => api('POST', `/api/apps/${a.id}/scale`, body), 'Aplicando réplicas');
    if (r) go(r.deployment ? `#/apps/${a.id}/pipelines/${r.deployment}` : `#/apps/${a.id}/config`);
  };
  return section(
    'Réplicas e servidores',
    'As réplicas são divididas entre os servidores marcados. A troca é feita uma por vez; se uma falhar, todas voltam.',
    field('Número de réplicas', count, '', 'De 1 a 10.'),
    h(
      'div',
      { class: 'mt4' },
      h('label', {}, 'Servidores'),
      servers.length
        ? picks.map(([s, i]) =>
            h(
              'label',
              { class: 'opt' },
              i,
              h('span', {}, s.name, ' ', h('span', { class: 'hint' }, s.host)),
              badge(s.status === 'online' ? 'success' : 'failed', s.status),
            ),
          )
        : h('p', { class: 'hint' }, 'Só este computador. Cadastre outros em ', h('a', { href: '#/servers' }, 'Servidores'), '.'),
      servers.length > 0 && h('p', { class: 'hint' }, 'Nenhum marcado significa este computador.'),
    ),
    can('dev') && h('div', { class: 'mt4' }, btn('Aplicar agora', apply, 'pri'), h('span', { class: 'hint ml2' }, 'Não refaz o build.')),
    a.replica_list.length > 0 &&
      h(
        'div',
        { class: 'mt5' },
        table(
          ['Réplica', 'Servidor', 'Porta'],
          h(
            'tbody',
            {},
            a.replica_list.map(r => h('tr', {}, h('td', {}, '#' + r.idx), h('td', {}, r.server), h('td', { class: 'mono' }, r.port))),
          ),
        ),
      ),
  );
}

function volumesSection(a) {
  const compose = a.kind === 'compose',
    edit = can('dev') && !compose,
    rows = h('tbody');
  const add = (n = '', p = '') => {
    const name = h('input', { value: n, placeholder: 'dados', disabled: !edit, 'aria-label': 'Nome do volume' }),
      path = h('input', { value: p, placeholder: '/app/uploads', class: 'mono', disabled: !edit, 'aria-label': 'Caminho no container' });
    const tr = h(
      'tr',
      {},
      h('td', {}, name),
      h('td', {}, path),
      h('td', { class: 'act' }, edit && iconBtn('trash', 'Tirar o volume da lista', () => (tr.remove(), edited(rows)))),
    );
    tr.read = () => ({ name: name.value.trim(), path: path.value.trim() });
    rows.append(tr);
  };
  a.volumes.forEach(v => add(v.name, v.path));
  const save = () =>
    act(
      () =>
        api('PUT', `/api/apps/${a.id}/volumes`, { volumes: [...rows.children].map((t: any) => t.read()).filter(x => x.name || x.path) }),
      'Volumes salvos. Valem na próxima publicação',
    );
  return section(
    'Volumes',
    compose
      ? 'Vêm do arquivo do Compose e entram nos backups. Para mudar, edite o arquivo no repositório.'
      : 'Pastas que sobrevivem às publicações e entram nos backups. Cada servidor tem o seu.',
    edit || a.volumes.length ? table(['Nome', 'Caminho no container', ''], rows) : h('p', { class: 'muted' }, 'Nenhum volume.'),
    edit &&
      h(
        'div',
        { class: 'row mt4' },
        btn('Salvar volumes', save, 'pri'),
        btn('Adicionar volume', () => add(), '', { icon: 'plus' }),
      ),
    can('admin') &&
      a.volumes.length > 0 &&
      a.current_deployment_id &&
      h(
        'p',
        { class: 'mt4' },
        btn('Ver os arquivos', () => browseFiles('app', a.id), '', { icon: 'eye' }),
      ),
  );
}

function groupsSection(a, groups) {
  const toggle = g => e =>
    act(
      () => api(e.target.checked ? 'POST' : 'DELETE', `/api/apps/${a.id}/env-groups/${g.id}`),
      e.target.checked ? 'Grupo vinculado. Reinicie para aplicar' : 'Grupo desvinculado. Reinicie para aplicar',
    );
  return section(
    'Variáveis comuns',
    'Grupos usados por várias aplicações.',
    groups.length
      ? groups.map(g =>
          h(
            'label',
            { class: 'opt' },
            h('input', { type: 'checkbox', checked: a.env_group_ids.includes(g.id), disabled: !can('dev'), onchange: toggle(g) }),
            h('span', {}, g.name, h('span', { class: 'hint' }, ` ${g.vars.length} variáveis`)),
          ),
        )
      : h('p', { class: 'muted' }, 'Nenhum grupo criado. Eles ficam em ', h('a', { href: '#/groups' }, 'Variáveis comuns'), '.'),
  );
}

function repoSection(a) {
  const patch = async (body, msg) => {
    if (await act(() => api('PATCH', `/api/apps/${a.id}`, body), msg)) render();
  };
  const repo = h('input', { value: a.repo_url, class: 'mono', disabled: !can('dev') });
  return section(
    'Repositório',
    'Token para baixar o código de um repositório privado. O status nos commits e o CI usam primeiro o token geral.',
    field('Endereço', repo),
    can('dev') &&
      h(
        'div',
        { class: 'mt3 mb5' },
        btn('Salvar endereço', () => patch({ repo_url: repo.value.trim() }, 'Endereço salvo. Vale na próxima publicação')),
      ),
    credential({
      name: 'Token do Git',
      owner: a.name,
      info: { saved: !!a.has_git_token, hint: '' },
      placeholder: 'token com leitura do repositório',
      saveLabel: 'Salvar token',
      readOnly: !can('dev'),
      onSave: git_token => patch({ git_token }, 'Token salvo'),
      onTest: a.has_git_token && EXTRA.netCheck ? () => EXTRA.netCheck(a) : null,
      testLabel: 'Testar conexão',
    }),
  );
}

function webhookDetails(a) {
  const gl = a.git_provider === 'gitlab';
  return [
    h(
      'div',
      { class: 'kv mt3' },
      h('div', {}, 'Endereço'),
      h('div', { class: 'mono wrap' }, `${location.origin}/api/webhooks/${gl ? 'gitlab' : 'github'}/${a.id}`),
      !gl && [h('div', {}, 'Content type'), h('div', {}, 'application/json')],
      h('div', {}, 'Eventos'),
      h('div', {}, gl ? 'Push, Merge request e Pipeline' : 'Pushes, Pull requests e Workflow runs'),
      h('div', {}, gl ? 'Secret token' : 'Segredo'),
      h('div', { class: 'mono wrap' }, a.webhook_secret || 'visível para dev e admin'),
    ),
  ];
}

async function tabConfig(a) {
  const compose = a.kind === 'compose';
  const [servers, groups] = await Promise.all([api('GET', '/api/servers'), api('GET', '/api/env-groups')]);
  const exportJson = async () => {
    const x = await act(() => api('GET', `/api/apps/${a.id}/export`));
    if (x) saveJson(x, `${a.name}.opsteira.json`);
  };
  const node = h(
    'div',
    { class: 'sections' },
    domainSection(a),
    accessSection(a),
    hasUrl(a) && lanSection(a),
    a.kind !== 'worker' && a.kind !== 'cron' && maintenanceSection(a),
    !compose && replicasSection(a, servers),
    volumesSection(a),
    groupsSection(a, groups),
    repoSection(a),
    EXTRA.hookCard && EXTRA.hookCard(a, webhookDetails(a)),
    section(
      'Como código',
      'Para guardar no Git ou repetir esta aplicação em outro painel.',
      can('dev') &&
        h(
          'div',
          { class: 'row' },
          btn('Exportar JSON', exportJson, '', { icon: 'download' }),
          h('span', { class: 'hint' }, 'Sai sem os segredos.'),
        ),
      h(
        'details',
        { class: 'adv' },
        h('summary', {}, 'Exemplo de opsteira.toml'),
        h('p', { class: 'hint' }, 'Na raiz do repositório, este arquivo vale mais do que a tela a cada publicação.'),
        h('pre', { class: 'log' }, TOML),
      ),
    ),
    can('admin') &&
      section(
        'Excluir aplicação',
        'Ela sai do ar e o histórico é apagado. Os bancos de dados e os volumes ficam. Não dá para desfazer.',
        btn('Excluir aplicação', () => removeApp(a), 'dan', { disabled: a.running_pipeline }),
      ),
  );
  return { node };
}

export { tabConfig };
