/* DevSecOps: aba Aplicações. */
import { act, api } from '../../core/api.js';
import { h } from '../../core/dom.js';
import { ago } from '../../core/format.js';
import { render } from '../../core/router.js';
import { can } from '../../core/state.js';
import { badge, empty, modal } from '../../core/ui.js';
import { policyForm } from './policy.js';

export async function tabApps() {
  const apps = await api('GET', '/api/apps');
  const rows = await Promise.all(
    apps.map(async a => ({
      a,
      v: await api('GET', `/api/apps/${a.id}/security-policy`),
      art: await api('GET', `/api/apps/${a.id}/artifacts`),
    })),
  );
  const edit = async (a, v) => {
    const f = policyForm(v, { app: true });
    modal(
      'Segurança de ' + a.name,
      f.body,
      async () => {
        const r = await act(() => api('PUT', `/api/apps/${a.id}/security-policy`, f.collect()), 'Salvo');
        if (!r) return false;
        render();
      },
      'Salvar',
    );
  };
  const verify = async a => {
    const r = await act(() => api('POST', `/api/apps/${a.id}/artifacts/verify`, {}));
    if (r)
      modal(
        'Integridade de ' + a.name,
        h(
          'div',
          {},
          h(
            'p',
            {},
            badge(
              r.state === 'ok' ? 'success' : r.state === 'missing' ? 'warning' : 'failed',
              r.state === 'ok' ? 'confere' : r.state === 'missing' ? 'sem atestado' : 'VIOLADA',
            ),
          ),
          h('p', {}, r.detail),
          h('p', { class: 'mono muted' }, r.image),
        ),
        () => true,
        'Fechar',
      );
  };
  const sbom = async art => {
    const r = await act(() => api('GET', `/api/deployments/${art.deployment_id}/sbom`));
    if (r) {
      const blob = new Blob([JSON.stringify(r, null, 2)], { type: 'application/json' }),
        u = URL.createObjectURL(blob);
      const l = h('a', { href: u, download: `sbom-deploy-${art.deployment_id}.cdx.json` });
      document.body.append(l);
      l.click();
      l.remove();
      setTimeout(() => URL.revokeObjectURL(u), 3000);
    }
  };
  if (!rows.length) return empty('Nenhuma aplicação ainda.');
  return h(
    'div',
    { class: 'card' },
    h(
      'table',
      {},
      h(
        'thead',
        {},
        h(
          'tr',
          {},
          ['Aplicação', 'Política', 'Último atestado', ''].map(x => h('th', {}, x)),
        ),
      ),
      h(
        'tbody',
        {},
        rows.map(({ a, v, art }) => {
          const last = art[0];
          return h(
            'tr',
            {},
            h('td', {}, h('b', {}, a.name)),
            h(
              'td',
              {},
              badge('info', v.effective.preset),
              v.app ? h('span', { class: 'muted' }, ' própria') : h('span', { class: 'muted' }, ' herdada'),
              v.repo && v.repo.preset ? h('div', { class: 'muted', style: 'font-size:12px' }, 'repositório pede: ' + v.repo.preset) : null,
            ),
            h(
              'td',
              {},
              last
                ? h(
                    'div',
                    {},
                    h(
                      'div',
                      { class: 'mono', style: 'font-size:12px' },
                      `deploy #${last.deployment_id} · ${last.components} componente(s)`,
                    ),
                    h(
                      'div',
                      { class: 'muted', style: 'font-size:12px' },
                      (last.signed ? 'assinado' : 'sem assinatura') + ' · ' + ago(last.created_at),
                    ),
                  )
                : h('span', { class: 'muted' }, 'nenhum ainda'),
            ),
            h(
              'td',
              {},
              h(
                'div',
                { class: 'row', style: 'gap:4px;flex-wrap:wrap' },
                can('admin') && h('button', { class: 'btn sm', onclick: () => edit(a, v) }, 'Política'),
                can('dev') && last && h('button', { class: 'btn sm', onclick: () => verify(a) }, 'Verificar integridade'),
                last && h('button', { class: 'btn sm', onclick: () => sbom(last) }, 'Baixar SBOM'),
              ),
            ),
          );
        }),
      ),
    ),
  );
}
