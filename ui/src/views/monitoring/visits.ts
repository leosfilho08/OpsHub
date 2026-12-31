/* Aba Acessos: de que países vêm as visitas, em um globo que gira e em uma lista que diz o mesmo com palavras. */
import { api } from '../../core/api';
import { h, loadScript } from '../../core/dom';
import { count, num, pct } from '../../core/format';
import { icon } from '../../core/icons';
import { render } from '../../core/router';
import { can } from '../../core/state';
import { btn, empty, ext, segments, sel } from '../../core/ui';

const DAYS = 'tb_visits_days',
  APP = 'tb_visits_app',
  SHORT = 8;

const names = new Intl.DisplayNames(['pt-BR'], { type: 'region' });
/** O nome de um país pela sigla. "local" e "" são os dois casos sem país. */
export const placeName = (code: string) => (code === 'local' ? 'Rede local' : code ? names.of(code) : 'País não identificado');

const flag = code =>
  /^[A-Z]{2}$/.test(code)
    ? h('img', { class: 'flag', alt: '', loading: 'lazy', width: 20, height: 20, src: `/img/flags/${code.toLowerCase()}.svg` })
    : h('span', { class: 'flag' }, icon(code ? 'home' : 'info', 16));

const less = () => document.documentElement.dataset.motion === 'reduce' || matchMedia('(prefers-reduced-motion: reduce)').matches;

function globe(places, total) {
  const box = h('div', { class: 'globe' });
  let made;
  const toggle = btn('Parar', () => made.spin(toggle.dataset.on !== '1'), 'sm ghost');
  const paint = on => {
    toggle.dataset.on = on ? '1' : '';
    toggle.replaceChildren(icon(on ? 'pause' : 'play'), on ? 'Parar' : 'Girar');
  };
  loadScript('/app/globe.js')!
    .then(() => {
      const still = less();
      made = window.OpsGlobe.create({
        points: places,
        name: code => `${placeName(code)}: ${count(places.find(p => p.code === code).hits, 'acesso', 'acessos')}`,
        label: `Globo com ${count(places.length, 'país', 'países')} e ${count(total, 'acesso', 'acessos')}. A lista ao lado tem os mesmos números.`,
        still,
        onSpin: paint,
      });
      paint(!still);
      box.append(made.node, toggle);
    })
    .catch(() => box.remove()); // sem o globo, a lista continua valendo
  return { box, show: code => made?.show(code) };
}

function list(rows, total, show) {
  const most = rows[0].hits;
  const row = (p, i) => {
    const known = /^[A-Z]{2}$/.test(p.code),
      parts = [
        flag(p.code),
        h('span', { class: 'clip' }, placeName(p.code)),
        h('span', { class: 'share', 'aria-hidden': 'true' }, h('i', { style: `width:${Math.max(2, (100 * p.hits) / most)}%` })),
        h('b', {}, num(p.hits, 0)),
        h('span', { class: 'hint' }, pct((100 * p.hits) / total, 0)),
      ];
    return h(
      'li',
      { hidden: i >= SHORT },
      known
        ? h('button', { type: 'button', title: 'Mostrar no globo', onclick: () => show(p.code) }, parts)
        : h('div', { title: p.code ? 'Acessos de dentro da sua rede, que não têm país' : '' }, parts),
    );
  };
  const items = h('ul', { class: 'lands' }, rows.map(row));
  const more =
    rows.length > SHORT &&
    btn(
      `Ver os outros ${rows.length - SHORT}`,
      () => {
        items.querySelectorAll('li').forEach(li => (li.hidden = false));
        (more as HTMLElement).remove();
      },
      'sm ghost',
    );
  return h('div', {}, items, more);
}

const nothing = r =>
  !r.proxy
    ? empty(
        'O proxy está desligado',
        'É ele que recebe os acessos pelo domínio e conta de onde vieram.',
        can('admin') && h('a', { class: 'btn pri', href: '#/network/dominios' }, 'Ligar em Rede, Domínios'),
      )
    : !r.apps.length
      ? empty('Nenhuma aplicação com domínio', 'O país é contado nos acessos que chegam pelo domínio da aplicação.')
      : empty('Nenhum acesso neste período', 'Os acessos pelo domínio aparecem aqui em até um minuto.');

export async function visits() {
  const days = sessionStorage.getItem(DAYS) || '7',
    app = sessionStorage.getItem(APP) || '';
  const keep = (key, value) => {
    sessionStorage.setItem(key, value);
    render();
  };
  let r;
  try {
    r = await api('GET', `/api/monitoring/visits?days=${days}&app=${app}`);
  } catch (e) {
    if (!app) throw e;
    sessionStorage.removeItem(APP); // a aplicação escolhida foi excluída
    return visits();
  }
  const total = r.places.reduce((sum, p) => sum + p.hits, 0),
    lands = r.places.filter(p => /^[A-Z]{2}$/.test(p.code)),
    pick = sel([['', 'Todas as aplicações'], ...r.apps.map(a => [String(a.id), a.name])], app, false, 'Aplicação');
  pick.className = 'w-auto';
  pick.onchange = () => keep(APP, pick.value);
  const world = lands.length > 0 && globe(lands, total);
  return h(
    'section',
    { class: 'card', 'aria-labelledby': 'lands-t' },
    h(
      'div',
      { class: 'row' },
      h('h2', { id: 'lands-t', class: 'grow' }, 'De onde vêm os acessos'),
      r.apps.length > 1 && pick,
      segments(
        'Período',
        [
          ['1', 'Hoje'],
          ['7', '7 dias'],
          ['30', '30 dias'],
        ],
        days,
        v => keep(DAYS, v),
      ),
    ),
    total
      ? [
          h('p', { class: 'muted' }, count(total, 'acesso', 'acessos'), lands.length > 0 && ` de ${count(lands.length, 'país', 'países')}`),
          h(
            'div',
            { class: 'world' + (world ? '' : ' flat') },
            world && world.box,
            list(r.places, total, code => world && world.show(code)),
          ),
          !world && h('p', { class: 'hint' }, 'O globo aparece quando chega o primeiro acesso de fora da sua rede.'),
        ]
      : nothing(r),
    h(
      'p',
      { class: 'hint mt4' },
      'O país é descoberto neste servidor, e o endereço de quem acessou não é guardado. Pode errar com VPN. ',
      ext('https://db-ip.com', 'Localização por DB-IP'),
      `, dados de ${r.table_from}.`,
    ),
  );
}
