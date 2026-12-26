/* Integrações, Docker Hub e registries: os logins para baixar e guardar imagens. */
import { act, api } from '../../core/api.js';
import { credential, credentialState } from '../../core/credential.js';
import { fill, h } from '../../core/dom.js';
import { named } from '../../core/form.js';
import { icon } from '../../core/icons.js';
import { render } from '../../core/router.js';
import { secret } from '../../core/secret.js';
import { can } from '../../core/state.js';
import { badge, btn, drawer, field, section, toast } from '../../core/ui.js';
import { buildCacheSection } from './build-cache.js';
import { dockerHubSections } from './dockerhub.js';

const path = r => '/api/secops/registries/' + r.id;
const opened = new Set(); // continua aberto quando a tela é redesenhada depois de testar

/** Para onde vão as imagens das versões publicadas. */
function publishSection(c, list) {
  const ref = h('input', { value: c.ref, placeholder: 'ghcr.io/sua-empresa', disabled: !can('admin') }),
    user = h('input', { placeholder: 'usuario', autocomplete: 'off' }),
    password = secret({ placeholder: 'token com escrita de pacotes', label: 'Token ou senha' }),
    login = h('div', { class: 'stack mt4' });
  named({ ref, username: user, password });
  const hostOf = () =>
      ref.value
        .trim()
        .toLowerCase()
        .replace(/^https?:\/\//, '')
        .split('/')[0],
    known = () => list.find(r => r.host === hostOf());
  // o login é o do servidor escrito no endereço: se já existe, aparece aqui; se não, é cadastrado junto
  const paint = () => {
    const r = known();
    user.value = r ? r.username : '';
    fill(login, !hostOf() ? null : r ? loginBody(r, user) : [field('Usuário', user), field('Token ou senha', password)]);
  };
  ref.onchange = paint;
  paint();
  const save = async () => {
    const host = hostOf(),
      old = known(),
      isNew = host && !old && (user.value || password.value);
    if (!(await act(() => api('POST', '/api/image-publish', { ref: ref.value }), isNew ? null : 'Salvo: vale no próximo deploy'))) return;
    if (old && user.value.trim() !== old.username) await act(() => api('PATCH', path(old), { username: user.value }));
    if (isNew) {
      const body = { name: host.replace(/[^\w.-]/g, ' '), host, username: user.value, password: password.value };
      const r = await act(() => api('POST', '/api/secops/registries', body));
      if (!r) return;
      await testLogin(r);
    }
    render();
  };
  return section(
    'Guardar as versões',
    'Cada versão aprovada vai para um registry antes do deploy. Se a imagem sumir deste computador, voltar versão busca lá.',
    h(
      'p',
      {},
      badge(...(!c.ref ? ['skipped', 'desligado'] : c.login ? ['success', 'ligado'] : ['warning', 'ligado, sem login cadastrado'])),
    ),
    field('Endereço', ref, '', 'Vazio desliga. O login precisa de permissão de escrita.'),
    login,
    can('admin') && h('div', { class: 'mt4' }, btn('Salvar', save, 'pri')),
  );
}

function addRegistry() {
  const name = h('input', { placeholder: 'GitHub Container Registry' }),
    host = h('input', { placeholder: 'ghcr.io' }),
    user = h('input', { placeholder: 'usuario', autocomplete: 'off' }),
    pass = secret({ placeholder: 'token com leitura de pacotes', label: 'Token ou senha' });
  named({ name, host, username: user, password: pass });
  drawer(
    'Novo registry privado',
    'O token fica cifrado e só é usado durante o pipeline.',
    h('div', {}, field('Nome', name), field('Endereço', host), field('Usuário', user), field('Token ou senha', pass)),
    {
      okLabel: 'Cadastrar',
      onOk: async () => {
        const body = { name: name.value, host: host.value, username: user.value, password: pass.value };
        if (!(await act(() => api('POST', '/api/secops/registries', body), 'Registry cadastrado'))) return false;
        render();
      },
    },
  );
}

async function testLogin(r) {
  const x = await act(() => api('POST', path(r) + '/test', {}));
  if (x) toast(x.ok ? 'Login aceito' : 'Falhou: ' + x.detail, !x.ok);
}

/** Token e usuário de um registry já cadastrado, com testar, trocar e remover. user: campo de quem salva o usuário junto com o resto. */
function loginBody(r, shared) {
  const user = shared || h('input', { value: r.username, autocomplete: 'off' });
  const patch = async (body, msg) => {
    if (await act(() => api('PATCH', path(r), body), msg)) render();
  };
  const test = async () => {
    await testLogin(r);
    render();
  };
  const remove = async () => {
    if (await act(() => api('DELETE', path(r)), 'Registry removido')) render();
  };
  return [
    credential({
      name: 'Token ou senha',
      owner: r.name,
      info: r.credential,
      placeholder: 'novo token',
      saveLabel: 'Salvar token',
      testLabel: 'Testar login',
      onSave: password => patch({ password }, 'Token substituído'),
      onTest: test,
      onRemove: remove,
      removeText: `Remover o registry ${r.name}? As aplicações que baixam imagens de ${r.host} deixam de conseguir.`,
    }),
    field('Usuário', user),
    !shared &&
      h(
        'div',
        {},
        btn('Salvar usuário', () => patch({ username: user.value }, 'Usuário salvo'), 'sm'),
      ),
  ];
}

const registryItem = r =>
  h(
    'details',
    { class: 'it', open: opened.has(r.id), ontoggle: e => (e.target.open ? opened.add(r.id) : opened.delete(r.id)) },
    h(
      'summary',
      { class: 'it-h' },
      h('span', { class: 'logo-box' }, icon('#/docker')),
      h('span', { class: 'grow' }, h('b', {}, r.name), h('span', { class: 'hint' }, `${r.host} · ${r.username}`)),
      credentialState(r.credential),
      h('span', { class: 'chv' }, icon('down')),
    ),
    h('div', { class: 'it-b stack' }, loginBody(r)),
  );

export async function registriesTab() {
  const [list, target] = await Promise.all([api('GET', '/api/secops/registries'), api('GET', '/api/image-publish')]);
  const host = target.ref.split('/')[0],
    others = list.filter(r => r.host !== host);
  return h(
    'div',
    { class: 'sections' },
    dockerHubSections(),
    publishSection(target, list),
    section(
      'Registries privados',
      'Só para baixar imagens que pedem login. As públicas não precisam de cadastro.' +
        (others.length < list.length ? ` O login de ${host} está em “Guardar as versões”.` : ''),
      others.length > 0 && h('div', { class: 'items mb4' }, others.map(registryItem)),
      !others.length && h('p', { class: 'muted' }, others.length < list.length ? 'Nenhum outro cadastrado.' : 'Nenhum cadastrado.'),
      btn('Novo registry', addRegistry),
    ),
    await buildCacheSection(),
  );
}
