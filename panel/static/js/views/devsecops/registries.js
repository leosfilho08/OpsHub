/* DevSecOps: aba Registries. */
import { act, api } from '../../core/api.js';
import { credential, credentialState } from '../../core/credential.js';
import { h } from '../../core/dom.js';
import { icon } from '../../core/icons.js';
import { render } from '../../core/router.js';
import { secret } from '../../core/secret.js';
import { can, EXTRA } from '../../core/state.js';
import { badge, btn, drawer, field, section, toast } from '../../core/ui.js';

const path = r => '/api/secops/registries/' + r.id;
const opened = new Set(); // continua aberto quando a tela é redesenhada depois de testar

/** Para onde vão as imagens das versões publicadas. */
async function publishSection() {
  const c = await api('GET', '/api/image-publish');
  const ref = h('input', { value: c.ref, placeholder: 'ghcr.io/sua-empresa', disabled: !can('admin') });
  const save = async () => {
    if (await act(() => api('POST', '/api/image-publish', { ref: ref.value }), 'Salvo: vale no próximo deploy')) render();
  };
  return section(
    'Guardar as versões',
    'Cada versão aprovada vai para um registry antes do deploy. Se a imagem sumir deste computador, voltar versão busca lá.',
    h(
      'p',
      {},
      badge(...(!c.ref ? ['skipped', 'desligado'] : c.login ? ['success', 'ligado'] : ['warning', 'ligado, sem login cadastrado'])),
    ),
    field('Endereço', ref, '', 'Precisa do login cadastrado na lista acima, com permissão de escrita. Vazio desliga.'),
    can('admin') && h('div', { class: 'mt4' }, btn('Salvar', save, 'pri')),
  );
}

function addRegistry() {
  const name = h('input', { placeholder: 'GitHub Container Registry' }),
    host = h('input', { placeholder: 'ghcr.io' }),
    user = h('input', { placeholder: 'usuario', autocomplete: 'off' }),
    pass = secret({ placeholder: 'token com leitura de pacotes', label: 'Token ou senha' });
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

function registryItem(r) {
  const user = h('input', { value: r.username, autocomplete: 'off' });
  const patch = async (body, msg) => {
    if (await act(() => api('PATCH', path(r), body), msg)) render();
  };
  const test = async () => {
    const x = await act(() => api('POST', path(r) + '/test', {}));
    if (x) toast(x.ok ? 'Login aceito' : 'Falhou: ' + x.detail, !x.ok);
    render();
  };
  const remove = async () => {
    if (await act(() => api('DELETE', path(r)), 'Registry removido')) render();
  };
  return h(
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
    h(
      'div',
      { class: 'it-b stack' },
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
      h(
        'div',
        {},
        btn('Salvar usuário', () => patch({ username: user.value }, 'Usuário salvo'), 'sm'),
      ),
    ),
  );
}

export async function tabRegistries() {
  const list = await api('GET', '/api/secops/registries');
  return h(
    'div',
    { class: 'sections' },
    section(
      'Registries privados',
      'Só para imagens que pedem login. As públicas não precisam de cadastro.',
      list.length > 0 && h('div', { class: 'items mb4' }, list.map(registryItem)),
      !list.length && h('p', { class: 'muted' }, 'Nenhum cadastrado.'),
      h(
        'div',
        { class: 'row' },
        btn('Novo registry', addRegistry, list.length ? '' : 'pri'),
        h('a', { class: 'hint', href: '#/settings/plataforma' }, 'O login do Docker Hub fica em Configurações, Plataforma'),
      ),
    ),
    await publishSection(),
    EXTRA.buildCacheCard && (await EXTRA.buildCacheCard()),
  );
}
