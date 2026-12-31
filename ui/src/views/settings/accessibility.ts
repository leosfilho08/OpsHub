/* Aba Acessibilidade: tudo muda na hora, vale para a pessoa em qualquer computador e tem uma área para experimentar. */
import { act } from '../../core/api';
import { fill, h } from '../../core/dom';
import { icon } from '../../core/icons';
import { DEFAULTS, prefs, setPrefs } from '../../core/prefs';
import { EXTRA } from '../../core/state';
import { prefSeg } from '../../core/theme';
import { badge, btn, toast } from '../../core/ui';

const PRESETS: any[][] = [
  ['Padrão', 'O visual original do painel', {}],
  [
    'Enxergar melhor',
    'Texto e botões maiores, mais contraste, dicas grandes',
    {
      text: '125',
      contrast: 'high',
      links: 'underline',
      focus: 'strong',
      targets: 'large',
      tip_size: 'large',
      hv_btn: 'strong',
      hv_link: 'strong',
    },
  ],
  [
    'Leitura confortável',
    'Letra mais aberta e mais espaço entre as linhas',
    { text: '110', font: 'readable', spacing: 'wide', links: 'underline' },
  ],
  [
    'Menos distração',
    'Sem animação e sem efeito ao passar o mouse',
    { motion: 'reduce', hv_btn: 'none', hv_link: 'none', hv_row: 'none', hv_nav: 'none', tip_delay: 'long' },
  ],
];
const HOVER = [
  ['none', 'Nenhum'],
  ['soft', 'Suave'],
  ['strong', 'Forte'],
  ['outline', 'Contorno'],
];
const COLORS = [
  ['brand', 'Da marca', 'var(--acc-c)'],
  ['blue', 'Azul', 'var(--blue)'],
  ['green', 'Verde', 'var(--green)'],
  ['amber', 'Amarelo', 'var(--amber)'],
  ['purple', 'Roxo', 'var(--purple)'],
];

const row = (title, hint, control) =>
  h('div', { class: 'pref' }, h('div', { class: 't' }, h('b', {}, title), hint && h('span', { class: 'hint' }, hint)), control);
const card = (title, sub, ...rows) => h('div', { class: 'card' }, h('h2', {}, title), sub && h('p', { class: 'muted' }, sub), rows);

const matches = (now, p) => Object.keys(DEFAULTS).every(k => k === 'theme' || k === 'hv_color' || now[k] === (p[k] || DEFAULTS[k]));

