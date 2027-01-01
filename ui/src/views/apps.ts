/* Lista, importação e cadastro de aplicações. */
import { act, api, saveJson } from '../core/api';
import { h } from '../core/dom';
import { envOf, envTag, ENVIRONMENTS } from '../core/env-tag';
import { invalid, named } from '../core/form';
import { APP_STATE, ago, outcome, outcomeText, repoName, repoPath, sha7 } from '../core/format';
import { stateIcon } from '../core/icons';
import { go } from '../core/router';
import { can, EXTRA, isClient, orgCanCreate, staff } from '../core/state';
import { secret } from '../core/secret';
import { dataTable } from '../core/table';
import { tile } from '../core/tile';
import { badge, btn, crumbs, divider, empty, field, head, item, menuBtn, modal, section, segments, toast } from '../core/ui';
import { composeFields } from './app/compose';
import { servicesNote } from './catalog/on-air';
import { newAppLink } from './org/new-app';
import { tagList } from './app/duplicate';
import { appActions } from './overview';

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
      if (!file.files![0]) {
        return invalid(file, 'Escolha o arquivo');
      }
      let data;
      try {
        data = JSON.parse(await file.files![0].text());
      } catch {
        return invalid(file, 'Este arquivo não é uma configuração exportada pela Opsteira');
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

async function exportAll() {
  const x = await act(() => api('GET', '/api/export'));
  if (x) saveJson(x, 'opsteira-painel.json');
}

const KIND = { web: 'Web', worker: 'Sem porta', cron: 'Agendada', compose: 'Compose' };
const NO_ORG = '-';
const orgOf = a => (a.org ? a.org.name : '');
const GROUPS = [
  ['on', 'No ar', ['live', 'checking']],
  ['timed', 'Agendadas', ['scheduled']],
  ['bad', 'Com problema', ['down', 'failed']],
  ['busy', 'Em andamento', ['running', 'waiting']],
  ['off', 'Paradas', ['stopped']],
  ['new', 'Não publicadas', ['new']],
];

const lastPipeline = a =>
  a.last_deployment
    ? h(
        'a',
        {
          class: 'mark quiet muted',
          href: `#/apps/${a.id}/pipelines/${a.last_deployment.id}`,
          title: outcomeText(a.last_deployment),
        },
        h('span', { class: 'st-' + outcome(a.last_deployment) }, stateIcon(outcome(a.last_deployment))),
        h('span', {}, h('span', { class: 'sr-only' }, outcomeText(a.last_deployment) + ', '), ago(a.last_deployment.started_at)),
      )
    : h('span', { class: 'faint' }, 'nenhuma');

/** A aplicação como cartão, com o logo da tecnologia ou do aplicativo do Catálogo. */
const appTile = (a, repo) =>
  tile({
    name: a.name,
    href: '#/apps/' + a.id,
    logo: a.face.logo,
    kind: [envTag(a), a.face.name || KIND[a.kind] || a.kind],
    badge: badge(APP_STATE[a.state][0], APP_STATE[a.state][1]),
    facts: [
      a.domain ? ['Endereço', h('span', { class: 'clip', title: a.domain }, a.domain)] : null,
      ['Repositório', h('span', { class: 'clip', title: `${repoPath(a.repo_url)}, branch ${a.branch}` }, repo)],
      [
        'Versão',
        a.current ? h('span', { class: 'mono' }, sha7(a.current.commit_sha)) : h('span', { class: 'faint' }, 'ainda não publicada'),
      ],
      ['Última publicação', lastPipeline(a)],
      a.publish_window && a.publish_window.waiting && ['Próxima versão', 'na fila'],
      a.org && !isClient() && ['Organização', a.org.name],
    ],
    tags: tagList(a.tags),
    actions: appActions(a),
  });

async function viewApps() {
  const [apps, services] = await Promise.all([
    api('GET', '/api/apps'),
    isClient() ? null : api('GET', '/api/services/on-air').catch(() => null), // a lista de aplicações não depende disto
  ]);
  const names = (list: string[]) => [...new Set(list)].filter(Boolean).sort((x, y) => x.localeCompare(y));
  const tags = names(apps.flatMap(a => a.tags)),
    orgs = isClient() ? [] : names(apps.map(orgOf)); // quem é de uma organização só vê as dela
  // dois repositórios com o mesmo nome em contas diferentes: aí o caminho inteiro volta a aparecer
  const paths = new Set(apps.map(a => repoPath(a.repo_url))),
    twins = new Set(names([...paths].map(u => repoName(u as string)).filter((n, i, all) => all.indexOf(n) !== i))),
    repoText = url => (twins.has(repoName(url)) ? repoPath(url) : repoName(url));
  const node = h(
    'div',
    {},
    head(
      'Aplicações',
      'O que é publicado a partir dos seus repositórios',
      apps.length > 0 &&
        staff('dev') &&
        menuBtn(
          'Importar e exportar',
          item('upload', 'Importar configuração', importApp),
          staff('admin') && item('download', 'Exportar tudo', exportAll),
        ),
      apps.length > 0 && newAppLink(),
    ),
    dataTable({
      key: 'apps',
      rows: apps,
      brief: a => [a.id, a.name],
      card: a => appTile(a, repoText(a.repo_url)),
      search: a =>
        [a.name, a.face.name, a.repo_url, a.branch, a.domain, KIND[a.kind], ENVIRONMENTS[envOf(a)], orgOf(a), ...a.tags].join(' '),
      placeholder: 'Buscar por nome, repositório, domínio ou etiqueta',
      order: [0, 'asc'],
      filters: [
        {
          id: 'state',
          label: 'Todas as situações',
          options: GROUPS.map(g => [g[0], g[1]]),
          test: (a, v) => GROUPS.find(g => g[0] === v)![2].includes(a.state),
        },
        {
          id: 'kind',
          label: 'Todos os tipos',
          options: Object.entries(KIND).filter(([k]) => apps.some(a => a.kind === k)),
          test: (a, v) => a.kind === v,
        },
        apps.some(a => envOf(a) !== 'prod') && {
          id: 'env',
          label: 'Todos os ambientes',
          options: Object.entries(ENVIRONMENTS).filter(([k]) => apps.some(a => envOf(a) === k)),
          test: (a, v) => envOf(a) === v || !apps.some(x => envOf(x) === v), // o último ambiente filtrado pode ter saído da lista
        },
        orgs.length > 0 && {
          id: 'org',
          label: 'Todas as organizações',
          options: [...orgs.map(o => [o, o]), [NO_ORG, 'Sem organização']],
          test: (a, v) => (v === NO_ORG ? !a.org : orgOf(a) === v || !orgs.includes(v)), // a organização filtrada pode ter saído da lista
        },
        tags.length > 0 && {
          id: 'tag',
          label: 'Todas as etiquetas',
          options: tags.map(t => [t, t]),
          test: (a, v) => a.tags.includes(v) || !tags.includes(v), // a etiqueta filtrada pode ter deixado de existir
        },
      ],
      columns: [
        {
          name: 'Nome',
          sort: a => a.name,
          cell: a => [
            h('a', { href: '#/apps/' + a.id }, a.name),
            ' ',
            envTag(a),
            h('div', { class: 'hint clip appmsg', title: `${repoPath(a.repo_url)}, branch ${a.branch}` }, repoText(a.repo_url)),
            a.org && orgs.length > 0 && h('div', { class: 'hint clip appmsg narrow-only' }, a.org.name),
            tagList(a.tags),
          ],
        },
        orgs.length > 0 && {
          name: 'Organização',
          cls: 'wide-only',
          sort: orgOf,
          cell: a =>
            !a.org
              ? h('span', { class: 'faint' }, '—')
              : can('dev')
                ? h('a', { class: 'quiet', href: '#/clients/' + a.org.id }, a.org.name)
                : a.org.name,
        },
        {
          name: 'Situação',
          brief: true,
          sort: a => APP_STATE[a.state][2],
          cell: a => [
            badge(APP_STATE[a.state][0], APP_STATE[a.state][1]),
            a.publish_window && a.publish_window.waiting && h('div', { class: 'hint' }, 'versão na fila'),
          ],
        },
        { name: 'Tipo', sort: a => KIND[a.kind] || a.kind, cell: a => KIND[a.kind] || a.kind },
        { name: 'Branch', cls: 'wide-only', sort: a => a.branch, cell: a => h('span', { class: 'mono' }, a.branch) },
        {
          name: 'Versão',
          cell: a => (a.current ? h('span', { class: 'sha' }, sha7(a.current.commit_sha)) : h('span', { class: 'faint' }, '—')),
        },
        {
          name: 'Última publicação',
          sort: a => (a.last_deployment ? a.last_deployment.started_at || 0 : 0),
          cell: lastPipeline,
        },
        { name: '', cls: 'act', cell: appActions },
      ].filter(Boolean),
      none: empty(
        'Nenhuma aplicação cadastrada',
        isClient() && !orgCanCreate()
          ? 'As aplicações da sua organização aparecem aqui.'
          : 'O guia lê o seu repositório, ou começa de um projeto pronto, e acompanha até entrar no ar.',
        (staff('dev') || orgCanCreate()) && h('a', { class: 'btn', href: '#/start' }, 'Abrir o guia'),
        staff('dev') && h('button', { class: 'btn', onclick: importApp }, 'Importar configuração'),
      ),
    }),
    servicesNote(services),
  );
  return { node, poll: true, every: apps.some(a => a.running_pipeline) ? 3000 : 15000 };
}

async function viewNewApp() {
  const [tpls, { values: std }] = await Promise.all([api('GET', '/api/templates'), api('GET', '/api/pipeline-defaults')]),
    f: Record<string, any> = {};
  const inp = (k, ph, v?, type?) => (f[k] = h('input', { placeholder: ph || '', value: v || '', type: type || 'text' }));
  const check = (k, title, hint, on) =>
    h(
      'label',
      { class: 'opt' },
      (f[k] = h('input', { type: 'checkbox', checked: on })),
      h('span', {}, title, h('span', { class: 'hint block' }, hint)),
    );
  const dock = h('pre', { class: 'log mt3', hidden: true }),
    tomlBox = h('pre', { class: 'log mt3', hidden: true });
  const useTpl = t => {
    f.container_port.value = t.container_port;
    f.health_path.value = t.health_path;
    f.test_image.value = t.test_image;
    f.test_command.value = t.test_command;
    dock.hidden = tomlBox.hidden = false;
    dock.textContent = '# Dockerfile sugerido\n' + t.dockerfile;
    tomlBox.textContent = '# opsteira.toml sugerido (na raiz do repositório)\n' + t.opsteira_toml;
    toast('Porta, verificação de saúde e testes preenchidos para ' + t.name);
  };
  const preset = () => {
    const values = {
      name: 'hello-api',
      context_dir: 'apps/hello-api',
      container_port: '3000',
      health_path: '/health',
      test_image: 'node:22-alpine',
      test_command: 'npm test',
    };
    for (const [k, v] of Object.entries(values)) f[k].value = v;
    toast('Exemplo hello-api preenchido. Falta o endereço do repositório.');
  };
  const compose = composeFields(),
    composeOnly = h('div', { class: 'form full', hidden: true }, compose.nodes),
    dockerfile = field(
      'Dockerfile',
      inp('dockerfile', 'Dockerfile', 'Dockerfile'),
      '',
      'Sem um no repositório, o painel detecta a tecnologia e gera.',
    );
  let kind = 'web';
  const kinds = segments(
    'Como o projeto roda',
    [
      ['web', 'Um container'],
      ['compose', 'Docker Compose'],
    ],
    kind,
    v => {
      kind = v;
      const on = v === 'compose';
      composeOnly.hidden = !on;
      dockerfile.hidden = on;
      if (on && f.health_path.value === '/health') f.health_path.value = '/';
      if (!on && f.health_path.value === '/') f.health_path.value = '/health';
    },
  );
  named({ ...f, ...compose.fields });
  const create = async () => {
    const missing = ['repo_url', 'name'].find(k => !f[k].value.trim());
    if (missing) {
      invalid(f[missing], missing === 'name' ? 'Dê um nome para a aplicação' : 'Informe o endereço do repositório Git');
      return;
    }
    const checks = ['auto', 'trivy'];
    const body = Object.fromEntries(
      Object.entries(f)
        .filter(([k]) => !checks.includes(k))
        .map(([k, e]) => [k, e.value]),
    );
    Object.assign(body, kind === 'compose' ? compose.values() : {}, {
      kind,
      auto_deploy: f.auto.checked,
      trivy: f.trivy.checked,
      container_port: Number(body.container_port),
    });
    const r = await act(() => api('POST', '/api/apps', body), 'Aplicação criada');
    if (!r) return;
    const d = await act(() => api('POST', `/api/apps/${r.id}/deploy`), 'Primeira publicação iniciada');
    go(d ? `#/apps/${r.id}/pipelines/${d.deployment}` : '#/apps/' + r.id);
  };
  const starters = await EXTRA.starters();
  if (starters) starters.hidden = true;
  const form = h(
    'div',
    {},
    section(
      'Repositório',
      'De onde o código vem. O painel só lê o repositório.',
      h(
        'div',
        { class: 'form' },
        h('div', { class: 'full' }, field('Endereço do repositório Git', inp('repo_url', 'https://github.com/org/repo.git'))),
        field('Nome', inp('name', 'minha-api'), '', 'Minúsculas, números e hífen.'),
        field('Branch', inp('branch', 'main', 'main')),
        field('Pasta do código', inp('context_dir', '.', '.'), '', 'Dentro do repositório. Um ponto é a raiz.'),
        field(
          'Token de acesso',
          (f.git_token = secret({ placeholder: 'opcional', label: 'Token de acesso' })),
          '',
          'Só para repositório privado. Fica cifrado no painel.',
        ),
      ),
    ),
    section(
      'Como roda',
      'Um container só, ou vários serviços juntos com Docker Compose.',
      h('div', { class: 'mb4' }, kinds),
      h(
        'div',
        { class: 'form' },
        dockerfile,
        composeOnly,
        field('Porta do container', inp('container_port', '3000', '3000', 'number')),
        field(
          'Caminho da verificação de saúde',
          inp('health_path', '/health', '/health'),
          '',
          'Precisa responder 200 para a versão entrar no ar.',
        ),
      ),
      dock,
      tomlBox,
    ),
    section(
      'Qualidade',
      'O que precisa passar antes de publicar. Dá para mudar depois.',
      h(
        'div',
        { class: 'form' },
        field('Imagem dos testes', inp('test_image', 'node:22-alpine'), '', 'Opcional.'),
        field('Comando de testes', inp('test_command', 'npm test'), '', 'Opcional. Se falhar, nada é publicado.'),
      ),
      h(
        'div',
        { class: 'mt4' },
        check('auto', 'Publicar a cada novo commit', 'O painel acompanha a branch e publica sozinho.', std.auto_deploy),
        check(
          'trivy',
          'Procurar vulnerabilidades na imagem',
          std.trivy_block ? 'Uma vulnerabilidade crítica impede a publicação.' : 'Avisa o que encontrar, sem barrar a publicação.',
          std.trivy,
        ),
      ),
      h('p', { class: 'hint mt3' }, 'O resto segue a ', h('a', { href: '#/pipeline' }, 'Pipeline padrão'), '.'),
      h(
        'div',
        { class: 'row mt5' },
        btn('Criar e publicar', create, 'pri', { 'data-save': true }),
        h('a', { class: 'btn', href: '#/apps' }, 'Cancelar'),
      ),
    ),
  );
  const source = segments(
    'De onde a aplicação começa',
    [
      ['repo', 'Do meu repositório'],
      ['starter', 'De um projeto pronto'],
    ],
    'repo',
    v => {
      form.hidden = v !== 'repo';
      starters.hidden = v === 'repo';
    },
  );
  const node = h(
    'div',
    {},
    crumbs(['#/apps', 'Aplicações'], [null, 'Nova aplicação']),
    head(
      'Nova aplicação',
      'Cadastre o repositório; o painel testa, monta e publica',
      h('a', { class: 'btn ghost', href: '#/start' }, 'Usar o guia'),
      menuBtn(
        'Usar um exemplo',
        h('div', { class: 'mt' }, 'Preencher para'),
        tpls.map(t => item('spark', t.name, () => useTpl(t))),
        divider(),
        item('spark', 'Exemplo hello-api', preset),
      ),
    ),
    starters && h('div', { class: 'mb4' }, source),
    starters,
    form,
  );
  return { node };
}

export { viewApps, viewNewApp };
