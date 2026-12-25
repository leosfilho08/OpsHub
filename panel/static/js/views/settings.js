/* Configurações, em abas. Os cartões ficam em views/settings/. */
import { act, api } from '../core/api.js';
import { h } from '../core/dom.js';
import { EXTRA, can, isClient } from '../core/state.js';
import { themeSeg } from '../core/theme.js';
import { btn, field, head, section, tabsNav } from '../core/ui.js';
import { accessibilityCards } from './settings/accessibility.js';
import { notifyCards } from './settings/notify.js';
import { platformCards } from './settings/platform.js';

// Senha, aparência, sessões e tokens: igual para a equipe e para quem é de um cliente
function accountCards() {
  const old = h('input', { type: 'password', autocomplete: 'current-password' }),
    nw = h('input', { type: 'password', autocomplete: 'new-password' }),
    label = h('input', { placeholder: 'github-actions' }),
    out = h('pre', { class: 'log mt2', hidden: true });
  const change = async () => {
    if (await act(() => api('POST', '/api/me/password', { old: old.value, new: nw.value }), 'Senha alterada')) old.value = nw.value = '';
  };
  const token = async () => {
    const r = await act(() => api('POST', '/api/tokens', { label: label.value || 'api' }));
    if (!r) return;
    out.hidden = false;
    out.textContent = r.token + '\n\n(guarde agora: não será mostrado de novo; vale 90 dias)';
  };
  return [
    section(
      'Senha',
      'Ao trocar, as outras sessões são encerradas.',
      h(
        'div',
        { class: 'form' },
        field('Senha atual', old),
        field('Nova senha', nw, '', '10 ou mais caracteres, com maiúscula, minúscula e número.'),
      ),
      h('div', { class: 'mt4' }, btn('Alterar senha', change, 'pri')),
    ),
    EXTRA.loginCard && EXTRA.loginCard(),
    EXTRA.accountCard(),
    can('dev') &&
      section(
        'Token de API',
        'Para pipelines externos chamarem o painel. Vale 90 dias.',
        field('Descrição', label),
        h('div', { class: 'mt3' }, btn('Gerar token', token)),
        out,
      ),
    section(
      'Aparência',
      'O escuro é o padrão. Automático segue o tema do seu computador.',
      themeSeg(),
      h('p', { class: 'hint mt3' }, h('a', { href: '#/settings/acessibilidade' }, 'Tamanho do texto, contraste e efeito do mouse')),
    ),
  ];
}

const team = () => !isClient();
const admin = () => team() && can('admin');

// Cada aba tem endereço próprio (#/settings/<id>) e só busca o que ela mostra: [id, nome, explicação, quem vê, conteúdo, duas colunas com amostra?]
const TABS = [
  ['conta', 'Minha conta', 'Senha, sessões e tokens de API', () => true, accountCards],
  ['acessibilidade', 'Acessibilidade', 'Tamanho do texto, contraste, efeito do mouse e dicas', () => true, accessibilityCards, true],
  ['plataforma', 'Plataforma', 'Integrações, domínios e HTTPS, alertas e imagens base', team, platformCards],
  ['avisos', 'Avisos', 'Por onde o painel avisa você e o que ele avisa', admin, notifyCards],
  ['ia', 'Assistente de IA', 'Explica por que um pipeline falhou', admin, () => [EXTRA.aiCard()]],
  ['seguranca', 'Segurança e acesso', 'Política de segurança e terminal web', admin, () => [EXTRA.policyCard(), EXTRA.terminalCard()]],
  ['marca', 'Marca', 'Nome, logo e cores', admin, () => EXTRA.brandCard()],
];

async function viewSettings(parts) {
  const tabs = TABS.filter(t => t[3]());
  const cur = tabs.find(t => t[0] === (parts && parts[1])) || tabs[0];
  const cards = await cur[4]();
  const node = h(
    'div',
    {},
    head(isClient() ? 'Minha conta' : 'Configurações', cur[2]),
    tabsNav(
      'Seções das configurações',
      tabs.map(t => ['#/settings/' + t[0], t[1]]),
      '#/settings/' + cur[0],
    ),
    h('div', { class: cur[5] ? 'grid settings' : 'sections' }, cards),
  );
  return { node };
}

export { viewSettings };
