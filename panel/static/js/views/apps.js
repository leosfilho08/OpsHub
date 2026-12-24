/* Lista, importação e cadastro de aplicações. */
import { act, api, saveJson } from '../core/api.js';
import { h } from '../core/dom.js';
import { APP_STATE, ago, hasUrl, sha7 } from '../core/format.js';
import { go } from '../core/router.js';
import { EXTRA, staff } from '../core/state.js';
import { secret } from '../core/secret.js';
import { badge, empty, field, head, modal, sel, toast } from '../core/ui.js';
import { composeFields } from './app/compose.js';

function importApp() {
  const file = h('input', { type: 'file', accept: '.json' }),
    url = h('input', { placeholder: 'https://github.com/org/repo.git (vazio = usar o do arquivo)' }),
    name = h('input', { placeholder: 'novo nome (opcional)' });
  modal(
    'Importar configuração de aplicação',
    h(
      'div',
      {},
      h(
        'p',
        { class: 'muted' },
        'Cria uma aplicação a partir de um arquivo exportado. Segredos nunca vão no arquivo: o painel avisa quais precisam ser preenchidos.',
      ),
      field('Arquivo .json', file),
      field('Repositório', url),
      field('Nome', name),
    ),
    async () => {
      if (!file.files[0]) {
        toast('escolha o arquivo', true);
        return false;
      }
      let data;
      try {
        data = JSON.parse(await file.files[0].text());
      } catch {
        toast('arquivo inválido', true);
        return false;
      }
      const r = await act(
        () => api('POST', '/api/apps/import', { data, repo_url: url.value || undefined, name: name.value || undefined }),
        'Aplicação importada',
      );
      if (!r) return false;
      if (r.missing_secrets.length || r.notes.length)
        modal(
          'Falta completar',
          h(
            'ul',
            {},
            [...r.missing_secrets.map(k => 'preencher o segredo ' + k), ...r.notes].map(x => h('li', {}, x)),
          ),
        );
      go('#/apps/' + r.id + '/env');
    },
    'Importar',
  );
}

async function viewApps() {
  const apps = await api('GET', '/api/apps');
  const node = h(
    'div',
    {},
    head(
      'Aplicações',
      null,
      staff('dev') && h('button', { class: 'btn', onclick: importApp }, 'Importar configuração'),
      staff('admin') &&
        h(
          'button',
          {
            class: 'btn',
            onclick: async () => {
              const x = await act(() => api('GET', '/api/export'));
              if (x) saveJson(x, 'terabits-painel.json');
            },
          },
          'Exportar tudo',
        ),
      staff('dev') && h('a', { class: 'btn pri', href: '#/apps/new' }, '+ Nova aplicação'),
    ),
    h(
      'div',
      { class: 'card' },
      apps.length
        ? h(
            'table',
            {},
            h(
              'thead',
              {},
              h(
                'tr',
                {},
                ['Nome', 'Situação', 'Repositório', 'Branch', 'Versão atual', 'Último pipeline', 'Endereço'].map(x => h('th', {}, x)),
              ),
            ),
            h(
              'tbody',
              {},
              apps.map(a =>
                h(
                  'tr',
                  {},
                  h('td', {}, h('a', { href: '#/apps/' + a.id }, a.name)),
                  h('td', {}, badge(APP_STATE[a.state][0], APP_STATE[a.state][1])),
                  h('td', { class: 'muted' }, a.repo_url),
                  h('td', {}, a.branch),
                  h('td', { class: 'mono' }, a.current ? sha7(a.current.commit_sha) : '—'),
                  h('td', {}, a.last_deployment ? [badge(a.last_deployment.status), ' ', ago(a.last_deployment.started_at)] : '—'),
                  h('td', {}, a.current && hasUrl(a) && a.url ? h('a', { href: a.url, target: '_blank', rel: 'noopener' }, a.url) : '—'),
                ),
              ),
            ),
          )
        : empty('Nenhuma aplicação cadastrada.'),
    ),
  );
  return { node, poll: true, every: apps.some(a => a.running_pipeline) ? 3000 : 15000 };
}

