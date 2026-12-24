/* Configurações, em abas. Os cartões ficam em views/settings/. */
import { act, api } from '../core/api.js';
import { h } from '../core/dom.js';
import { render } from '../core/router.js';
import { EXTRA, S, can, isClient } from '../core/state.js';
import { liteSwitch, themeSeg } from '../core/theme.js';
import { badge, field, head } from '../core/ui.js';

// Senha, aparência, sessões e tokens: igual para a equipe e para quem é de um cliente
function accountCards() {
  const old = h('input', { type: 'password' }),
    nw = h('input', { type: 'password' }),
    label = h('input', { placeholder: 'github-actions' }),
    out = h('pre', { class: 'log', style: 'display:none;margin-top:8px' });
  return [
    h(
      'div',
      { class: 'card' },
      h('h2', {}, 'Minha conta'),
      field('Senha atual', old),
      field('Nova senha', nw),
      h(
        'button',
        {
          class: 'btn pri',
          style: 'margin-top:12px',
          onclick: () => act(() => api('POST', '/api/me/password', { old: old.value, new: nw.value }), 'Senha alterada'),
        },
        'Alterar senha',
      ),
      can('dev') && [
        h('h3', { style: 'margin-top:22px' }, 'Token de API (para pipelines externos)'),
        field('Descrição', label),
        h(
          'button',
          {
            class: 'btn',
            style: 'margin-top:10px',
            onclick: async () => {
              const r = await act(() => api('POST', '/api/tokens', { label: label.value || 'api' }));
              if (r) {
                out.style.display = 'block';
                out.textContent = r.token + '\n\n(guarde agora: não será mostrado de novo; vale 90 dias)';
              }
            },
          },
          'Gerar token',
        ),
        out,
      ],
    ),
    h(
      'div',
      { class: 'card' },
      h('h2', {}, 'Aparência'),
      h('p', { class: 'muted' }, 'Auto segue o tema do seu sistema. A escolha vale só para este navegador.'),
      themeSeg(),
      liteSwitch(),
    ),
    EXTRA.accountCard(),
  ];
}

async function viewSettings(parts) {
  if (isClient())
    return {
      node: h(
        'div',
        {},
        head('Minha conta', 'Senha, aparência, sessões e tokens de API'),
        h('div', { class: 'grid g2 settings' }, accountCards(), EXTRA.loginCard && EXTRA.loginCard()),
      ),
    };
  const sec = (parts && parts[1]) || '';
  const st = await api('GET', '/api/settings'),
    f = {};
  const I = k => (f[k] = h('input', { value: st[k] || '', placeholder: 'http://localhost:3001', disabled: !can('admin') }));
  const al = await api('GET', '/api/alerts'),
    tf = {};
  const px = await api('GET', '/api/proxy'),
    nt = can('admin') ? await api('GET', '/api/notifications') : null,
    pf = {},
    nf = {};
  // Seções em abas (#/settings/<seção>): cada pessoa acha o que procura sem rolar uma parede de cartões.
  const groups = [
    ['conta', 'Minha conta', 'Senha, aparência, sessões e tokens de API', accountCards()],
    [
      'plataforma',
      'Plataforma',
      'Integrações, domínios e HTTPS, alertas, avisos e imagens base',
      [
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
                    () =>
                      api('PUT', '/api/alerts/thresholds', Object.fromEntries(Object.entries(tf).map(([k, e]) => [k, Number(e.value)]))),
                    'Limites salvos',
                  ),
              },
              'Salvar limites',
            ),
        ),
        nt && EXTRA.notifyCard(nt, nf),
        can('admin') && EXTRA.dockerHubCard && EXTRA.dockerHubCard(),
      ],
    ],
    [
      'seguranca',
      'Segurança e acesso',
      'Login, política de segurança e terminal web',
      [EXTRA.loginCard && EXTRA.loginCard(), can('admin') && EXTRA.policyCard(), can('admin') && EXTRA.terminalCard()],
    ],
    ['marca', 'Marca e IA', 'Nome, logo, cores e assistente de IA', [can('admin') && EXTRA.brandCard(), can('admin') && EXTRA.aiCard()]],
  ].filter(g => g[3].some(Boolean));
  const cur = groups.find(g => g[0] === sec) || groups[0];
  const node = h(
    'div',
    {},
    head('Configurações', cur[2]),
    h(
      'nav',
      { class: 'tabs', 'aria-label': 'Seções das configurações' },
      groups.map(g => h('a', { href: '#/settings/' + g[0], class: g === cur ? 'on' : '' }, g[1])),
    ),
    h('div', { class: 'grid g2 settings' }, cur[3]),
  );
  return { node };
}

export { viewSettings };
