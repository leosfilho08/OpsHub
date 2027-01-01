/* Integrações, GitHub e GitLab: tokens, status no commit e CI antes de publicar. */
import { act, api } from '../../core/api';
import { credential, credentialState } from '../../core/credential';
import { h } from '../../core/dom';
import { icon } from '../../core/icons';
import { render } from '../../core/router';
import { can } from '../../core/state';
import { dataTable } from '../../core/table';
import { badge, btn, empty, ext, field, item, menu, section, toast, toggle } from '../../core/ui';
import { githubApp } from './github-app';

const save = async (body, msg) => {
  if (await act(() => api('PUT', '/api/github', body), msg)) render();
};
const test = provider => async () => {
  const r = await act(() => api('POST', '/api/github/test', { provider }));
  if (r) toast(`Conectado como ${r.login}${r.host ? ' em ' + r.host : ''}`);
  render();
};

/** Situação para quem não administra: só se há token, sem os detalhes da credencial */
const plainState = set => badge(set ? 'info' : 'skipped', set ? 'credencial cadastrada' : 'não configurado');

function providerSection({ id, name, text, info, isSet, key, placeholder, keyUrl, button, extra }: Record<string, any>) {
  const token = [
    h('p', {}, info ? credentialState(info) : plainState(isSet)),
    can('admin') &&
      info &&
      credential({
        name: 'Token de acesso',
        owner: name,
        info,
        placeholder,
        saveLabel: 'Salvar token',
        onSave: token => save({ [key]: token }, 'Token salvo. Teste a conexão quando quiser'),
        onTest: test(id),
        onRemove: () => save({ [key]: '' }, 'Token removido'),
        removeText: `Remover o token do ${name}? O status nos commits e a leitura do CI param até você cadastrar outro.`,
      }),
    !isSet && can('admin') && h('p', { class: 'hint mt3' }, 'Crie o token em ', ext(keyUrl, name), '.'),
    can('admin') && h('p', { class: 'hint mt3' }, text),
  ];
  return section(
    name,
    'O painel usa esta conta para baixar o código, mostrar o resultado nos commits e ler o CI.',
    button,
    button ? h('details', { class: 'more', open: isSet }, h('summary', {}, 'Usar um token no lugar'), token) : token,
    extra,
  );
}

function hostsField(hosts) {
  const input = h('input', { value: hosts.join(', '), placeholder: 'gitlab.suaempresa.com', class: 'mono', disabled: !can('admin') });
  return h(
    'div',
    { class: 'mt5' },
    field('GitLab próprio', input, '', 'Separe por vírgula. O token só é enviado para o gitlab.com e para estes endereços.'),
    can('admin') &&
      h(
        'div',
        { class: 'mt3' },
        btn('Salvar endereços', () => save({ gitlab_hosts: input.value }, 'Endereços salvos')),
      ),
  );
}

function ciCell(r) {
  const last = r.state && r.state.last;
  if (!r.is_git) return h('span', { class: 'muted' }, 'não usa Git remoto');
  if (!r.has_token) return badge('warning', 'sem token');
  if (!last) return h('span', { class: 'muted' }, 'nenhuma execução');
  const kind =
    last.conclusion === 'success' ? 'success' : last.conclusion === 'failure' ? 'failed' : last.conclusion ? 'skipped' : 'running';
  return h(
    'div',
    { class: 'row' },
    badge(kind, last.conclusion || 'em execução'),
    last.html_url && ext(last.html_url, last.name || 'ver execução'),
  );
}

async function toggleCi(r) {
  const msg = r.require_ci ? 'CI não é mais exigido' : 'CI agora é exigido';
  if (await act(() => api('PATCH', `/api/apps/${r.app_id}`, { require_ci: !r.require_ci }), msg)) render();
}

const STEPS = ['push', 'CI do repositório', 'exigir CI', 'deploy'];
const PROVIDER = { github: 'GitHub', gitlab: 'GitLab' };

