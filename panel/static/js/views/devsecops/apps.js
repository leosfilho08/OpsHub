/* DevSecOps: aba Aplicações. */
import { act, api, saveText } from '../../core/api.js';
import { h } from '../../core/dom.js';
import { ago, count } from '../../core/format.js';
import { render } from '../../core/router.js';
import { can } from '../../core/state.js';
import { dataTable } from '../../core/table.js';
import { alertBox, btn, empty, item, menu, modal } from '../../core/ui.js';
import { policyForm } from './policy.js';

const PRESET = { inherit: 'herdada', basic: 'básica', standard: 'padrão', strict: 'estrita' };
const VERDICT = {
  ok: ['ok', 'A imagem confere com a do build'],
  missing: ['warn', 'Esta versão não tem atestado'],
  bad: ['bad', 'A imagem não é a mesma do build'],
};

function edit(a, v) {
  const f = policyForm(v, { app: true });
  modal(
    'Segurança de ' + a.name,
    f.body,
    async () => {
      if (!(await act(() => api('PUT', `/api/apps/${a.id}/security-policy`, f.collect()), 'Salvo'))) return false;
      render();
    },
    'Salvar',
    'wide',
  );
}

async function verify(a) {
  const r = await act(() => api('POST', `/api/apps/${a.id}/artifacts/verify`, {}));
  if (!r) return;
  const [kind, title] = VERDICT[r.state] || VERDICT.bad;
  modal('Integridade de ' + a.name, h('div', {}, alertBox(kind, title, r.detail), h('p', { class: 'mono hint mt3 wrap' }, r.image)));
}

async function sbom(art) {
  const r = await act(() => api('GET', `/api/deployments/${art.deployment_id}/sbom`));
  if (r) saveText(`sbom-deploy-${art.deployment_id}.cdx.json`, JSON.stringify(r, null, 2));
}

export async function tabApps() {
  const apps = await api('GET', '/api/apps');
  const rows = await Promise.all(
    apps.map(async a => {
      const [v, artifacts] = await Promise.all([
        api('GET', `/api/apps/${a.id}/security-policy`),
        api('GET', `/api/apps/${a.id}/artifacts`),
      ]);
      return { a, v, last: artifacts[0] };
    }),
  );
  return dataTable({
    key: 'secops-apps',
    rows,
    search: r => r.a.name,
    placeholder: 'Buscar aplicação',
    order: [0, 'asc'],
    none: empty('Nenhuma aplicação ainda'),
    columns: [
      { name: 'Aplicação', sort: r => r.a.name, cell: r => h('a', { href: '#/apps/' + r.a.id }, r.a.name) },
      {
        name: 'Política',
        sort: r => r.v.effective.preset,
        cell: ({ v }) => [
          h('span', { class: 'block' }, PRESET[v.effective.preset] || v.effective.preset),
          h('span', { class: 'hint' }, v.app ? 'própria da aplicação' : 'igual à global'),
          v.repo?.preset && h('span', { class: 'hint block' }, 'o repositório pede: ' + (PRESET[v.repo.preset] || v.repo.preset)),
        ],
      },
      {
        name: 'Último atestado',
        sort: r => r.last?.created_at || 0,
        cell: ({ last }) =>
          last
            ? [
                h('span', { class: 'block' }, `Deploy #${last.deployment_id}, ${count(last.components, 'componente', 'componentes')}`),
                h('span', { class: 'hint' }, `${last.signed ? 'assinado' : 'sem assinatura'}, ${ago(last.created_at)}`),
              ]
            : h('span', { class: 'muted' }, 'nenhum ainda'),
      },
      {
        name: '',
        cls: 'act',
        cell: ({ a, v, last }) => [
          can('admin') && btn('Política', () => edit(a, v), 'sm'),
          menu(
            'Mais ações de ' + a.name,
            can('dev') && last && item('check', 'Verificar integridade', () => verify(a)),
            last && item('download', 'Baixar lista de componentes (SBOM)', () => sbom(last)),
          ),
        ],
      },
    ],
  });
}
