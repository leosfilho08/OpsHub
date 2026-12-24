/* Segurança da plataforma e verificações. */
import { act, api } from '../core/api.js';
import { h } from '../core/dom.js';
import { ago } from '../core/format.js';
import { render } from '../core/router.js';
import { EXTRA, can } from '../core/state.js';
import { badge, empty, head } from '../core/ui.js';

async function viewSecurity() {
  const s = await api('GET', '/api/security');
  const node = h(
    'div',
    {},
    head('Segurança e acesso', 'Verificações do pipeline e da plataforma'),
    await EXTRA.readinessCard(),
    h(
      'div',
      { class: 'grid g2' },
      h(
        'div',
        { class: 'card' },
        h('h2', {}, 'Postura da plataforma'),
        s.checks.map(c =>
          h(
            'div',
            { class: 'check' },
            h('span', { class: 'badge b-' + (c.ok ? 'success' : 'warning') }, c.ok ? '✓' : '!'),
            h('div', {}, h('div', {}, c.name), !c.ok && c.hint && h('div', { class: 'muted' }, c.hint)),
          ),
        ),
        h('p', { class: 'muted', style: 'margin-top:10px' }, 'Logins com falha nas últimas 24 h: ', h('b', {}, s.failed_logins_24h)),
      ),
      h(
        'div',
        { class: 'card' },
        h('h2', {}, 'Última verificação por aplicação'),
        s.apps.length
          ? s.apps.map(r =>
              h(
                'div',
                { class: 'check' },
                h(
                  'div',
                  { style: 'flex:1' },
                  h(
                    'div',
                    { class: 'row' },
                    h('b', {}, h('a', { href: '#/apps/' + r.app_id }, r.app)),
                    r.scan ? badge(r.scan.status) : badge('skipped', 'sem verificação'),
                    badge(r.trivy ? 'success' : 'skipped', r.trivy ? 'Trivy ligado' : 'Trivy desligado'),
                  ),
                  r.scan && h('pre', { class: 'log', style: 'margin-top:8px;max-height:170px' }, r.scan.log),
                  r.scan && h('a', { href: `#/apps/${r.app_id}/pipelines/${r.scan.dep}` }, 'ver pipeline #' + r.scan.dep),
                ),
              ),
            )
          : empty('Sem aplicações.'),
      ),
    ),
    h(
      'div',
      { class: 'card', style: 'margin-top:14px' },
      h('h2', {}, 'O que o pipeline verifica antes de publicar'),
      h(
        'ul',
        { style: 'margin:0;padding-left:20px' },
        h('li', {}, 'Segredos no código (chaves AWS, chaves privadas, tokens, senhas fixas): bloqueia o deploy.'),
        h('li', {}, 'Dockerfile: usuário não-root, HEALTHCHECK e imagem base com versão fixa (avisos).'),
        h('li', {}, 'Vulnerabilidades CRITICAL na imagem com Trivy (opcional por aplicação): bloqueia o deploy.'),
        h('li', {}, 'Candidato saudável antes de tocar na produção, e rollback automático se o smoke test falhar.'),
      ),
    ),
  );
  return { node };
}

const SEV = { critical: 'crítico', high: 'alto', medium: 'médio', low: 'baixo', info: 'info' };

const CAT = { ports: 'Portas', apps: 'Aplicações', security: 'Segurança' };

