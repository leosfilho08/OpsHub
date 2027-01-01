/* Integrações, Grafana e Prometheus: os endereços que o painel consulta. */
import { act, api } from '../../core/api';
import { h } from '../../core/dom';
import { S, can } from '../../core/state';
import { password, progress, turnOff } from '../monitoring/power';
import { badge, btn, field, section } from '../../core/ui';

const input = (value, attrs) => h('input', { value: value ?? '', disabled: !can('admin'), ...attrs });

export async function monitoringTab() {
  const st = await api('GET', '/api/settings');
  const grafana = input(st.grafana_url, { placeholder: 'http://localhost:3001', inputmode: 'url' }),
    prometheus = input(st.prometheus_url, { placeholder: 'http://localhost:9090', inputmode: 'url' });
  const save = async () => {
    if (await act(() => api('PUT', '/api/settings', { grafana_url: grafana.value, prometheus_url: prometheus.value }), 'Endereços salvos'))
      S.settings = await api('GET', '/api/settings');
  };
  const power = await api('GET', '/api/monitoring/power').catch(() => ({ on: [] }));
  const on = power.on.length > 0;
  return h(
    'div',
    { class: 'sections' },
    section(
      'Os que vêm com a Opsteira',
      'Grafana e Prometheus prontos, nesta mesma máquina.',
      power.running && power.kind ? progress(power.kind) : h('p', {}, badge(on ? 'success' : 'skipped', on ? 'ligados' : 'desligados')),
      can('admin') &&
        !power.running &&
        h(
          'div',
          { class: 'row mt4' },
          on ? btn('Desligar', turnOff) : h('a', { class: 'btn pri', href: '#/monitoring/grafana' }, 'Ligar em Monitoramento'),
          on && btn('Ver usuário e senha do Grafana', password),
        ),
    ),
    section(
      'Endereços',
      'O que o painel consulta. Troque só se você já tem os seus.',
      h('div', { class: 'form' }, field('Grafana', grafana), field('Prometheus', prometheus)),
      can('admin') && h('div', { class: 'mt4' }, btn('Salvar', save, 'pri')),
      h('p', { class: 'hint mt4' }, 'Os gráficos e a coleta aparecem em ', h('a', { href: '#/monitoring' }, 'Monitoramento'), '.'),
    ),
  );
}
