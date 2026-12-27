/* Conectar o GitHub por um botão: o aplicativo é criado e autorizado nas páginas do GitHub. */
import { act, api } from '../../core/api';
import { fill, h } from '../../core/dom';
import { named } from '../../core/form';
import { count } from '../../core/format';
import { render } from '../../core/router';
import { alertBox, ask, badge, btn, ext, field, skeleton } from '../../core/ui';

/** Leva a pessoa ao GitHub com a ficha do aplicativo já preenchida. Ela volta sozinha para esta tela. */
async function connect(owner) {
  const r = await act(() => api('POST', '/api/github/app', { owner }));
  if (!r) return;
  const form = h(
    'form',
    { method: 'post', action: r.url, hidden: true },
    h('input', { type: 'hidden', name: 'manifest', value: r.manifest }),
  );
  document.body.append(form);
  form.submit();
}

function offer() {
  const owner = h('input', { placeholder: 'minha-empresa', autocomplete: 'off' });
  named({ owner });
  return h(
    'div',
    {},
    h(
      'p',
      {},
      'O GitHub pede para confirmar o nome do aplicativo e, depois, em quais repositórios ele pode entrar. São dois cliques lá, e você volta para cá.',
    ),
    h(
      'div',
      { class: 'mt4' },
      btn('Conectar com o GitHub', () => connect(owner.value.trim()), 'pri', { icon: 'link' }),
    ),
    h(
      'details',
      { class: 'more mt4' },
      h('summary', {}, 'Os repositórios são de uma organização'),
      field('Nome da organização no GitHub', owner, '', 'Você precisa ser dono dela. Vazio conecta a sua conta.'),
    ),
  );
}

function connected(s) {
  const remove = async () => {
    if (
      !(await ask('Desconectar o GitHub? As publicações dos repositórios privados param até você conectar de novo ou cadastrar um token.'))
    )
      return;
    if (await act(() => api('DELETE', '/api/github/app'), 'Desconectado')) render();
  };
  const none = !s.problem && !s.repos;
  return h(
    'div',
    {},
    h(
      'p',
      {},
      badge(s.problem ? 'failed' : none ? 'warning' : 'success', s.problem ? 'sem acesso' : none ? 'falta um passo' : 'conectado'),
      ' Conta ',
      h('b', {}, s.owner),
      s.repos > 0 && `, ${s.all ? 'todos os repositórios' : count(s.repos, 'repositório escolhido', 'repositórios escolhidos')}`,
    ),
    s.problem && alertBox('bad', 'O GitHub não respondeu como esperado', s.problem),
    none && h('p', {}, 'O aplicativo foi criado, mas ainda não pode entrar em nenhum repositório.'),
    h(
      'div',
      { class: 'row mt4' },
      h('a', { class: 'btn' + (none ? ' pri' : ''), href: s.install }, 'Escolher os repositórios'),
      btn('Desconectar', remove, 'ghost dan'),
    ),
    h('p', { class: 'hint mt3' }, 'Para apagar o aplicativo de vez, use a página dele no ', ext(s.manage, 'GitHub'), '.'),
  );
}

/** O quadro da conexão. Pergunta ao GitHub na hora, sem segurar o resto da tela. */
export function githubApp(isSet) {
  const failed = new URLSearchParams(location.hash.split('?')[1] || '').get('e');
  const box = h('div', { class: 'mb4' }, isSet ? skeleton(2) : offer());
  if (isSet)
    api('GET', '/api/github/app')
      .then(s => fill(box, s.connected ? connected(s) : offer()))
      .catch(e => fill(box, alertBox('bad', 'Não foi possível conferir a conexão', e.message)));
  return h('div', {}, failed && h('div', { class: 'mb4' }, alertBox('bad', 'O GitHub não foi conectado', failed)), box);
}
