/* Aba Plataforma: endereços do Grafana e do Prometheus, limites dos alertas e imagens base. */
import { act, api } from '../../core/api.js';
import { h } from '../../core/dom.js';
import { EXTRA, S, can } from '../../core/state.js';
import { btn, field, mark, section } from '../../core/ui.js';

const input = (value, attrs) => h('input', { value: value ?? '', disabled: !can('admin'), ...attrs });

function linksSection(st) {
  const grafana = input(st.grafana_url, { placeholder: 'http://localhost:3001', inputmode: 'url' }),
    prometheus = input(st.prometheus_url, { placeholder: 'http://localhost:9090', inputmode: 'url' });
  const save = async () => {
    if (await act(() => api('PUT', '/api/settings', { grafana_url: grafana.value, prometheus_url: prometheus.value }), 'Endereços salvos'))
      S.settings = await api('GET', '/api/settings');
  };
  return section(
    'Monitoramento externo',
    'Endereços do Grafana e do Prometheus que o painel consulta.',
    h('div', { class: 'form' }, field('Grafana', grafana), field('Prometheus', prometheus)),
    can('admin') && h('div', { class: 'mt4' }, btn('Salvar', save, 'pri')),
  );
}

function alertsSection({ thresholds }) {
  const fields = { alert_cpu: 'CPU (%)', alert_mem: 'Memória (%)', alert_disk: 'Disco (%)' },
    inputs = Object.keys(fields).map(k => [k, input(thresholds[k], { type: 'number', min: 1, max: 100 })]);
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

export async function platformCards() {
  const [st, al] = await Promise.all([api('GET', '/api/settings'), api('GET', '/api/alerts')]);
  return [
    section(
      'Motor de containers',
      'Onde as aplicações rodam nesta máquina.',
      st.engine.ok
        ? mark('ok', 'Docker ' + st.engine.version)
        : mark('bad', 'Docker indisponível. Confira em ', h('a', { href: '#/doctor' }, 'Diagnóstico')),
    ),
    linksSection(st),
    alertsSection(al),
    can('admin') && EXTRA.dockerHubCard && EXTRA.dockerHubCard(),
  ];
}
