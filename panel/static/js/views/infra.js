/* Infraestrutura como código (OpenTofu/Terraform). */
import { act, api } from '../core/api.js';
import { add, fill, h } from '../core/dom.js';
import { ago } from '../core/format.js';
import { go, render } from '../core/router.js';
import { EXTRA, can } from '../core/state.js';
import { ask, badge, btn, empty, field, head, modal, sel, toast } from '../core/ui.js';

const ACT = {
  create: ['criar', 'success'],
  update: ['alterar', 'warning'],
  delete: ['destruir', 'failed'],
  replace: ['recriar', 'failed'],
};

const strVal = v => (v == null || v === '' ? '' : typeof v === 'object' ? JSON.stringify(v) : String(v));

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

async function viewInfraWs(id) {
  const [w, runs, outs] = await Promise.all([
    api('GET', '/api/infra/' + id),
    api('GET', `/api/infra/${id}/runs`),
    api('GET', `/api/infra/${id}/resources`).catch(() => ({ resources: [] })),
  ]);
  const st = (await api('GET', '/api/infra')).status;
  const vf = {},
    missing = w.variables.filter(v => v.required && !v.set);
  const control = v => {
    const val = v.secret ? '' : strVal(v.value),
      ph = v.value_hint || (v.default != null ? 'padrão: ' + v.default : v.required ? 'obrigatória' : '');
    if (v.type === 'bool')
      return (vf[v.name] = sel(
        [
          ['', v.default ? 'padrão (' + v.default + ')' : '— escolha —'],
          ['true', 'verdadeiro'],
          ['false', 'falso'],
        ],
        val,
        !can('admin'),
      ));
    if (/^(list|set|map|object|tuple)/.test(v.type))
      return (vf[v.name] = h('textarea', { rows: 2, class: 'mono', placeholder: ph || '{ }', disabled: !can('admin') }, val));
    return (vf[v.name] = h('input', {
      type: v.secret ? 'password' : v.type === 'number' ? 'number' : 'text',
      value: val,
      placeholder: ph,
      disabled: !can('admin'),
      autocomplete: 'off',
    }));
  };
  const saveVars = async () => {
    const values = {};
    for (const v of w.variables) {
      const e = vf[v.name];
      if (!e) continue;
      if (v.secret && !e.value) continue;
      values[v.name] = e.value;
    }
    const body = { values };
    if (vfile) body.var_file = vfile.value;
    return act(() => api('PUT', `/api/infra/${id}/vars`, body), 'Variáveis salvas');
  };
  const vfile = sel(
    [
      ['', '(nenhum)'],
      ...w.var_files.map(f => [f, f + (/floci/.test(f) ? ' — laboratório (emulador)' : /example/.test(f) ? ' — exemplo' : '')]),
    ],
    w.var_file,
    !can('admin'),
  );
  const vars = h(
    'div',
    { class: 'card' },
    h('h2', {}, '1 · Variáveis'),
    h(
      'p',
      { class: 'muted' },
      'Detectadas do código (variables.tf). O que você deixar vazio usa o padrão do código ou do arquivo de variáveis. Valores sensíveis nunca aparecem de novo e vão ao OpenTofu por variável de ambiente.',
    ),
    field('Arquivo de variáveis base', vfile),
    h(
      'div',
      { class: 'form', style: 'margin-top:12px' },
      w.variables.map(v =>
        h(
          'div',
          {},
          h(
            'label',
            {},
            v.name,
            ' ',
            v.required && !v.set && badge('warning', 'obrigatória'),
            v.secret && badge('skipped', 'sensível'),
            h('span', { class: 'muted' }, ' ' + v.type),
          ),
          control(v),
          (v.description || v.validation_msg) &&
            h(
              'div',
              { class: 'muted', style: 'font-size:12px' },
              [v.description, v.validation_msg && 'Regra: ' + v.validation_msg].filter(Boolean).join(' · '),
            ),
        ),
      ),
    ),
    can('admin') &&
      h(
        'div',
        { class: 'row', style: 'margin-top:12px' },
        btn(
          'Salvar variáveis',
          async () => {
            if (await saveVars()) render();
          },
          'pri',
        ),
      ),
    missing.length
      ? h(
          'p',
          { class: 'muted' },
          'Obrigatórias sem valor aqui: ' +
            missing.map(v => v.name).join(', ') +
            '. Podem vir do arquivo de variáveis; senão o plan avisa.',
        )
      : null,
  );
  const run = (action, extra, msg) =>
    btn(
      msg,
      async () => {
        if (can('admin')) await saveVars();
        const r = await act(() => api('POST', `/api/infra/${id}/action`, { action, ...extra }), 'Executando…');
        if (r) setTimeout(render, 600);
      },
      (extra && extra.cls) || '',
    );
  const steps = h(
    'div',
    { class: 'steps' },
    [
      ['Variáveis', !missing.length || w.var_file],
      ['Inicializar', w.initialized],
      ['Plan', !!w.plan_ready || w.has_state],
      ['Aplicado', w.has_state],
    ].map(([t, ok], i) => h('span', { class: 'step ' + (ok ? 'ok' : '') }, h('i', {}, ok ? '✓' : i + 1), t)),
  );
  const actions = h(
    'div',
    { class: 'card' },
    h('h2', {}, '2 · Executar'),
    steps,
    h(
      'div',
      { class: 'row', style: 'flex-wrap:wrap;margin-top:12px' },
      run('init', {}, 'Inicializar'),
      run('validate', {}, 'Validar'),
      run('plan', {}, 'Planejar (sem alterar nada)'),
      can('admin') && run('plan-destroy', { cls: 'dan' }, 'Planejar destruição'),
    ),
    !st.ready && h('p', { class: 'muted' }, st.hint),
    w.busy &&
      h('div', { class: 'row', style: 'margin-top:10px' }, h('span', { class: 'dot run' }), 'executando… esta tela atualiza sozinha'),
    h(
      'p',
      { class: 'muted', style: 'margin-top:10px' },
      'Planejar só calcula o que mudaria. Nada é criado até um administrador aplicar o plano revisado.',
    ),
  );
  // plano pendente
  const pr = w.plan_ready,
    lp = w.last_plan;
  const planCard = h('div', { class: 'card' + (pr && pr.destroy ? ' warnbox' : '') }, h('h2', {}, '3 · Revisar e aplicar'));
  if (pr && lp) {
    const s = lp.summary;
    const destroyMode = s.mode === 'destroy';
    add(
      planCard,
      h(
        'div',
        { class: 'row', style: 'gap:18px' },
        h('span', {}, h('b', { style: 'color:var(--green)' }, '+' + s.add), ' criar'),
        h('span', {}, h('b', { style: 'color:var(--amber)' }, '~' + s.change), ' alterar'),
        h('span', {}, h('b', { style: 'color:var(--red)' }, '−' + s.destroy), ' destruir'),
        h('span', { class: 'muted' }, `plan #${lp.id} · ${ago(lp.started_at)}`),
        destroyMode && badge('failed', 'DESTRUIÇÃO'),
      ),
      s.changes && s.changes.length
        ? h(
            'table',
            { style: 'margin-top:10px' },
            h(
              'thead',
              {},
              h(
                'tr',
                {},
                ['Recurso', 'Tipo', 'O que acontece'].map(x => h('th', {}, x)),
              ),
            ),
            h(
              'tbody',
              {},
              s.changes.map(c =>
                h(
                  'tr',
                  {},
                  h('td', { class: 'mono' }, c.address),
                  h('td', { class: 'muted' }, c.type),
                  h('td', {}, badge(ACT[c.action][1], ACT[c.action][0])),
                ),
              ),
            ),
          )
        : h(
            'p',
            { class: 'muted' },
            s.no_changes
              ? 'A infraestrutura já está como o código descreve. Nada a fazer.'
              : 'Sem detalhe de recursos (o plano foi gerado, mas a listagem não está disponível).',
          ),
      s.destroy > 0 &&
        !destroyMode &&
        h(
          'p',
          { class: 'badbox card', style: 'margin-top:10px' },
          'Atenção: este plano destrói ou recria recursos. Confira a lista acima: dados desses recursos podem ser perdidos.',
        ),
      can('admin')
        ? h(
            'div',
            { class: 'row', style: 'margin-top:12px' },
            btn(
              destroyMode ? 'Destruir tudo…' : 'Aplicar este plano',
              async () => {
                let confirmTxt;
                if (destroyMode) {
                  confirmTxt = await ask('Isto DESTRÓI os recursos. Digite o nome do workspace para confirmar.', {
                    type: w.name,
                    ok: 'Destruir',
                  });
                  if (!confirmTxt) return;
                } else if (!(await ask(`Aplicar o plano #${lp.id}? ${s.add} criar · ${s.change} alterar · ${s.destroy} destruir.`))) return;
                const r = await act(
                  () => api('POST', `/api/infra/${id}/action`, { action: 'apply', plan_id: lp.id, confirm: confirmTxt }),
                  'Aplicando…',
                );
                if (r) setTimeout(render, 600);
              },
              destroyMode ? 'dan' : 'pri',
            ),
            h('span', { class: 'muted' }, 'Só este plano é aplicado; se as variáveis mudarem, gere outro.'),
          )
        : h('p', { class: 'muted' }, 'Somente um administrador aplica.'),
    );
  } else
    add(
      planCard,
      h(
        'p',
        { class: 'muted' },
        lp
          ? 'O último plano já foi aplicado ou expirou (6 h). Gere um novo para revisar.'
          : 'Rode “Planejar” para ver exatamente o que seria criado, alterado ou destruído.',
      ),
    );
  // saídas
  const outBox = h('div', {});
  const loadOuts = async () => {
    const r = await act(() => api('POST', `/api/infra/${id}/action`, { action: 'outputs' }));
    if (!r) return;
    fill(
      outBox,
      r.outputs.length
        ? h(
            'table',
            {},
            h(
              'tbody',
              {},
              r.outputs.map(o =>
                h('tr', {}, h('td', { class: 'mono' }, o.name), h('td', { class: 'mono' }, o.sensitive ? '(sensível)' : strVal(o.value))),
              ),
            ),
          )
        : h('p', { class: 'muted' }, r.note || 'Sem saídas.'),
      can('admin') &&
        r.outputs.some(o => o.name === 'worker_public_ips') &&
        btn(
          'Cadastrar workers como servidores do painel',
          async () => {
            const x = await act(() => api('POST', `/api/infra/${id}/action`, { action: 'register-servers' }));
            if (x) toast(`${x.added.length} servidor(es) cadastrado(s), ${x.skipped.length} já existiam`);
          },
          'sm pri',
        ),
    );
  };
  const outputsCard = h(
    'div',
    { class: 'card' },
    h('h2', {}, '4 · Resultado'),
    w.has_state
      ? [
          h('p', { class: 'muted' }, `${outs.resources.length} recurso(s) gerenciado(s) no estado.`),
          btn('Ver saídas (IPs, endereços)', loadOuts, 'sm'),
          outBox,
        ]
      : h(
          'p',
          { class: 'muted' },
          'Depois do primeiro apply, as saídas (IPs, endereço do balanceador…) aparecem aqui — e os workers criados podem ser cadastrados como servidores com um clique.',
        ),
  );
  // histórico
  const showLog = async rid => {
    const r = await api('GET', '/api/infra/runs/' + rid);
    modal(
      `Execução #${rid} — ${r.action} (${r.status})`,
      h('pre', { class: 'log', style: 'max-height:60vh;overflow:auto' }, r.log || '(sem saída ainda)'),
      null,
      'Fechar',
    );
  };
  const hist = h(
    'div',
    { class: 'card' },
    h('h2', {}, 'Histórico'),
    runs.length
      ? h(
          'table',
          {},
          h(
            'thead',
            {},
            h(
              'tr',
              {},
              ['#', 'Ação', 'Resultado', 'Por', 'Quando', ''].map(x => h('th', {}, x)),
            ),
          ),
          h(
            'tbody',
            {},
            runs.map(r =>
              h(
                'tr',
                {},
                h('td', {}, r.id),
                h('td', {}, r.action),
                h(
                  'td',
                  {},
                  badge(r.status),
                  r.summary &&
                    r.summary.add != null &&
                    h('span', { class: 'muted' }, ` +${r.summary.add} ~${r.summary.change} −${r.summary.destroy}`),
                ),
                h('td', {}, r.created_by),
                h('td', { class: 'muted' }, ago(r.started_at)),
                h('td', {}, h('button', { class: 'btn sm', onclick: () => showLog(r.id) }, 'Ver log')),
              ),
            ),
          ),
        )
      : empty('Nenhuma execução ainda.'),
  );
  // arquivos
  const fileView = h('pre', { class: 'log', style: 'max-height:380px;overflow:auto;display:none' });
  const files = h(
    'div',
    { class: 'card' },
    h('h2', {}, 'Código'),
    h(
      'p',
      { class: 'muted' },
      w.path.replace(/^.*\/(infra\/)/, '$1') + ' — somente leitura aqui; edite no repositório (ou use “Copiar e editar”).',
    ),
    h(
      'div',
      { class: 'row', style: 'flex-wrap:wrap' },
      w.files.map(f =>
        h(
          'button',
          {
            class: 'btn sm',
            onclick: async () => {
              const r = await act(() => api('GET', `/api/infra/${id}/file?name=${encodeURIComponent(f)}`));
              if (r) {
                fileView.style.display = 'block';
                fileView.textContent = r.content;
              }
            },
          },
          f,
        ),
      ),
    ),
    fileView,
    h(
      'div',
      { class: 'muted', style: 'margin-top:8px' },
      'Recursos declarados: ' +
        (w.resources_declared
          .map(r => r.type)
          .filter((v, i, a) => a.indexOf(v) === i)
          .join(', ') || '—'),
    ),
  );
  const node = h(
    'div',
    {},
    head(
      w.name,
      [h('a', { href: '#/infra' }, '← infraestrutura'), ' · ', w.path.replace(/^.*\/(infra\/)/, '$1')],
      can('admin') &&
        h(
          'button',
          {
            class: 'btn dan',
            onclick: async () => {
              if (
                (await ask(`Remover o workspace ${w.name} do painel? (o código não é apagado)`)) &&
                (await act(() => api('DELETE', '/api/infra/' + id), 'Removido'))
              )
                go('#/infra');
            },
          },
          'Remover',
        ),
    ),
    h(
      'div',
      { class: 'grid g2' },
      h('div', { class: 'grid' }, vars, files),
      h('div', { class: 'grid', style: 'align-content:start' }, actions, planCard, outputsCard, hist),
    ),
  );
  return { node, poll: w.busy };
}

EXTRA.views.infra = viewInfra;
