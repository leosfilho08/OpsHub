/* Aba Plataforma: endereços do Grafana e do Prometheus, domínios com HTTPS e limites dos alertas. */
import { act, api } from '../../core/api.js';
import { h } from '../../core/dom.js';
import { render } from '../../core/router.js';
import { EXTRA, S, can } from '../../core/state.js';
import { badge, field } from '../../core/ui.js';

export async function platformCards() {
  const [st, al, px] = await Promise.all([api('GET', '/api/settings'), api('GET', '/api/alerts'), api('GET', '/api/proxy')]);
  const f = {},
    tf = {},
    pf = {};
  const I = k => (f[k] = h('input', { value: st[k] || '', placeholder: 'http://localhost:3001', disabled: !can('admin') }));
  return [
    h(
      'div',
      { class: 'card' },
      h('h2', {}, 'Integrações'),
      field('URL do Grafana', I('grafana_url')),
      field('URL do Prometheus', I('prometheus_url')),
      h(
        'div',
        { class: 'row', style: 'margin-top:12px' },
        can('admin') &&
          h(
            'button',
            {
              class: 'btn pri',
              onclick: async () => {
                const b = { grafana_url: f.grafana_url.value, prometheus_url: f.prometheus_url.value };
                if (await act(() => api('PUT', '/api/settings', b), 'Salvo')) S.settings = await api('GET', '/api/settings');
              },
            },
            'Salvar',
          ),
      ),
      h('h3', { style: 'margin-top:20px' }, 'Motor de containers'),
      h(
        'div',
        { class: 'row' },
        badge(st.engine.ok ? 'success' : 'failed', st.engine.ok ? 'Docker ' + st.engine.version : 'Docker indisponível'),
      ),
    ),
    h(
      'div',
      { class: 'card' },
      h('h2', {}, 'Domínios e HTTPS'),
      h(
        'p',
        { class: 'muted' },
        "Um proxy Caddy gerenciado publica cada aplicação no seu domínio, com certificado HTTPS automático (Let's Encrypt) e balanceamento entre as réplicas. Domínios .localhost usam um certificado local, para testar.",
      ),
      h(
        'div',
        { class: 'row' },
        badge(
          px.enabled ? (px.running ? 'success' : 'failed') : 'skipped',
          px.enabled ? (px.running ? 'proxy ativo' : 'proxy parado') : 'desativado',
        ),
      ),
      h(
        'div',
        { class: 'form', style: 'margin-top:10px' },
        field('Porta HTTP', (pf.http = h('input', { type: 'number', value: px.http_port, disabled: !can('admin') }))),
        field('Porta HTTPS', (pf.https = h('input', { type: 'number', value: px.https_port, disabled: !can('admin') }))),
        field(
          'E-mail para o certificado',
          (pf.email = h('input', { value: px.email, placeholder: 'ti@empresa.com.br', disabled: !can('admin') })),
        ),
      ),
      px.domains.length
        ? h(
            'table',
            { style: 'margin-top:10px' },
            h(
              'tbody',
              {},
              px.domains.map(d =>
                h(
                  'tr',
                  {},
                  h('td', {}, d.app),
                  h('td', { class: 'mono' }, d.domain),
                  h('td', {}, d.internal ? 'certificado local' : "Let's Encrypt"),
                ),
              ),
            ),
          )
        : h('p', { class: 'muted' }, 'Nenhuma aplicação com domínio. Defina em Aplicação → Configuração.'),
      can('admin') &&
        h(
          'div',
          { class: 'row', style: 'margin-top:12px' },
          h(
            'button',
            {
              class: 'btn pri',
              onclick: async () => {
                if (
                  await act(
                    () =>
                      api('PUT', '/api/proxy', {
                        enabled: true,
                        http_port: Number(pf.http.value),
                        https_port: Number(pf.https.value),
                        email: pf.email.value,
                      }),
                    'Proxy ativado',
                  )
                )
                  render();
              },
            },
            px.enabled ? 'Salvar e recarregar' : 'Ativar proxy',
          ),
          px.enabled &&
            h(
              'button',
              {
                class: 'btn',
                onclick: async () => {
                  if (await act(() => api('PUT', '/api/proxy', { enabled: false }), 'Proxy desativado')) render();
                },
              },
              'Desativar',
            ),
        ),
    ),
    h(
      'div',
      { class: 'card' },
      h('h2', {}, 'Limites dos alertas'),
      h(
        'p',
        { class: 'muted' },
        'O painel avisa (tela de monitoramento e notificações) quando o servidor passa destes limites por 3 coletas seguidas.',
      ),
      h(
        'div',
        { class: 'form' },
        field('CPU (%)', (tf.alert_cpu = h('input', { type: 'number', value: al.thresholds.alert_cpu, disabled: !can('admin') }))),
        field('Memória (%)', (tf.alert_mem = h('input', { type: 'number', value: al.thresholds.alert_mem, disabled: !can('admin') }))),
        field('Disco (%)', (tf.alert_disk = h('input', { type: 'number', value: al.thresholds.alert_disk, disabled: !can('admin') }))),
      ),
      can('admin') &&
        h(
          'button',
          {
            class: 'btn pri',
            style: 'margin-top:12px',
            onclick: () =>
              act(
                () => api('PUT', '/api/alerts/thresholds', Object.fromEntries(Object.entries(tf).map(([k, e]) => [k, Number(e.value)]))),
                'Limites salvos',
              ),
          },
          'Salvar limites',
        ),
    ),
    can('admin') && EXTRA.dockerHubCard && EXTRA.dockerHubCard(),
  ];
}
