/* Infraestrutura como código (OpenTofu/Terraform). */
import { act, api } from '../core/api.js';
import { h } from '../core/dom.js';
import { ago } from '../core/format.js';
import { go } from '../core/router.js';
import { can, EXTRA } from '../core/state.js';
import { badge, empty, field, head, modal } from '../core/ui.js';
import { viewInfraWs } from './infra/workspace.js';

async function viewInfra(parts) {
  if (parts[1]) return viewInfraWs(Number(parts[1]));
  const d = await api('GET', '/api/infra'),
    st = d.status;
  const create = (path, copy) => {
    const name = h('input', { placeholder: 'lab-aws', value: '' }),
      vf = h('input', { placeholder: 'envs/floci.tfvars (opcional)' });
    modal(
      copy ? 'Copiar e editar' : 'Usar esta pasta',
      h(
        'div',
        {},
        h(
          'p',
          { class: 'muted' },
          copy
            ? 'Cria uma cópia em data/infra-workspaces para você editar sem mexer no repositório.'
            : 'O código será usado onde está. O estado do OpenTofu fica em data/infra (fora do repositório).',
        ),
        field('Nome do workspace (minúsculas, números e hífen)', name),
        field('Arquivo de variáveis padrão', vf),
      ),
      async () => {
        const r = await act(
          () =>
            api(
              'POST',
              '/api/infra',
              copy ? { name: name.value, copy_from: path, var_file: vf.value } : { name: name.value, path, var_file: vf.value },
            ),
          'Workspace criado',
        );
        if (!r) return false;
        go('#/infra/' + r.id);
      },
      'Criar',
    );
  };
  const bin = h(
    'div',
    { class: 'card ' + (st.ready ? '' : 'warnbox'), style: 'margin-bottom:14px' },
    h(
      'div',
      { class: 'row' },
      badge(st.ready ? 'success' : 'failed', st.ready ? 'OpenTofu/Terraform pronto' : 'não instalado'),
      st.version && h('span', { class: 'muted' }, st.version),
      h('span', { class: 'muted' }, st.binary || ''),
    ),
    !st.ready &&
      h(
        'p',
        {},
        st.hint,
        ' Sem o programa instalado você ainda pode cadastrar workspaces e preencher variáveis; só não consegue executar.',
      ),
  );
  const list = d.workspaces.length
    ? h(
        'div',
        { class: 'grid g3' },
        d.workspaces.map(w =>
          w.error
            ? h('div', { class: 'card badbox' }, w.error)
            : h(
                'a',
                { href: '#/infra/' + w.id, class: 'card hov' },
                h('h2', {}, w.name),
                h('div', { class: 'muted mono' }, w.path.replace(/^.*\/(infra\/)/, '$1')),
                h(
                  'div',
                  { class: 'row', style: 'margin-top:10px' },
                  w.last_run
                    ? [badge(w.last_run.status), h('span', { class: 'muted' }, w.last_run.action + ' · ' + ago(w.last_run.started_at))]
                    : badge('pending', 'nunca executado'),
                  w.plan_ready && badge('warning', w.plan_ready.changes + ' mudança(s) aguardando'),
                ),
                h(
                  'div',
                  { class: 'muted', style: 'margin-top:6px' },
                  `${w.variables.length} variáveis · ${w.resources_declared.length} recursos no código`,
                ),
              ),
        ),
      )
    : empty('Nenhum workspace ainda. Escolha uma pasta de código abaixo.');
  const avail = h(
    'div',
    { class: 'card', style: 'margin-top:16px' },
    h('h2', {}, 'Código de infraestrutura encontrado'),
    h(
      'p',
      { class: 'muted' },
      'Pastas com arquivos .tf em infra/ do projeto. O laboratório (emulador Floci) não tem custo; para a AWS real preencha as variáveis e use as credenciais do ambiente.',
    ),
    d.available.length
      ? h(
          'table',
          {},
          h(
            'thead',
            {},
            h(
              'tr',
              {},
              ['Pasta', 'Arquivos', ''].map(x => h('th', {}, x)),
            ),
          ),
          h(
            'tbody',
            {},
            d.available.map(a =>
              h(
                'tr',
                {},
                h('td', { class: 'mono' }, a.label),
                h('td', { class: 'muted' }, a.files.join(', ')),
                h(
                  'td',
                  {},
                  a.registered
                    ? badge('success', 'em uso')
                    : can('admin') && [
                        h('button', { class: 'btn sm', onclick: () => create(a.path, false) }, 'Usar'),
                        ' ',
                        h('button', { class: 'btn sm', onclick: () => create(a.path, true) }, 'Copiar e editar'),
                      ],
                ),
              ),
            ),
          ),
        )
      : empty('Nenhuma pasta com .tf em infra/.'),
  );
  return {
    node: h(
      'div',
      {},
      head('Infraestrutura como código', 'Workspaces OpenTofu/Terraform: variáveis, plano revisado e aplicação'),
      bin,
      list,
      avail,
    ),
    poll: d.workspaces.some(w => w.busy),
  };
}

EXTRA.views.infra = viewInfra;
