/* Configurações, em abas. Os cartões ficam em views/settings/. */
import { act, api } from '../core/api.js';
import { h } from '../core/dom.js';
import { EXTRA, can, isClient } from '../core/state.js';
import { themeSeg } from '../core/theme.js';
import { field, head } from '../core/ui.js';
import { accessibilityCards } from './settings/accessibility.js';
import { notifyCards } from './settings/notify.js';
import { platformCards } from './settings/platform.js';

// Senha, aparência, sessões e tokens: igual para a equipe e para quem é de um cliente
function accountCards() {
  const old = h('input', { type: 'password', autocomplete: 'current-password' }),
    nw = h('input', { type: 'password', autocomplete: 'new-password' }),
    label = h('input', { placeholder: 'github-actions' }),
    out = h('pre', { class: 'log', style: 'display:none;margin-top:8px' });
  return [
    h(
      'div',
      { class: 'card' },
      h('h2', {}, 'Minha conta'),
      field('Senha atual', old),
      field('Nova senha', nw),
      h(
        'button',
        {
          class: 'btn pri',
          style: 'margin-top:12px',
          onclick: () => act(() => api('POST', '/api/me/password', { old: old.value, new: nw.value }), 'Senha alterada'),
        },
        'Alterar senha',
      ),
      can('dev') && [
        h('h3', { style: 'margin-top:22px' }, 'Token de API (para pipelines externos)'),
        field('Descrição', label),
        h(
          'button',
          {
            class: 'btn',
            style: 'margin-top:10px',
            onclick: async () => {
              const r = await act(() => api('POST', '/api/tokens', { label: label.value || 'api' }));
              if (r) {
                out.style.display = 'block';
                out.textContent = r.token + '\n\n(guarde agora: não será mostrado de novo; vale 90 dias)';
              }
            },
          },
          'Gerar token',
        ),
        out,
      ],
    ),
    h(
      'div',
      { class: 'card' },
      h('h2', {}, 'Aparência'),
      h('p', { class: 'muted' }, 'Automático segue o tema do seu computador.'),
      themeSeg(),
      h('p', { style: 'margin:14px 0 0' }, h('a', { href: '#/settings/acessibilidade' }, 'Tamanho do texto, contraste e efeito do mouse')),
    ),
    EXTRA.accountCard(),
  ];
}

const team = () => !isClient();
const admin = () => team() && can('admin');

// Cada aba tem endereço próprio (#/settings/<id>) e só busca o que ela mostra: [id, nome, explicação, quem vê, conteúdo, uma coluna só?]
const TABS = [
  [
    'conta',
    'Minha conta',
    'Senha, sessões e tokens de API',
    () => true,
    () => [...accountCards(), isClient() && EXTRA.loginCard && EXTRA.loginCard()],
  ],
  ['acessibilidade', 'Acessibilidade', 'Tamanho do texto, contraste, efeito do mouse e dicas', () => true, accessibilityCards],
  ['plataforma', 'Plataforma', 'Integrações, domínios e HTTPS, alertas e imagens base', team, platformCards],
  ['avisos', 'Avisos', 'Por onde o painel avisa você e o que ele avisa', admin, notifyCards, true],
  ['ia', 'Assistente de IA', 'Explica por que um pipeline falhou', admin, () => [EXTRA.aiCard()], true],
  [
    'seguranca',
    'Segurança e acesso',
    'Login, política de segurança e terminal web',
    team,
    () => [EXTRA.loginCard && EXTRA.loginCard(), can('admin') && EXTRA.policyCard(), can('admin') && EXTRA.terminalCard()],
  ],
  ['marca', 'Marca', 'Nome, logo e cores', admin, () => [EXTRA.brandCard()]],
];

async function viewSettings(parts) {
  const tabs = TABS.filter(t => t[3]());
  const cur = tabs.find(t => t[0] === (parts && parts[1])) || tabs[0];
  const cards = await cur[4]();
  const node = h(
    'div',
    {},
    head(isClient() ? 'Minha conta' : 'Configurações', cur[2]),
    h(
      'nav',
      { class: 'tabs', 'aria-label': 'Seções das configurações' },
      tabs.map(t => h('a', { href: '#/settings/' + t[0], class: t === cur ? 'on' : '' }, t[1])),
    ),
    h('div', { class: 'grid settings ' + (cur[5] ? 'one' : 'g2') }, cards),
  );
  return { node };
}

export { viewSettings };