export function accessibilityCards() {
  const left = h('div', { class: 'grid' });
  const paint = () => {
    const now = prefs();
    const seg = (key, label, options) => prefSeg(key, label, options, sync);
    const presets = PRESETS.map(([name, hint, p]) => {
      const b = h(
        'button',
        {
          type: 'button',
          onclick: () => {
            const { theme, hv_color } = prefs();
            setPrefs({ ...DEFAULTS, theme, hv_color, ...p });
            paint();
            const again = [...left.querySelectorAll('.presets button')].find(x => x.firstChild!.textContent === name) as
              | HTMLElement
              | undefined;
            if (again) again.focus(); // a tela foi redesenhada: quem usa teclado continua no mesmo lugar
            toast(`Ajuste “${name}” aplicado`);
          },
        },
        h('b', {}, name),
        h('span', { class: 'hint' }, hint),
      );
      b.setAttribute('aria-pressed', String(matches(now, p)));
      return b;
    });
    // depois de mexer em uma opção solta, o ajuste pronto deixa de estar marcado
    const sync = () => presets.forEach((b, i) => b.setAttribute('aria-pressed', String(matches(prefs(), PRESETS[i][2]))));
    fill(
      left,
      card('Ajustes prontos', 'Escolha um para começar e mude o que quiser abaixo.', h('div', { class: 'presets' }, presets)),
      card(
        'Texto e leitura',
        '',
        row(
          'Tamanho do texto',
          'Aumenta a interface inteira',
          seg('text', 'Tamanho do texto', [
            ['100', '100%'],
            ['110', '110%'],
            ['125', '125%'],
            ['150', '150%'],
          ]),
        ),
        row(
          'Tipo de letra',
          'A mais legível separa melhor letras parecidas, como I, l e 1',
          seg('font', 'Tipo de letra', [
            ['normal', 'Padrão'],
            ['readable', 'Mais legível'],
          ]),
        ),
        row(
          'Espaço entre linhas e letras',
          '',
          seg('spacing', 'Espaço entre linhas e letras', [
            ['normal', 'Normal'],
            ['wide', 'Maior'],
          ]),
        ),
        row(
          'Links sublinhados',
          'Mostra o que é link sem depender da cor',
          seg('links', 'Links sublinhados', [
            ['auto', 'Só em textos'],
            ['underline', 'Sempre'],
          ]),
        ),
      ),
      card(
        'Cores e contraste',
        '',
        row(
          'Tema',
          '',
          seg('theme', 'Tema', [
            ['auto', 'Automático'],
            ['light', 'Claro'],
            ['dark', 'Escuro'],
          ]),
        ),
        row(
          'Contraste',
          'O alto usa texto mais forte e bordas visíveis',
          seg('contrast', 'Contraste', [
            ['normal', 'Normal'],
            ['high', 'Alto'],
          ]),
        ),
      ),
      card(
        'Efeito ao passar o mouse',
        'Escolha o que acontece quando o mouse passa por cima de cada tipo de item.',
        row('Botões', '', seg('hv_btn', 'Efeito nos botões', HOVER)),
        row('Nomes e links', 'Nome de aplicação, servidor, commit', seg('hv_link', 'Efeito nos nomes e links', HOVER)),
        row('Linhas e cartões', 'Tabelas e listas', seg('hv_row', 'Efeito nas linhas e cartões', HOVER)),
        row('Menu', '', seg('hv_nav', 'Efeito no menu', HOVER)),
        row(
          'Cor do efeito',
          'Usada no Forte e no Contorno',
          h(
            'div',
            { class: 'swatches', role: 'radiogroup', 'aria-label': 'Cor do efeito' },
            COLORS.map(([v, l, c]) =>
              h(
                'label',
                {},
                h('input', {
                  type: 'radio',
                  name: 'hv_color',
                  checked: now.hv_color === v,
                  class: 'w-auto',
                  onchange: () => setPrefs({ hv_color: v }),
                }),
                h('i', { style: `background:${c}` }),
                l,
              ),
            ),
          ),
        ),
      ),
      card(
        'Dicas',
        'São os textos curtos que explicam um botão ou ícone. Aparecem com o mouse e com a tecla Tab. Esc fecha.',
        row(
          'Mostrar dicas',
          '',
          seg('tips', 'Mostrar dicas', [
            ['on', 'Sim'],
            ['off', 'Não'],
          ]),
        ),
        row(
          'Tamanho da dica',
          '',
          seg('tip_size', 'Tamanho da dica', [
            ['normal', 'Normal'],
            ['large', 'Grande'],
          ]),
        ),
        row(
          'Quando aparece',
          '',
          seg('tip_delay', 'Quando a dica aparece', [
            ['now', 'Na hora'],
            ['short', 'Rápido'],
            ['long', 'Depois de 1 s'],
          ]),
        ),
        row(
          'Explicação das telas',
          'O quadro que aparece na primeira visita a cada tela',
          btn('Mostrar de novo', async () => {
            if (await act(async () => (await EXTRA.explainAgain(), true)))
              toast('A explicação volta a aparecer em cada tela que você abrir');
          }),
        ),
      ),
      card(
        'Teclado, toque e movimento',
        '',
        row(
          'Marca de foco',
          'O contorno que mostra onde você está ao usar a tecla Tab',
          seg('focus', 'Marca de foco', [
            ['normal', 'Normal'],
            ['strong', 'Bem visível'],
          ]),
        ),
        row(
          'Tamanho dos botões',
          'Maiores são mais fáceis de acertar',
          seg('targets', 'Tamanho dos botões', [
            ['normal', 'Normal'],
            ['large', 'Grande'],
          ]),
        ),
        row(
          'Animações',
          'Automático respeita a opção do seu computador',
          seg('motion', 'Animações', [
            ['auto', 'Automático'],
            ['reduce', 'Desligadas'],
          ]),
        ),
      ),
    );
  };
  paint();
  return [left, tryOut(paint)];
}

// Área para experimentar: usa os mesmos componentes das telas de verdade
const tryOut = paint =>
  h(
    'div',
    { class: 'card try' },
    h('h2', {}, 'Experimente aqui'),
    h('p', { class: 'muted' }, 'Passe o mouse ou use a tecla Tab nos itens. Nada aqui executa ação.'),
    h(
      'div',
      { class: 'row' },
      h('button', { type: 'button', class: 'btn pri', title: 'Botão principal: a ação mais importante da tela' }, 'Publicar'),
      h('button', { type: 'button', class: 'btn', title: 'Botão comum: uma ação secundária' }, 'Ver log'),
      h('button', { type: 'button', class: 'btn dan', title: 'Botão vermelho: apaga ou interrompe algo' }, 'Remover'),
    ),
    h(
      'table',
      { class: 'mt4' },
      h('thead', {}, h('tr', {}, h('th', {}, 'Aplicação'), h('th', {}, 'Situação'))),
      h(
        'tbody',
        {},
        [
          ['portal-do-aluno', 'success', 'no ar'],
          ['api-de-notas', 'failed', 'com falha'],
        ].map(([n, s, t]) =>
          h(
            'tr',
            {},
            h('td', {}, h('a', { href: '#/settings/acessibilidade', title: 'Nome: abre os detalhes da aplicação' }, n)),
            h('td', {}, badge(s, t)),
          ),
        ),
      ),
    ),
    h(
      'nav',
      { class: 'nav', 'aria-label': 'Exemplo de menu' },
      h('a', { href: '#/settings/acessibilidade', title: 'Item do menu lateral' }, h('span', {}, icon('#/apps')), 'Aplicações'),
    ),
    h(
      'p',
      { class: 'hint mt4' },
      'As escolhas são salvas sozinhas na sua conta e valem em qualquer computador. Não mudam nada para as outras pessoas.',
    ),
    btn(
      'Voltar ao padrão',
      () => {
        setPrefs({ ...DEFAULTS });
        paint();
        toast('Tudo voltou ao padrão');
      },
      'mt2',
    ),
  );
