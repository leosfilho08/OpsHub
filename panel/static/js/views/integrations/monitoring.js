/* Integrações, Grafana e Prometheus: os endereços que o painel consulta. */
import { act, api } from '../../core/api.js';
import { h } from '../../core/dom.js';
import { S, can } from '../../core/state.js';
import { btn, field, section } from '../../core/ui.js';

const input = (value, attrs) => h('input', { value: value ?? '', disabled: !can('admin'), ...attrs });

export async function monitoringTab() {
  const st = await api('GET', '/api/settings');
  const grafana = input(st.grafana_url, { placeholder: 'http://localhost:3001', inputmode: 'url' }),
    prometheus = input(st.prometheus_url, { placeholder: 'http://localhost:9090', inputmode: 'url' });
  const save = async () => {
    if (await act(() => api('PUT', '/api/settings', { grafana_url: grafana.value, prometheus_url: prometheus.value }), 'Endereços salvos'))
      S.settings = await api('GET', '/api/settings');
  };
  return h(
    'div',
    { class: 'sections' },
    section(
      'Monitoramento externo',
      'Endereços do Grafana e do Prometheus que o painel consulta.',
      h('div', { class: 'form' }, field('Grafana', grafana), field('Prometheus', prometheus)),
      can('admin') && h('div', { class: 'mt4' }, btn('Salvar', save, 'pri')),
      h('p', { class: 'hint mt4' }, 'Os gráficos e a coleta aparecem em ', h('a', { href: '#/monitoring' }, 'Monitoramento'), '.'),
    ),
  );
}