async function viewChecks() {
  const c = await api('GET', '/api/checks?cached=1');
  const run = async () => {
    if (await act(() => api('POST', '/api/checks/run'), 'Verificação concluída')) render();
  };
  const rescan = async () => {
    if (await act(() => api('POST', '/api/checks/rescan'), 'Nova varredura de imagens iniciada')) setTimeout(render, 4000);
  };
  const kp = (sev, cls) =>
    h(
      'div',
      { class: 'card kpi ' + (c.counts[sev] ? cls : 'good') },
      h('div', { class: 'muted' }, SEV[sev]),
      h('div', { class: 'big' }, c.counts[sev] || 0),
    );
  const groups = ['ports', 'apps', 'security'].map(cat => [cat, c.findings.filter(f => f.category === cat)]);
  const ap = h('input', { value: c.allowed_ports || '', placeholder: 'ex.: 8081, 9000' });
  const node = h(
    'div',
    {},
    head(
      'Verificações',
      c.last_run ? 'Última execução ' + ago(c.last_run) + ' · automática a cada 5 min' : 'Ainda não executou',
      can('dev') && h('button', { class: 'btn', onclick: rescan }, 'Reescanear imagens'),
      can('dev') && h('button', { class: 'btn pri', onclick: run }, 'Verificar agora'),
    ),
    h('div', { class: 'grid g4', style: 'margin-bottom:16px' }, kp('critical', 'bad'), kp('high', 'bad'), kp('medium', ''), kp('low', '')),
    h(
      'div',
      { class: 'grid g2' },
      h(
        'div',
        { class: 'card' },
        h('h2', {}, 'Achados abertos'),
        c.findings.length
          ? groups
              .filter(g => g[1].length)
              .map(([cat, fs]) =>
                h(
                  'div',
                  {},
                  h('h3', { class: 'muted', style: 'margin-top:10px' }, CAT[cat] || cat),
                  fs.map(f =>
                    h(
                      'div',
                      { class: 'check' },
                      h('div', { class: 'sev ' + f.severity }),
                      h(
                        'div',
                        { style: 'flex:1;min-width:0' },
                        h('div', { class: 'row' }, h('b', {}, f.title), badge(f.severity, SEV[f.severity])),
                        f.detail && h('div', { class: 'muted' }, f.detail),
                        f.hint && h('div', { class: 'hint' }, '→ ' + f.hint),
                        h('div', { class: 'hint' }, 'aberto ' + ago(f.since)),
                      ),
                    ),
                  ),
                ),
              )
          : h('div', { class: 'empty' }, '✓ Nenhum achado aberto.'),
      ),
      h(
        'div',
        {},
        h(
          'div',
          { class: 'card' },
          h('h2', {}, 'Portas das aplicações'),
          c.ports.length
            ? h(
                'div',
                { class: 'portgrid' },
                c.ports.map(p =>
                  h(
                    'div',
                    { class: 'port' + (p.up ? '' : ' down') },
                    h('div', { class: 'row' }, h('span', { class: 'dot ' + (p.up ? 'ok' : 'bad') }), h('b', {}, p.app)),
                    h('div', { class: 'hint' }, 'réplica ' + p.replica + ' · porta ' + p.port + (p.up ? ' · aberta' : ' · sem resposta')),
                  ),
                ),
              )
            : empty('Nenhuma aplicação publicada.'),
        ),
        h(
          'div',
          { class: 'card', style: 'margin-top:16px' },
          h('h2', {}, 'Portas permitidas no servidor'),
          h(
            'p',
            { class: 'muted' },
            'Qualquer outra porta ouvindo em todas as interfaces vira um achado. 22 (SSH) e a do painel já são aceitas.',
          ),
          h(
            'div',
            { class: 'row' },
            h('div', { style: 'flex:1;min-width:160px' }, ap),
            can('admin') &&
              h(
                'button',
                {
                  class: 'btn pri',
                  onclick: async () => {
                    if (await act(() => api('PUT', '/api/checks/allowed-ports', { ports: ap.value }), 'Portas salvas')) render();
                  },
                },
                'Salvar',
              ),
          ),
        ),
        c.recent.length
          ? h(
              'div',
              { class: 'card', style: 'margin-top:16px' },
              h('h2', {}, 'Resolvidos recentemente'),
              c.recent.map(r =>
                h('div', { class: 'check' }, badge('success', '✓'), h('div', {}, r.title, h('div', { class: 'hint' }, ago(r.resolved_at)))),
              ),
            )
          : null,
      ),
    ),
  );
  return { node, poll: true, every: 15000 };
}

export { viewChecks, viewSecurity };
