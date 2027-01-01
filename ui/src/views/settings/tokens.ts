/* Configurações, Minha conta: tokens de API, com validade e limite do que cada um faz. */
import { act, api } from '../../core/api';
import { fill, h } from '../../core/dom';
import { invalid } from '../../core/form';
import { ago } from '../../core/format';
import { can } from '../../core/state';
import { dataTable } from '../../core/table';
import { alertBox, ask, badge, btn, copy, drawer, empty, field, modal, section, sel, skeleton } from '../../core/ui';

const DAYS = [
  [7, '7 dias'],
  [30, '30 dias'],
  [90, '90 dias'],
  [365, '1 ano'],
];
const SCOPES = [
  ['deploy', 'Só publicar uma aplicação (recomendado para automações)'],
  ['read', 'Só ler: ver a situação, sem mudar nada'],
  ['', 'Tudo o que a minha conta pode'],
];

const power = t =>
  t.scope === 'deploy'
    ? ['Só publica ', h('b', {}, t.app_name)]
    : t.scope === 'read'
      ? 'Só lê'
      : [badge('warning', 'tudo'), ' o que a sua conta pode'];

const until = ts => {
  const left = Math.ceil((ts * 1000 - Date.now()) / 864e5),
    day = new Date(ts * 1000).toLocaleDateString('pt-BR');
  return left <= 7 ? badge('warning', left <= 1 ? 'vence hoje ou amanhã' : `vence em ${left} dias`) : day;
};

function show(token, label) {
  const line = `curl -H "Authorization: Bearer $OPSTEIRA_TOKEN" ${location.origin}/api/me`;
  drawer(
    'Token criado: ' + label,
    'Copie agora. Ele não aparece de novo.',
    h(
      'div',
      {},
      h('div', { class: 'keybox mono' }, token),
      h(
        'div',
        { class: 'mt3' },
        btn('Copiar token', () => copy(token), 'pri', { icon: 'copy' }),
      ),
      h('p', { class: 'hint mt5' }, 'Guarde como segredo no GitHub ou no GitLab, por exemplo com o nome OPSTEIRA_TOKEN. Para testar:'),
      h('pre', { class: 'log' }, line),
    ),
  );
}

async function create(reload) {
  const apps = (await act(() => api('GET', '/api/apps'))) || [];
  const label = h('input', { placeholder: 'GitHub Actions da loja', maxlength: 60 }),
    scope = sel(apps.length ? SCOPES : SCOPES.slice(1), apps.length ? 'deploy' : 'read'),
    app = sel(
      apps.map(a => [a.id, a.name]),
      '',
    ),
    days = sel(DAYS, 90);
  const appField = field('Aplicação', app),
    wide = h(
      'div',
      { class: 'mt3' },
      alertBox('warn', 'Quem tiver este token age como você', 'Prefira um token com limite sempre que der.'),
    );
  const sync = () => {
    appField.hidden = scope.value !== 'deploy';
    wide.hidden = scope.value !== '';
  };
  scope.onchange = sync;
  sync();
  modal(
    'Novo token de API',
    h('div', {}, field('Para que serve', label), field('O que ele pode fazer', scope), appField, wide, field('Vale por', days, 'mt4')),
    async () => {
      if (!label.value.trim()) return invalid(label, 'Diga para que serve: ajuda a saber qual remover depois');
      const body = {
        label: label.value,
        scope: scope.value,
        days: Number(days.value),
        app_id: scope.value === 'deploy' ? Number(app.value) : null,
      };
      const r = await act(() => api('POST', '/api/tokens', body));
      if (!r) return false;
      setTimeout(() => show(r.token, label.value.trim()), 50);
      reload();
    },
    'Criar token',
  );
}

function tokensCard() {
  if (!can('dev')) return null;
  const box = h('div', {}, skeleton(2));
  const load = async () => {
    const rows = await api('GET', '/api/tokens');
    const remove = async t => {
      if (!(await ask(`Remover o token "${t.label}"? O que usa ele para de funcionar na hora.`))) return;
      if (await act(() => api('DELETE', '/api/me/sessions/' + t.id), 'Token removido')) load();
    };
    fill(
      box,
      dataTable({
        key: 'api-tokens',
        rows,
        search: t => t.label + ' ' + (t.app_name || ''),
        placeholder: 'Buscar token',
        size: 10,
        actions: rows.length > 0 && btn('Novo token', () => create(load), 'sm', { icon: 'plus' }),
        none: empty(
          'Nenhum token',
          'Crie um para o seu CI ou um programa falar com a Opsteira.',
          btn('Novo token', () => create(load), 'pri', { icon: 'plus' }),
        ),
        columns: [
          { name: 'Token', sort: t => t.label, cell: t => h('b', {}, t.label) },
          { name: 'O que faz', cell: power },
          {
            name: 'Último uso',
            sort: t => t.last_seen || 0,
            cell: t => h('span', { class: 'muted' }, t.last_seen ? ago(t.last_seen) : 'nunca'),
          },
          { name: 'Validade', sort: t => t.expires_at, cell: t => until(t.expires_at) },
          {
            name: '',
            cls: 'act',
            cell: t => btn('Remover', () => remove(t), 'sm ghost dan', { 'aria-label': 'Remover o token ' + t.label }),
          },
        ],
      }),
    );
  };
  load().catch(e => fill(box, h('p', { class: 'muted' }, e.message)));
  return section('Tokens de API', 'Para o seu CI ou um programa falar com a Opsteira sem a sua senha.', box);
}

export { tokensCard };
