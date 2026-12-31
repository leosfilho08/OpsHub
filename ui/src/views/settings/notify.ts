/* Configurações, Avisos: o que cada canal recebe e os limites que disparam os alertas do servidor. */
import { act, api } from '../../core/api';
import { h } from '../../core/dom';
import { can } from '../../core/state';
import { btn, chk, field, section } from '../../core/ui';
import { heartbeatSection } from './heartbeat';

const CHANNELS = '#/integrations/canais';

function eventsCard(nt) {
  const boxes: [string, HTMLInputElement][] = [];
  const count = h('span', { class: 'hint', role: 'status' });
  const sync = () => (count.textContent = `${boxes.filter(([, i]) => i.checked).length} de ${boxes.length} escolhidos`);
  const set = fn => () => {
    boxes.forEach(([id, i]) => (i.checked = fn(id)));
    sync();
  };
  const groups = nt.event_groups.map(g =>
    h(
      'fieldset',
      {},
      h('legend', {}, g.label),
      g.events.map(e => {
        const [label, input] = chk(e.label, nt.events.includes(e.id));
        input.onchange = sync;
        boxes.push([e.id, input]);
        return label;
      }),
    ),
  );
  sync();
  return section(
    'O que avisar',
    [
      'Vale para todos os canais, que ficam em ',
      h('a', { href: CHANNELS }, 'Integrações, Canais de aviso'),
      '. A tela Notificações sempre mostra tudo.',
    ],
    h(
      'div',
      { class: 'row' },
      btn(
        'Só o importante',
        set(id => /failed|down|firing|approval|attention/.test(id)),
        'sm',
      ),
      btn(
        'Tudo',
        set(() => true),
        'sm',
      ),
      btn(
        'Nada',
        set(() => false),
        'sm',
      ),
      count,
    ),
    h('div', { class: 'evs' }, groups),
    h(
      'div',
      { class: 'mt4' },
      btn(
        'Salvar escolhas',
        () =>
          act(() => api('PUT', '/api/notifications', { events: boxes.filter(([, i]) => i.checked).map(([id]) => id) }), 'Escolhas salvas'),
        'pri',
      ),
    ),
  );
}

const SERVER_LIMITS = [
  ['alert_cpu', 'CPU (%)'],
  ['alert_mem', 'Memória (%)'],
  ['alert_disk', 'Disco (%)'],
];
const APP_LIMITS = [
  ['alert_app_mem', 'Memória (%)'],
  ['alert_app_cpu', 'CPU (%)'],
  ['alert_app_ms', 'Resposta (ms)'],
];

function alertsSection({ thresholds }) {
  const all: [string, HTMLInputElement][] = [];
  const row = (limits, min) =>
    h(
      'div',
      { class: 'grid g4' },
      limits.map(([key, name]) => {
        const input = h('input', {
          type: 'number',
          min,
          max: key === 'alert_app_ms' ? 1900 : 100,
          value: thresholds[key],
          disabled: !can('admin'),
        });
        all.push([key, input]);
        return field(name, input);
      }),
    );
  const save = () =>
    act(() => api('PUT', '/api/alerts/thresholds', Object.fromEntries(all.map(([k, i]) => [k, Number(i.value)]))), 'Limites salvos');
  return section(
    'Limites dos alertas',
    'O painel avisa quando o servidor ou uma aplicação passa destes limites e continua acima deles.',
    h('h3', { class: 'mb3' }, 'Servidor do painel'),
    row(SERVER_LIMITS, 10),
    h('h3', { class: 'mt5 mb3' }, 'Cada aplicação'),
    row(APP_LIMITS, 0),
    h(
      'p',
      { class: 'hint mt3' },
      'Memória e CPU contam sobre o limite da própria aplicação. O aviso sai depois de 5 minutos seguidos. Use 0 para desligar. Para mudar em uma só, abra a aplicação, aba Métricas.',
    ),
    can('admin') && h('div', { class: 'mt4' }, btn('Salvar limites', save, 'pri')),
  );
}

export async function notifyCards() {
  const admin = can('admin');
  const [alerts, nt, heartbeat] = await Promise.all([
    api('GET', '/api/alerts'),
    admin ? api('GET', '/api/notifications') : null,
    admin ? api('GET', '/api/heartbeat') : null,
  ]);
  return [nt && eventsCard(nt), alertsSection(alerts), heartbeat && heartbeatSection(heartbeat)];
}
