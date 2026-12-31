/* Guia: conectar a conta do GitHub ou do GitLab sem sair da etapa. São os mesmos cadastros de Integrações, GitHub e GitLab. */
import { asError } from '../../core/errors';
import { act, api } from '../../core/api';
import { fill, h } from '../../core/dom';
import { invalid, named } from '../../core/form';
import { secret } from '../../core/secret';
import { alertBox, btn, ext, field, segments, toast } from '../../core/ui';
import { githubApp } from '../integrations/github-app';

const HERE = '#/start/repo';

const PROVIDERS = {
  github: {
    name: 'GitHub',
    key: 'token',
    placeholder: 'ghp_… ou github_pat_…',
    url: 'https://github.com/settings/personal-access-tokens',
    scope: 'Permissões: gravar “Contents”, “Commit statuses” e “Pull requests”; ler “Actions” e “Webhooks”.',
  },
  gitlab: {
    name: 'GitLab',
    key: 'gitlab_token',
    placeholder: 'glpat-…',
    url: 'https://gitlab.com/-/user_settings/personal_access_tokens',
    scope: 'Marque o escopo “api”.',
  },
};

/** Salva o token e já testa. Um token novo que o provedor recusa não fica guardado. */
function tokenForm(id, done) {
  const p = PROVIDERS[id],
    token = secret({ placeholder: p.placeholder, label: 'Token de acesso do ' + p.name }),
    host = h('input', { placeholder: 'gitlab.suaempresa.com', class: 'mono', autocomplete: 'off', inputmode: 'url' }),
    out = h('div', { class: 'mt3', role: 'status' });
  named({ gitlab_hosts: host });
  const connect = async () => {
    fill(out);
    if (!token.value) return invalid(token, 'Cole o token antes de conectar');
    const own = host.value
      .trim()
      .toLowerCase()
      .replace(/^https?:\/\//, '')
      .replace(/\/.*$/, '');
    if (own) {
      const now = await act(() => api('GET', '/api/github'));
      if (!now) return;
      const hosts = [...new Set([...now.settings.gitlab.hosts, own])].join(', ');
      if (!(await act(() => api('PUT', '/api/github', { gitlab_hosts: hosts })))) return;
    }
    if (!(await act(() => api('PUT', '/api/github', { [p.key]: token.value })))) return;
    try {
      const r = await api('POST', '/api/github/test', { provider: id, ...(own && { host: own }) });
      toast(`Conectado como ${r.login}`);
    } catch (e) {
      await api('PUT', '/api/github', { [p.key]: '' }).catch(() => {});
      return fill(out, alertBox('bad', `O ${p.name} não aceitou a conexão`, [asError(e).message, '. O token não foi guardado.']));
    }
    await done();
  };
  token.addEventListener('keydown', e => e.key === 'Enter' && (e.target as HTMLElement).tagName === 'INPUT' && go.click());
  const go = btn('Conectar com o ' + p.name, connect, id === 'gitlab' ? 'pri' : '');
  return h(
    'div',
    {},
    field('Token de acesso', token, '', ['Crie o token em ', ext(p.url, p.name), '. ', p.scope, ' Fica cifrado no painel.']),
    id === 'gitlab' &&
      h(
        'details',
        { class: 'more mt4' },
        h('summary', {}, 'Uso um GitLab próprio'),
        field('Endereço do GitLab', host, '', 'Só o domínio. Vazio usa o gitlab.com.'),
      ),
    h('div', { class: 'mt4' }, go),
    out,
  );
}

const already = name =>
  h('p', {}, `O ${name} já está conectado. Para trocar o token, use `, h('a', { href: '#/integrations/codigo' }, 'Integrações'), '.');

/** d: a resposta de /api/git/repos. done: roda depois de conectar, para a lista aparecer no lugar deste quadro. */
function connectAccount(d, done) {
  const has = name => d.connected.some(c => c.startsWith(name)),
    none = !d.connected.length,
    failed = new URLSearchParams(location.hash.split('?')[1] || '').has('e'),
    waiting = has('GitHub') && !d.repos.some(r => r.provider === 'github'); // falta escolher os repositórios lá no GitHub
  let now = none || waiting || failed || has('GitLab') ? 'github' : 'gitlab';
  const body = h('div', { class: 'mt4' });
  const github = () => [
    githubApp(has('GitHub'), HERE),
    !has('GitHub') && h('details', { class: 'more mt4' }, h('summary', {}, 'Usar um token no lugar'), tokenForm('github', done)),
  ];
  const paint = () => fill(body, now === 'github' ? github() : has('GitLab') ? already('GitLab') : tokenForm('gitlab', done));
  const tabs = segments(
    'Onde está o seu código',
    [
      ['github', 'GitHub'],
      ['gitlab', 'GitLab'],
    ],
    now,
    v => {
      now = v;
      paint();
    },
  );
  if (none) {
    paint();
    return h(
      'section',
      { class: 'card', 'aria-labelledby': 'git-t' },
      h('h2', { id: 'git-t' }, 'Conecte a sua conta'),
      h('p', { class: 'muted mb4' }, 'Uma vez só. Depois você escolhe o repositório em uma lista, inclusive os privados.'),
      tabs,
      body,
    );
  }
  const open = waiting || failed;
  if (open) paint();
  // só pergunta ao GitHub quando a pessoa abre
  return h(
    'details',
    { class: 'more mt4', open, ontoggle: e => e.currentTarget.open && !body.firstChild && paint() },
    h('summary', {}, 'Conectar outra conta ou escolher mais repositórios'),
    h('div', { class: 'mt3' }, tabs),
    body,
  );
}

export { connectAccount };
