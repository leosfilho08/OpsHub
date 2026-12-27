/* Acessos do site, lidos do proxy: quantos por hora, os erros e as páginas que demoram. */
import { api } from '../../core/api';
import { stacked } from '../../core/charts';
import { h } from '../../core/dom';
import { count, num } from '../../core/format';
import { render } from '../../core/router';
import { segments } from '../../core/ui';
import { placeName } from '../monitoring/visits';

const KEY = 'tb_visits_hours';
const lands = list =>
  h(
    'div',
    {},
    h('h3', {}, 'De onde vieram'),
    h(
      'ul',
      { class: 'rank' },
      list.map(p => h('li', {}, h('span', { class: 'clip' }, placeName(p.code)), h('span', {}, count(p.hits, 'acesso', 'acessos')))),
    ),
  );
const time = ms => (ms >= 1000 ? num(ms / 1000, 1) + ' s' : num(ms, 0) + ' ms');

const pages = (title, list, value) =>
  list.length > 0 &&
  h(
    'div',
    {},
    h('h3', {}, title),
    h(
      'ul',
      { class: 'rank' },
      list.map(p => h('li', {}, h('span', { class: 'mono clip', title: p.path }, p.path), h('span', {}, value(p)))),
    ),
  );

async function visitsCard(a) {
  const hours = Number(sessionStorage.getItem(KEY) || 24),
    v = await api('GET', `/api/apps/${a.id}/visits?hours=${hours}`);
  const period = segments(
    'Período dos acessos',
    [
      ['24', '24 horas'],
      ['168', '7 dias'],
    ],
    String(hours),
    x => {
      sessionStorage.setItem(KEY, x);
      render();
    },
  );
  const errors = v.err4 + v.err5;
  return h(
    'section',
    { class: 'card mt4', 'aria-labelledby': 'visits-t' },
    h('div', { class: 'row' }, h('h2', { id: 'visits-t', class: 'grow' }, 'Acessos'), v.hits > 0 && period),
    v.why === 'proxy'
      ? h(
          'p',
          { class: 'muted' },
          'Os acessos são contados pelo proxy, que está desligado. Ligue em ',
          h('a', { href: '#/network/domains' }, 'Rede, Domínios'),
          '.',
        )
      : !v.hits
        ? h('p', { class: 'muted' }, 'Nenhum acesso pelo domínio neste período. A contagem atualiza a cada minuto.')
        : [
            h(
              'p',
              {},
              h('b', {}, count(v.hits, 'acesso', 'acessos')),
              ` · resposta média em ${time(v.ms)} · `,
              errors
                ? `${count(v.err5, 'erro do site', 'erros do site')} e ${count(v.err4, 'pedido recusado', 'pedidos recusados')}`
                : 'nenhum erro',
            ),
            stacked(
              v.points.map(p => ({ ts: p.ts, parts: [p.hits - p.err4 - p.err5, p.err4, p.err5] })),
              ['var(--acc-i)', 'var(--amber)', 'var(--red)'],
              p => {
                const [ok, refused, failed] = p.parts;
                return `${new Date(p.ts * 1000).toLocaleString('pt-BR', { day: '2-digit', month: '2-digit', hour: '2-digit', minute: '2-digit' })}: ${count(ok + refused + failed, 'acesso', 'acessos')}, ${refused} recusados, ${failed} com erro`;
              },
            ),
            h(
              'p',
              { class: 'legend' },
              [
                ['var(--acc-i)', 'atendidos'],
                ['var(--amber)', 'recusados (4xx)'],
                ['var(--red)', 'erros do site (5xx)'],
              ].map(([color, name]) => h('span', {}, h('i', { style: 'background:' + color }), name)),
            ),
            h(
              'div',
              { class: 'grid g2 mt4' },
              pages('Páginas mais lentas', v.slow, p => `${time(p.ms)} · ${count(p.hits, 'acesso', 'acessos')}`),
              v.failing.length
                ? pages('Páginas com erro', v.failing, p => count(p.err5, 'erro', 'erros'))
                : pages('Páginas mais abertas', v.top, p => count(p.hits, 'acesso', 'acessos')),
              v.countries.length > 0 && lands(v.countries),
            ),
            h(
              'p',
              { class: 'hint mt4' },
              'O painel não guarda quem acessou. As páginas ficam por 7 dias, e as contagens por hora, por 30.',
            ),
          ],
  );
}

export { visitsCard };
