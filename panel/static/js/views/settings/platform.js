/* Aba Plataforma: endereços do Grafana e do Prometheus, domínios com HTTPS, limites dos alertas e imagens base. */
import { act, api } from '../../core/api.js';
import { h } from '../../core/dom.js';
import { render } from '../../core/router.js';
import { EXTRA, S, can } from '../../core/state.js';
import { ask, badge, btn, field, mark, section } from '../../core/ui.js';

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

function proxySection(px) {
  const http = input(px.http_port, { type: 'number' }),
    https = input(px.https_port, { type: 'number' }),
    email = input(px.email, { type: 'email', placeholder: 'ti@empresa.com.br' });
  const save = async () => {
    const body = { enabled: true, http_port: Number(http.value), https_port: Number(https.value), email: email.value };
    if (await act(() => api('PUT', '/api/proxy', body), px.enabled ? 'Proxy recarregado' : 'Proxy ativado')) render();
  };
  const stop = async () => {
    if (!(await ask('Desativar o proxy? Os domínios das aplicações param de responder.'))) return;
    if (await act(() => api('PUT', '/api/proxy', { enabled: false }), 'Proxy desativado')) render();
  };
  return section(
    'Domínios e HTTPS',
    'Um proxy Caddy publica cada aplicação no domínio dela, com certificado automático e balanceamento entre réplicas.',
    h(
      'p',
      {},
      px.enabled ? badge(px.running ? 'success' : 'failed', px.running ? 'proxy ativo' : 'proxy parado') : badge('skipped', 'desativado'),
    ),
    h(
      'div',
      { class: 'form' },
      field('Porta HTTP', http),
      field('Porta HTTPS', https),
      field(
        'E-mail do certificado',
        email,
        'full',
        "O Let's Encrypt avisa aqui se um certificado for vencer. Domínios .localhost usam certificado local.",
      ),
    ),
    can('admin') &&
      h(
        'div',
        { class: 'row mt4' },
        btn(px.enabled ? 'Salvar e recarregar' : 'Ativar proxy', save, 'pri'),
        px.enabled && btn('Desativar', stop, 'ghost dan'),
      ),
    px.domains.length
      ? h(
          'table',
          { class: 'mt5' },
          h(
            'thead',
            {},
            h(
              'tr',
              {},
              ['Aplicação', 'Domínio', 'Certificado'].map(x => h('th', {}, x)),
            ),
          ),
          h(
            'tbody',
            {},
            px.domains.map(d =>
              h(
                'tr',
                {},
                h('td', {}, d.app),
                h('td', { class: 'mono' }, d.domain),
                h('td', { class: 'muted' }, d.internal ? 'local' : "Let's Encrypt"),
              ),
            ),
          ),
        )
      : h('p', { class: 'hint mt4' }, 'Nenhuma aplicação com domínio. Ele é definido na aplicação, em Configurar, Geral.'),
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
  const [st, al, px] = await Promise.all([api('GET', '/api/settings'), api('GET', '/api/alerts'), api('GET', '/api/proxy')]);
  return [
    section(
      'Motor de containers',
      'Onde as aplicações rodam nesta máquina.',
      st.engine.ok
        ? mark('ok', 'Docker ' + st.engine.version)
        : mark('bad', 'Docker indisponível. Confira em ', h('a', { href: '#/doctor' }, 'Diagnóstico')),
    ),
    linksSection(st),
    proxySection(px),
    alertsSection(al),
    can('admin') && EXTRA.dockerHubCard && EXTRA.dockerHubCard(),
  ];
}