const appsTable = apps =>
  dataTable({
    key: 'git-apps',
    rows: apps,
    order: [0, 'asc'],
    search: r => r.app + ' ' + r.repo_url,
    placeholder: 'Buscar aplicação ou repositório',
    columns: [
      {
        name: 'Aplicação',
        sort: r => r.app,
        cell: r => [
          h('a', { href: '#/apps/' + r.app_id }, h('b', {}, r.app)),
          h('div', { class: 'hint mono' }, r.repo_url.replace(/^https?:\/\//, '')),
        ],
      },
      { name: 'Provedor', sort: r => r.provider || '', cell: r => PROVIDER[r.provider] || 'Outro Git' },
      { name: 'Último CI', cell: ciCell },
      {
        name: 'Sucesso',
        sort: r => (r.state && r.state.success_ratio) || 0,
        cell: r => (r.state && r.state.success_ratio != null ? Math.round(r.state.success_ratio * 100) + '%' : '—'),
      },
      { name: 'PRs abertos', sort: r => (r.state && r.state.open_pulls) || 0, cell: r => (r.state ? r.state.open_pulls : '—') },
      {
        name: 'Exige CI',
        sort: r => Number(r.require_ci),
        cell: r => (r.require_ci ? badge('success', 'sim') : h('span', { class: 'muted' }, 'não')),
      },
      {
        name: '',
        cls: 'act',
        cell: r =>
          can('dev') &&
          r.is_git &&
          menu(
            'Ações de ' + r.app,
            item('shield', r.require_ci ? 'Não exigir CI para publicar' : 'Exigir CI para publicar', () => toggleCi(r)),
          ),
      },
    ],
    none: empty('Nenhuma aplicação', 'Cadastre uma aplicação com repositório para ver o CI aqui.'),
  });

/** Quem pode escolher repositórios com a conta da plataforma, sem colar um token por aplicação. */
function accountSection(devs) {
  const [row, on] = toggle(
    'Desenvolvedores da equipe também podem usar',
    'Desligado, só administradores. Quem usa enxerga a lista de repositórios que o token alcança, inclusive os privados.',
    devs,
  );
  on.onchange = () =>
    act(
      () => api('PUT', '/api/git/account', { devs: on.checked }),
      on.checked ? 'Desenvolvedores já podem escolher repositórios da conta' : 'Só administradores usam a conta',
    );
  return section(
    'Escolher repositórios da conta',
    'No guia de publicação, a lista de repositórios vem destes tokens, e as aplicações novas baixam o código com eles.',
    row,
    h('p', { class: 'hint mt3' }, 'Quem é de uma organização nunca vê a conta da plataforma. O que já foi publicado continua como está.'),
  );
}

async function gitTab() {
  const g = await api('GET', '/api/github'),
    st = g.settings,
    gl = st.gitlab || {};
  return h(
    'div',
    {},
    h(
      'div',
      { class: 'sections' },
      providerSection({
        id: 'github',
        button: can('admin') && githubApp(st.app_set),
        name: 'GitHub',
        text: 'Permissões do token: gravar “Commit statuses”, “Contents” e “Pull requests”; ler “Actions” e “Webhooks”. Com “Contents” só de leitura, tudo funciona, menos os pull requests que o painel abre.',
        info: st.credential,
        isSet: st.token_set,
        key: 'token',
        placeholder: 'ghp_… ou github_pat_…',
        keyUrl: 'https://github.com/settings/personal-access-tokens',
      }),
      providerSection({
        id: 'gitlab',
        name: 'GitLab',
        text: 'Token pessoal ou de projeto com o escopo “api”. Cada aplicação também pode ter o próprio token.',
        info: gl.credential,
        isSet: gl.token_set,
        key: 'gitlab_token',
        placeholder: 'glpat-…',
        keyUrl: 'https://gitlab.com/-/user_settings/personal_access_tokens',
        extra: hostsField(gl.hosts || []),
      }),
      can('admin') && accountSection(st.devs),
      section(
        'Como funciona',
        'O caminho de cada push até a produção.',
        h(
          'div',
          { class: 'trail' },
          STEPS.map((t, i) => [i > 0 && h('span', { class: 'arrow' }, icon('arrow')), h('span', { class: 'step' }, t)]),
        ),
        h(
          'ul',
          { class: 'mt3' },
          h('li', {}, 'Cada publicação envia o status “opsteira/deploy” no commit.'),
          h('li', {}, 'Com “exigir CI”, a publicação só segue se os testes do commit passarem.'),
          h('li', {}, 'Voltar versão e mudar réplicas não esperam o CI.'),
        ),
      ),
    ),
    h('h2', { class: 'mt6 mb3' }, 'Aplicações'),
    appsTable(g.apps),
  );
}

export { gitTab };
