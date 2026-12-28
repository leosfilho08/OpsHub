/* Cartões da aplicação: webhook, domínio e consumo. */
import { act, api } from '../../core/api';
import { fill, h } from '../../core/dom';
import { memText, num, pct } from '../../core/format';
import { linked } from '../../core/places';
import { EXTRA, can, isClient } from '../../core/state';
import { badge, btn, drawer, field, mark, meter, section, sel, skeleton, toast } from '../../core/ui';

EXTRA.hookCard = (a, details) => {
  const box = h('div', {}, skeleton(2));
  const provider = a.git_provider === 'gitlab' ? 'GitLab' : 'GitHub';
  const paint = async () => {
    const w = await api('GET', `/api/apps/${a.id}/webhook`).catch(() => null);
    const run = async (path, ok) => {
      const r = await act(() => api('POST', `/api/apps/${a.id}/webhook${path}`), null);
      if (!r) return;
      toast(r.message || ok);
      paint();
    };
    const state =
      !w || w.registered == null ? ['skipped', 'não verificado'] : w.registered ? ['success', 'ativo'] : ['warning', 'não cadastrado'];
    fill(
      box,
      h('p', {}, badge(...state)),
      w && (!w.available || w.local) && h('p', { class: 'muted' }, linked(w.reason)),
      can('admin') &&
        w &&
        w.available &&
        !w.local &&
        h(
          'div',
          { class: 'row' },
          w.registered !== true && btn('Criar webhook no ' + provider, () => run('', 'Webhook criado'), 'pri'),
          btn('Verificar de novo', paint),
          w.registered === true && btn('Remover webhook', () => run('/remove', 'Webhook removido'), 'ghost dan'),
        ),
      h('details', { class: 'adv' }, h('summary', {}, 'Cadastrar o webhook à mão'), details),
    );
  };
  paint();
  return section(
    'Publicar na hora do commit',
    'Sem webhook, o painel consulta o repositório a cada minuto. Com ele, publica na hora; o painel precisa abrir pela internet.',
    box,
  );
};

const LIMITS: [string, string, string, number][] = [
  ['mem', 'Memória', '%', 100],
  ['cpu', 'CPU', '%', 100],
  ['ms', 'Tempo de resposta', ' ms', 1900],
];
const limitText = v =>
  LIMITS.map(([k, name, unit]) => (v[k] ? `${name.toLowerCase().replace('cpu', 'CPU')} acima de ${num(v[k])}${unit}` : '')).filter(Boolean);

/** Os avisos de uso desta aplicação: o que vale agora e o botão para ter limites próprios */
function usageAlerts(a, { own, general }, reload) {
  const now = limitText({ ...general, ...own });
  const edit = () => {
    const fields: [string, HTMLInputElement, string][] = LIMITS.map(([k, name, unit, max]) => [
      k,
      h('input', {
        type: 'number',
        min: 0,
        max,
        value: own[k] ?? '',
        placeholder: general[k] ? `geral: ${num(general[k])}` : 'geral: desligado',
      }),
      `${name} (${unit.trim()})`,
    ]);
    drawer(
      'Avisos de uso',
      a.name,
      h(
        'div',
        {},
        h('p', { class: 'muted' }, 'O aviso sai depois de 5 minutos seguidos acima do limite. Vazio segue o limite geral; 0 desliga.'),
        fields.map(([k, input, name]) =>
          field(
            name,
            input,
            '',
            k === 'ms' && 'Medido na verificação de saúde. Acima de 2 segundos, a aplicação já conta como fora do ar.',
          ),
        ),
      ),
      {
        okLabel: 'Salvar avisos',
        onOk: async () => {
          const body = Object.fromEntries(fields.map(([k, input]) => [k, input.value]));
          if (!(await act(() => api('PUT', `/api/apps/${a.id}/alert-limits`, body), 'Avisos salvos'))) return false;
          reload();
        },
      },
    );
  };
  return h(
    'div',
    { class: 'row between mt3' },
    h('p', { class: 'hint m0' }, now.length ? `Avisa com ${now.join(', ')} por 5 minutos.` : 'Os avisos de uso estão desligados.'),
    can('dev') && btn('Mudar avisos', edit, 'sm'),
  );
}

EXTRA.usageCard = a => {
  const box = h('div', {}, skeleton(2));
  const days = sel(
    [1, 7, 30].map(d => [d, d === 1 ? 'Último dia' : `Últimos ${d} dias`]),
    7,
    false,
    'Período do consumo',
  );
  const load = async () => {
    const u = await api('GET', `/api/apps/${a.id}/usage?days=${days.value}`).catch(() => null);
    if (!u) return fill(box);
    const rep = u.limits.replicas,
      mem = u.limits.memory_mb ? (100 * (u.memory.peak_mb || 0)) / (u.limits.memory_mb * rep) : 0,
      cores = parseFloat(u.limits.cpus),
      cpu = cores ? (u.cpu.avg_pct || 0) / (cores * rep) : 0;
    const line = (name, pct, limit, text) =>
      h(
        'div',
        {},
        h('div', { class: 'row between' }, h('b', {}, name), h('span', { class: 'hint' }, limit)),
        h('div', { class: 'mt2 mb2' }, meter(Math.min(100, pct), name, pct >= 90 ? 'bad' : pct >= 80 ? 'warn' : '')),
        h('div', { class: 'hint' }, text),
      );
    fill(
      box,
      u.has_data &&
        h(
          'div',
          { class: 'grid g2' },
          line(
            'Memória',
            mem,
            `limite de ${memText(u.limits.memory)} por container`,
            `média de ${num(u.memory.avg_mb)} MB, pico de ${u.memory.peak_mb == null ? '—' : num(u.memory.peak_mb)} MB em ${rep} réplica${rep > 1 ? 's' : ''}`,
          ),
          line(
            'CPU',
            cpu,
            `limite de ${cores === 1 ? '1 núcleo' : num(cores, 2) + ' núcleos'} por container`,
            `média de ${pct(u.cpu.avg_pct)}, pico de ${u.cpu.peak_pct == null ? '—' : pct(u.cpu.peak_pct)} de um núcleo`,
          ),
        ),
      h(
        'div',
        { class: 'mt3' },
        u.tips.map(t =>
          h('div', { class: 'check' }, mark({ warn: 'warn', ok: 'ok' }[t.level] || 'info'), h('div', { class: 'grow' }, t.text)),
        ),
      ),
      usageAlerts(a, u.alerts, load),
      u.cost &&
        h(
          'p',
          { class: 'hint mt3' },
          `Custo estimado no período, com os preços da organização: CPU ${num(u.cost.cpu, 2)}, memória ${num(u.cost.memory, 2)}.`,
        ),
      h(
        'p',
        { class: 'hint' },
        isClient()
          ? 'Para mudar os limites, fale com a equipe da plataforma.'
          : ['Os limites mudam em ', h('a', { href: `#/apps/${a.id}/flow` }, 'Configurar, Pipeline'), ' e valem na próxima publicação.'],
      ),
    );
  };
  days.onchange = load;
  load();
  return h(
    'div',
    { class: 'card mb4' },
    h('div', { class: 'dt-bar' }, h('h2', {}, 'Consumo e limites'), h('div', { class: 'row right' }, days)),
    box,
  );
};
