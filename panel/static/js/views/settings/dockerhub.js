/* Cartão Docker Hub: login, espelho e reaproveitamento das imagens base. */
import { act, api } from '../../core/api.js';
import { fill, h } from '../../core/dom.js';
import { ago } from '../../core/format.js';
import { EXTRA, can } from '../../core/state.js';
import { ask, badge, field, toast } from '../../core/ui.js';

EXTRA.dockerHubCard = () => {
  const box = h(
    'div',
    { class: 'card', id: 'dockerhub-card' },
    h('h2', {}, 'Docker Hub e imagens base'),
    h('p', { class: 'muted' }, 'Carregando…'),
  );
  const paint = async () => {
    const d = await api('GET', '/api/dockerhub');
    const user = h('input', { value: d.login ? d.login.username : '', placeholder: 'usuario-do-docker-hub', autocomplete: 'off' });
    const tok = h('input', {
      type: 'password',
      autocomplete: 'off',
      placeholder: d.login ? '•••••• (salvo; preencha só para trocar)' : 'dckr_pat_…',
    });
    const mirrorOn = h('input', { type: 'checkbox', checked: d.mirror_enabled });
    const mirrors = h('input', { value: d.mirrors.join(', '), placeholder: d.default_mirrors.join(', ') });
    const pol = h(
      'select',
      { 'aria-label': 'Quando baixar a imagem base' },
      h('option', { value: 'local_first', selected: d.policy === 'local_first' }, 'Reaproveitar a cópia local (recomendado)'),
      h(
        'option',
        { value: 'always', selected: d.policy === 'always' },
        'Sempre buscar a versão mais nova (usa a cópia local se o Docker Hub recusar)',
      ),
    );
    const save = async extra => {
      const body = { policy: pol.value, mirror_enabled: mirrorOn.checked, mirrors: mirrors.value, ...(extra || {}) };
      if (await act(() => api('PUT', '/api/dockerhub', body), 'Salvo')) paint();
    };
    const saveLogin = () => {
      if (!user.value.trim()) {
        toast('Informe o usuário do Docker Hub', true);
        return user.focus();
      }
      if (!d.login && !tok.value) {
        toast('Informe o token de acesso', true);
        return tok.focus();
      }
      save({ username: user.value.trim(), ...(tok.value ? { token: tok.value } : {}) });
    };
    const test = async b => {
      b.disabled = true;
      const r = await act(() => api('POST', '/api/dockerhub/test'));
      b.disabled = false;
      if (r) {
        toast(r.ok ? 'Login no Docker Hub ok' : 'Falhou: ' + r.detail, !r.ok);
        paint();
      }
    };
    const logout = async () => {
      if (
        (await ask('Remover o login do Docker Hub? Os próximos deploys voltam a baixar como anônimos (limite por IP).')) &&
        (await act(() => api('DELETE', '/api/dockerhub/login'), 'Login removido'))
      )
        paint();
    };
    const st = d.login
      ? d.login.last_error
        ? badge('failed', 'login com erro')
        : d.login.last_ok
          ? badge('success', 'login ok ' + ago(d.login.last_ok))
          : badge('neutral', 'login salvo, não testado')
      : badge('warning', 'anônimo');
    fill(
      box,
      h('div', { class: 'row' }, h('h2', { style: 'margin:0' }, 'Docker Hub e imagens base'), st),
      h(
        'p',
        { class: 'muted' },
        'Sem login, o Docker Hub permite 100 downloads a cada 6 horas por IP; vários deploys seguidos esgotam isso e o pipeline falha com "toomanyrequests". O OpsHub reaproveita a imagem base já baixada e, se o Docker Hub recusar, busca a mesma imagem num espelho público.',
      ),
      d.login && d.login.last_error && h('p', { class: 'badbox', role: 'alert' }, d.login.last_error),
      h('h3', {}, 'Login (opcional, recomendado)'),
      h(
        'p',
        { class: 'hint', style: 'margin-top:0' },
        'Use um token de acesso com permissão só de leitura (Docker Hub → Account settings → Personal access tokens). O token fica cifrado e só é usado durante o pipeline, numa pasta temporária.',
      ),
      h('div', { class: 'grid g2' }, field('Usuário', user), field('Token de acesso', tok)),
      can('admin') &&
        h(
          'div',
          { class: 'row', style: 'margin-top:8px' },
          h('button', { class: 'btn pri', onclick: saveLogin }, d.login ? 'Atualizar login' : 'Salvar login'),
          d.login && h('button', { class: 'btn', onclick: e => test(e.target) }, 'Testar login'),
          d.login && h('button', { class: 'btn dan', onclick: logout }, 'Remover login'),
        ),
      h('h3', { style: 'margin-top:18px' }, 'Quando a imagem base já foi baixada'),
      pol,
      h('h3', { style: 'margin-top:18px' }, 'Espelho quando o Docker Hub recusar'),
      h(
        'label',
        { class: 'switch' },
        mirrorOn,
        h('span', { class: 'sw' }),
        h(
          'span',
          {},
          h('b', {}, 'Usar espelho público'),
          h(
            'span',
            { class: 'hint', style: 'display:block' },
            'A imagem é baixada do espelho e recebe o nome original, então o Dockerfile não muda. O log do pipeline diz de qual espelho veio.',
          ),
        ),
      ),
      field('Espelhos, em ordem (separados por vírgula)', mirrors),
      can('admin') && h('button', { class: 'btn', style: 'margin-top:8px', onclick: () => save() }, 'Salvar preferências'),
    );
    try {
      if (sessionStorage.getItem('tb_focus') === 'dockerhub') {
        sessionStorage.removeItem('tb_focus');
        box.scrollIntoView({ block: 'start' });
        user.focus();
      }
    } catch {
      /* ignore */
    }
  };
  paint().catch(e => fill(box, h('h2', {}, 'Docker Hub e imagens base'), h('p', { class: 'muted' }, e.message)));
  return box;
};

// Falha por limite do Docker Hub: atalho direto para a configuração, na tela do pipeline.
const prev = EXTRA.pipelineExtras;

EXTRA.pipelineExtras = (d, a) => {
  const base = prev ? prev(d, a) : null;
  if (!d || d.status !== 'failed' || !d.diagnosis || d.diagnosis.matched !== 'dockerhub_rate' || !can('admin')) return base;
  return h(
    'div',
    {},
    h(
      'div',
      { class: 'card warnbox', style: 'margin-bottom:12px' },
      h('b', {}, 'Limite de downloads do Docker Hub. '),
      'Configure o login ou o espelho e faça o deploy de novo. ',
      h(
        'a',
        {
          class: 'btn sm pri',
          href: '#/settings',
          onclick: () => {
            try {
              sessionStorage.setItem('tb_focus', 'dockerhub');
            } catch {
              /* ignore */
            }
          },
        },
        'Configurar Docker Hub',
      ),
    ),
    base,
  );
};