async function viewNewApp() {
  const tpls = await api('GET', '/api/templates'),
    f = {};
  const inp = (k, ph, v, type) => (f[k] = h('input', { placeholder: ph || '', value: v || '', type: type || 'text' }));
  const preset = () => {
    f.name.value = 'hello-api';
    f.context_dir.value = 'apps/hello-api';
    f.container_port.value = '3000';
    f.health_path.value = '/health';
    f.test_image.value = 'node:22-alpine';
    f.test_command.value = 'npm test';
  };
  const dock = h('pre', { class: 'log', style: 'display:none;margin-top:10px' }),
    tomlBox = h('pre', { class: 'log', style: 'display:none;margin-top:10px' });
  const useTpl = t => {
    f.container_port.value = t.container_port;
    f.health_path.value = t.health_path;
    f.test_image.value = t.test_image;
    f.test_command.value = t.test_command;
    dock.style.display = tomlBox.style.display = 'block';
    dock.textContent = '# Dockerfile sugerido\n' + t.dockerfile;
    tomlBox.textContent = '# terabits.toml sugerido (na raiz do repositório)\n' + t.terabits_toml;
  };
  const compose = composeFields(),
    kind = sel(
      [
        ['web', 'Um container (Dockerfile ou detecção automática)'],
        ['compose', 'Docker Compose (vários serviços juntos)'],
      ],
      'web',
    ),
    dockerfile = field(
      'Dockerfile (se o repositório não tiver, o painel detecta a tecnologia e gera um)',
      inp('dockerfile', 'Dockerfile', 'Dockerfile'),
    ),
    composeOnly = h('div', { class: 'form', style: 'margin-top:10px', hidden: true }, compose.nodes);
  kind.onchange = () => {
    const on = kind.value === 'compose';
    composeOnly.hidden = !on;
    dockerfile.hidden = on;
    if (on && f.health_path.value === '/health') f.health_path.value = '/';
    if (!on && f.health_path.value === '/') f.health_path.value = '/health';
  };
  const node = h(
    'div',
    {},
    head('Nova aplicação', 'Cadastre o repositório; o pipeline faz o resto'),
    await EXTRA.starters(),
    h(
      'div',
      { class: 'card', style: 'margin-bottom:14px' },
      h('h2', {}, 'Comece por um modelo'),
      h(
        'div',
        { class: 'row', style: 'flex-wrap:wrap' },
        tpls.map(t => h('button', { class: 'btn', onclick: () => useTpl(t) }, t.name)),
      ),
      h(
        'p',
        { class: 'muted' },
        'O modelo preenche porta, health check e testes, e mostra um Dockerfile e um terabits.toml de exemplo com boas práticas (usuário não-root, HEALTHCHECK, versão da imagem fixa).',
      ),
      dock,
      tomlBox,
    ),
    h(
      'div',
      { class: 'card' },
      h(
        'div',
        { class: 'row', style: 'margin-bottom:6px' },
        h('button', { class: 'btn sm', onclick: preset }, 'Preencher com o exemplo hello-api'),
        h('span', { class: 'muted' }, 'depois informe o endereço do repositório do projeto'),
      ),
      h(
        'div',
        { class: 'form' },
        field('Como o projeto roda', kind),
        field('Nome (minúsculas, números e hífen)', inp('name', 'minha-api')),
        field('Endereço do repositório Git', inp('repo_url', 'https://github.com/org/repo.git')),
        field(
          'Token de acesso (só para repositório privado)',
          (f.git_token = secret({ placeholder: 'opcional', label: 'Token de acesso' })),
        ),
        field('Branch', inp('branch', 'main', 'main')),
        field('Pasta do código dentro do repositório', inp('context_dir', '.', '.')),
        dockerfile,
        field('Porta do container', inp('container_port', '3000', '3000', 'number')),
        field('Caminho do health check', inp('health_path', '/health', '/health')),
        field('Imagem para rodar os testes (opcional)', inp('test_image', 'node:22-alpine')),
        field('Comando de testes (opcional)', inp('test_command', 'npm test')),
      ),
      composeOnly,
      h(
        'div',
        { class: 'row', style: 'margin-top:14px' },
        h(
          'label',
          { class: 'opt' },
          (f.auto = h('input', { type: 'checkbox', checked: true, style: 'width:auto' })),
          'Publicar automaticamente a cada novo commit',
        ),
        h(
          'label',
          { class: 'opt' },
          (f.trivy = h('input', { type: 'checkbox', checked: true, style: 'width:auto' })),
          'Procurar vulnerabilidades na imagem (avisa, não barra)',
        ),
      ),
      h(
        'div',
        { class: 'row', style: 'margin-top:16px' },
        h(
          'button',
          {
            class: 'btn pri',
            onclick: async () => {
              const body = Object.fromEntries(
                Object.entries(f)
                  .filter(([k]) => !['auto', 'trivy'].includes(k))
                  .map(([k, e]) => [k, e.value]),
              );
              body.kind = kind.value;
              if (kind.value === 'compose') Object.assign(body, compose.values());
              body.auto_deploy = f.auto.checked;
              body.trivy = f.trivy.checked;
              body.container_port = Number(body.container_port);
              const r = await act(() => api('POST', '/api/apps', body), 'Aplicação criada');
              if (!r) return;
              const d = await act(() => api('POST', `/api/apps/${r.id}/deploy`), 'Primeiro pipeline iniciado');
              go(d ? `#/apps/${r.id}/pipelines/${d.deployment}` : '#/apps/' + r.id);
            },
          },
          'Criar e publicar',
        ),
        h('a', { class: 'btn', href: '#/apps' }, 'Cancelar'),
      ),
    ),
  );
  return { node };
}

export { viewApps, viewNewApp };
