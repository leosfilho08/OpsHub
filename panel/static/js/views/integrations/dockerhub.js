/* Docker Hub, em Integrações: login, espelho e reaproveitamento das imagens base. */
import { act, api } from '../../core/api.js';
import { credential, credentialState } from '../../core/credential.js';
import { fill, h } from '../../core/dom.js';
import { invalid } from '../../core/form.js';
import { EXTRA, can } from '../../core/state.js';
import { alertBox, badge, btn, field, section, sel, skeleton, toggle } from '../../core/ui.js';

export function dockerHubSections() {
  const login = h('div', {}, skeleton(2)),
    images = h('div', {});
  const paint = async () => {
    const d = await api('GET', '/api/dockerhub'),
      cred = d.login ? d.login.credential : { saved: false };
    const put = (body, msg) => act(() => api('PUT', '/api/dockerhub', body), msg);
    const user = h('input', { value: d.login ? d.login.username : '', placeholder: 'usuario-do-docker-hub', autocomplete: 'off' });
    const saveToken = async token => {
      if (!user.value.trim()) {
        return invalid(user, 'Informe o usuário do Docker Hub');
      }
      if (await put({ username: user.value.trim(), token }, 'Login salvo')) paint();
    };
    const test = async () => {
      await act(() => api('POST', '/api/dockerhub/test'));
      paint();
    };
    const logout = async () => {
      if (await act(() => api('DELETE', '/api/dockerhub/login'), 'Login removido')) paint();
    };
    fill(
      login,
      h('p', {}, d.login ? credentialState(cred) : badge('skipped', 'baixando sem login')),
      d.login && h('div', { class: 'row mb4' }, h('span', { class: 'muted' }, 'Usuário'), h('b', {}, d.login.username)),
      credential({
        name: 'Token de acesso',
        owner: 'Docker Hub',
        info: cred,
        placeholder: 'dckr_pat_…',
        saveLabel: 'Salvar login',
        before: h('div', { class: 'mb4' }, field('Usuário', user, '', 'O nome de usuário, não o e-mail.')),
        onSave: saveToken,
        onTest: test,
        onRemove: logout,
        removeText: 'Remover o login do Docker Hub? Os próximos deploys voltam a baixar sem login, com limite por IP.',
      }),
      !d.login && h('p', { class: 'hint mt3' }, 'Crie em Docker Hub, Account settings, Personal access tokens, só com leitura.'),
    );
    const [mirrorRow, mirrorOn] = toggle(
      'Usar espelho público',
      'Se o Docker Hub recusar, a imagem vem do espelho com o nome original. O log do pipeline diz de onde veio.',
      d.mirror_enabled,
    );
    const mirrors = h('input', { value: d.mirrors.join(', '), placeholder: d.default_mirrors.join(', ') });
    const policy = sel(
      [
        ['local_first', 'Reaproveitar a cópia local (recomendado)'],
        ['always', 'Buscar sempre a versão mais nova'],
      ],
      d.policy,
    );
    fill(
      images,
      field('Quando a imagem já foi baixada', policy),
      mirrorRow,
      field('Espelhos, em ordem', mirrors, '', 'Separe por vírgula.'),
      h(
        'div',
        { class: 'mt4' },
        btn(
          'Salvar',
          () => put({ policy: policy.value, mirror_enabled: mirrorOn.checked, mirrors: mirrors.value }, 'Preferências salvas'),
          'pri',
        ),
      ),
    );
    try {
      if (sessionStorage.getItem('tb_focus') === 'dockerhub') {
        sessionStorage.removeItem('tb_focus');
        login.closest('.sect').scrollIntoView({ block: 'start' });
      }
    } catch {
      /* navegação privada */
    }
  };
  paint().catch(e => fill(login, h('p', { class: 'muted' }, e.message)));
  const loginSection = section(
    'Docker Hub',
    'Sem login são 100 downloads a cada 6 horas por IP. Vários deploys seguidos esgotam isso e o pipeline falha.',
    login,
  );
  loginSection.id = 'dockerhub-card';
  return [loginSection, section('Imagens base', 'De onde vêm as imagens usadas no build.', images)];
}

// Falha por limite do Docker Hub: atalho direto para a configuração, na tela do pipeline.
const prev = EXTRA.pipelineExtras;

EXTRA.pipelineExtras = (d, a) => {
  const base = prev ? prev(d, a) : null;
  if (!d || d.status !== 'failed' || !d.diagnosis || d.diagnosis.matched !== 'dockerhub_rate' || !can('admin')) return base;
  const focus = () => {
    try {
      sessionStorage.setItem('tb_focus', 'dockerhub');
    } catch {
      /* navegação privada */
    }
  };
  return h(
    'div',
    {},
    h(
      'div',
      { class: 'mb4' },
      alertBox(
        'warn',
        'Limite de downloads do Docker Hub',
        'Configure o login ou o espelho e faça o deploy de novo.',
        h('a', { class: 'btn sm', href: '#/integrations/registries', onclick: focus }, 'Configurar Docker Hub'),
      ),
    ),
    base,
  );
};
