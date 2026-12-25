/* Configurações, Avisos: o que cada canal recebe e os limites que disparam os alertas do servidor. */
import { act, api } from '../../core/api.js';
import { h } from '../../core/dom.js';
import { can } from '../../core/state.js';
import { btn, chk, field, section } from '../../core/ui.js';

const CHANNELS = '#/integrations/canais';

function eventsCard(nt) {
  const boxes = [];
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

function alertsSection({ thresholds }) {
  const fields = { alert_cpu: 'CPU (%)', alert_mem: 'Memória (%)', alert_disk: 'Disco (%)' },
    inputs = Object.keys(fields).map(k => [
      k,
      h('input', { type: 'number', min: 1, max: 100, value: thresholds[k], disabled: !can('admin') }),
    ]);
  const save = () =>
    act(() => api('PUT', '/api/alerts/thresholds', Object.fromEntries(inputs.map(([k, i]) => [k, Number(i.value)]))), 'Limites salvos');
  return section(
    'Limites dos alertas',
    'O painel avisa quando o servidor passa destes limites por 3 coletas seguidas.',
    h(
      'div',
      { class: 'grid g4' },
      inputs.map(([k, i]) => field(fields[k], i)),
    ),
    can('admin') && h('div', { class: 'mt4' }, btn('Salvar limites', save, 'pri')),
  );
}

export async function notifyCards() {
  const [alerts, nt] = await Promise.all([api('GET', '/api/alerts'), can('admin') ? api('GET', '/api/notifications') : null]);
  return [nt && eventsCard(nt), alertsSection(alerts)];
}
