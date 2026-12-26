/* As seções da página da aplicação: o que aparece na barra e o que fica junto dentro de cada uma. */
import { h } from '../../core/dom.js';
import { can, isClient } from '../../core/state.js';
import { tabsNav } from '../../core/ui.js';
import { inTest } from './publish.js';

// Quem é de uma organização acompanha, publica e edita as próprias variáveis; a configuração (e o cadastro dos testes) fica com a equipe
const CLIENT = new Set([
  'summary',
  'pipelines',
  'versions',
  'commits',
  'tests',
  'services',
  'logs',
  'metrics',
  'env',
  'jobs',
  'environments',
  'previews',
]);

const hasEnvironments = a => ['web', 'worker'].includes(a.kind) && !a.preview_of && !a.store_item;
const hasTests = a => !a.preview_of && !a.store_item; // as cópias usam os testes da original
const hasTerminal = a => can('admin') && !isClient() && a.kind !== 'cron';

/** [nome na barra, [[aba, nome dentro da seção], …]]. null é um separador. O endereço de cada aba nunca muda. */
function sections(a) {
  const team = !isClient(),
    list = [
      ['Resumo', [['summary', 'Resumo']]],
      ['Pipelines', [['pipelines', 'Pipelines']]],
      [
        'Versões',
        [
          ['versions', 'Publicadas'],
          ['commits', 'Commits'],
        ],
      ],
      hasTests(a) && ['Testes', [['tests', 'Testes']]],
      a.kind === 'compose' && ['Serviços', [['services', 'Serviços']]],
      a.kind === 'cron' && ['Execuções', [['jobs', 'Execuções']]],
      ['Logs', [['logs', 'Logs']]],
      ['Métricas', [['metrics', 'Métricas']]],
      [
        team ? 'Variáveis e bancos' : 'Variáveis',
        [
          ['env', 'Variáveis'],
          ['dbs', 'Bancos'],
        ],
      ],
      hasEnvironments(a) && [
        'Ambientes',
        [['environments', 'Teste e produção'], ...(a.kind === 'web' ? [['previews', 'Prévias de Pull Request']] : [])],
      ],
      ...(inTest(a)
        ? []
        : [
            null,
            [
              'Configurar',
              [['flow', 'Pipeline'], ...(a.preview_of ? [] : [['deploy', 'Tipo e estratégia']]), ['config', 'Geral']],
              'config',
            ],
          ]),
    ];
  const mine = list.filter(s => s !== false).map(s => s && [s[0], s[1].filter(([tab]) => team || CLIENT.has(tab)), s[2]]);
  return team ? mine : mine.filter(s => s && s[1].length);
}

/** A aba pedida ou, se ela não existe para esta pessoa ou aplicação, o Resumo. */
const pickTab = (a, asked) =>
  sections(a).some(s => s && s[1].some(([tab]) => tab === asked)) || (asked === 'terminal' && hasTerminal(a)) ? asked : 'summary';

/** A barra e, quando a seção tem mais de uma aba, a escolha dentro dela. */
function sectionsNav(a, tab) {
  const list = sections(a),
    here = list.find(s => s && s[1].some(([t]) => t === tab)),
    href = t => `#/apps/${a.id}/${t}`,
    first = s => href(s === here ? tab : s[2] || s[1][0][0]); // [2]: por onde a seção abre, quando não é pela primeira
  return [
    tabsNav(
      'Seções da aplicação',
      list.map(s => s && [first(s), s[0]]),
      here ? href(tab) : '',
    ),
    here &&
      here[1].length > 1 &&
      h(
        'nav',
        { class: 'seg mb4', 'aria-label': here[0] },
        here[1].map(([t, name]) =>
          h('a', { href: href(t), class: t === tab ? 'on' : '', 'aria-current': t === tab ? 'page' : null }, name),
        ),
      ),
  ];
}

export { hasEnvironments, hasTerminal, hasTests, pickTab, sectionsNav };
