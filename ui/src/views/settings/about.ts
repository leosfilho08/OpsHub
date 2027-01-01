/* Aba Sobre: a versão do painel, com o que ele é feito e onde está o projeto. O servidor só manda as versões para o administrador. */
import { api } from '../../core/api';
import { appLogo } from '../../core/app-logo';
import { h } from '../../core/dom';
import { badge, btn, copy, ext, kv, section } from '../../core/ui';

function news(p) {
  if (!p.updates) return 'Pelo instalador, no servidor';
  if (p.behind)
    return [badge('warning', 'há atualização'), ' ', h('a', { href: '#/doctor' }, p.latest ? `Ver a ${p.latest}` : 'Ver o que mudou')];
  return [
    p.checked_at ? badge('success', 'em dia') : 'Ainda não verificada',
    ' ',
    h('a', { href: '#/doctor' }, 'Verificar em Diagnóstico'),
  ];
}

const named = p => `Opsteira ${p.version}` + (p.exact ? '' : ', com mudanças ainda sem número');

/** O texto para pedir ajuda: só versões, sem endereço, nome de pessoa ou senha. */
const report = (p, tools) =>
  [
    named(p) + (p.sha ? ` (código ${p.sha})` : ''),
    `Sistema: ${p.system}`,
    ...tools.map(t => `${t.name}: ${t.version || 'não está rodando'}`),
    `Navegador: ${navigator.userAgent}`,
  ].join('\n');

const versionCard = (p, tools) =>
  section(
    'Versão',
    'O que está instalado neste servidor.',
    kv({
      Painel: named(p),
      'Data da versão': p.date,
      Código: p.sha && h('code', {}, p.sha),
      Atualização: h('span', {}, news(p)),
      Sistema: p.system,
    }),
    h(
      'div',
      { class: 'mt4' },
      btn('Copiar informações', () => copy(report(p, tools), 'Informações copiadas'), '', { icon: 'copy' }),
      h('p', { class: 'hint mt2' }, 'Para colar quando pedir ajuda. Leva só as versões, sem endereço, nomes ou senhas.'),
    ),
  );

const tool = t =>
  h(
    'li',
    {},
    appLogo(t.name, t.logo),
    h('div', { class: 'grow' }, h('b', {}, t.name), h('div', { class: 'hint' }, t.why)),
    t.version != null && h('span', { class: t.version ? 'mono small' : 'faint small' }, t.version || 'não está rodando'),
  );

function toolsCard(tools, admin) {
  const places = [...new Set(tools.map(t => t.where))];
  return section(
    'Tecnologias',
    admin ? 'As ferramentas de código aberto do painel, com a versão lida neste servidor.' : 'As ferramentas de código aberto do painel.',
    places.map(place => [h('h3', {}, place as string), h('ul', { class: 'made' }, tools.filter(t => t.where === place).map(tool))]),
    !admin && h('p', { class: 'hint mt3' }, 'As versões aparecem só para administradores.'),
  );
}

const projectCard = p =>
  section(
    'Projeto',
    'Para aprender a usar e ver como foi feito.',
    h(
      'ul',
      { class: 'made' },
      h(
        'li',
        {},
        h(
          'div',
          { class: 'grow' },
          ext(p.manual, 'Manual da plataforma'),
          h('div', { class: 'hint' }, 'Cada tela explicada, com exemplos'),
        ),
      ),
      h(
        'li',
        {},
        h(
          'div',
          { class: 'grow' },
          ext(p.home, p.home.startsWith('https://github.com/') ? 'Código no GitHub' : 'Código do projeto'),
          h('div', { class: 'hint' }, 'O programa inteiro, com as mudanças de cada versão'),
        ),
      ),
    ),
  );

export async function aboutCards() {
  const r = await api('GET', '/api/about');
  return [r.panel && versionCard(r.panel, r.made_with), toolsCard(r.made_with, !!r.panel), r.project.home && projectCard(r.project)];
}
