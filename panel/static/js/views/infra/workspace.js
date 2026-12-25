/* Infraestrutura como código: um ambiente, com plano, aplicação e estado. */
import { icon } from '../../core/icons.js';
import { act, api } from '../../core/api.js';
import { add, fill, h } from '../../core/dom.js';
import { ago, count } from '../../core/format.js';
import { go, render } from '../../core/router.js';
import { can } from '../../core/state.js';
import { secret } from '../../core/secret.js';
import { dataTable } from '../../core/table.js';
import { alertBox, ask, badge, btn, crumbs, empty, field, head, item, menuBtn, modal, section, sel, toast } from '../../core/ui.js';

// tipos do HCL, em palavras
const TYPE = {
  string: 'texto',
  number: 'número',
  bool: 'sim ou não',
  'list(string)': 'lista de textos',
  'map(string)': 'pares nome = valor',
};

const ACT = {
  create: ['criar', 'success'],
  update: ['alterar', 'warning'],
  delete: ['destruir', 'failed'],
  replace: ['recriar', 'failed'],
};

export const shortPath = p => p.replace(/^.*\/(infra\/)/, '$1');

const strVal = v => (v == null || v === '' ? '' : typeof v === 'object' ? JSON.stringify(v) : String(v));

export async function viewInfraWs(id) {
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
          ['', v.default ? 'padrão (' + v.default + ')' : 'escolha'],
          ['true', 'verdadeiro'],
          ['false', 'falso'],
        ],
        val,
        !can('admin'),
      ));
    if (/^(list|set|map|object|tuple)/.test(v.type))
      return (vf[v.name] = h('textarea', { rows: 2, class: 'mono', placeholder: ph || '{ }', disabled: !can('admin') }, val));
    if (v.secret) return (vf[v.name] = secret({ saved: v.set, placeholder: ph, label: v.name, disabled: !can('admin') }));
    return (vf[v.name] = h('input', {
      type: v.type === 'number' ? 'number' : 'text',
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
      ...w.var_files.map(f => [f, f + (/floci/.test(f) ? ' (laboratório, emulador)' : /example/.test(f) ? ' (exemplo)' : '')]),
    ],
    w.var_file,
    !can('admin'),
  );
  const varField = v =>
    h(
      'div',
      { class: 'fld' },
      h(
        'label',
        { class: 'row' },
        h('span', { class: 'mono' }, v.name),
        v.required && !v.set && badge('warning', 'obrigatória'),
        v.secret && badge('skipped', 'sensível'),
      ),
      control(v),
      h(
        'div',
        { class: 'hint' },
        [v.description, v.validation_msg && 'Regra: ' + v.validation_msg, TYPE[v.type] || v.type].filter(Boolean).join(' · '),
      ),
    );
  const vars = section(
    'Variáveis',
    'Lidas de variables.tf. O que ficar vazio usa o padrão do código ou do arquivo de variáveis. Valores sensíveis nunca aparecem de novo.',
    field('Arquivo de variáveis base', vfile),
    h('div', { class: 'form mt4' }, w.variables.map(varField)),
    missing.length > 0 &&
      h(
        'p',
        { class: 'hint mt3' },
        `Obrigatórias sem valor aqui: ${missing.map(v => v.name).join(', ')}. Podem vir do arquivo de variáveis; senão o plano avisa.`,
      ),
    can('admin') &&
      h(
        'div',
        { class: 'row mt4' },
        btn('Salvar variáveis', async () => {
          if (await saveVars()) render();
        }),
      ),
  );
  const start = async (action, extra) => {
    if (can('admin')) await saveVars();
    if (await act(() => api('POST', `/api/infra/${id}/action`, { action, ...extra }), 'Executando')) setTimeout(render, 600);
  };
  const steps = h(
    'div',
    { class: 'steps' },
    [
      ['Variáveis', !missing.length || w.var_file],
      ['Inicializar', w.initialized],
      ['Plan', !!w.plan_ready || w.has_state],
      ['Aplicado', w.has_state],
    ].map(([t, ok], i) => h('span', { class: 'step ' + (ok ? 'ok' : '') }, h('i', {}, ok ? icon('check') : i + 1), t)),
  );
  const planned = !!w.plan_ready;
  const actions = section(
    'Executar',
    'Planejar só calcula o que mudaria. Nada é criado até um administrador aplicar o plano revisado.',
    steps,
    h(
      'div',
      { class: 'row mt4' },
      btn('Planejar', () => start('plan'), planned ? '' : 'pri', { icon: 'play', disabled: w.busy }),
      btn('Inicializar', () => start('init'), '', { disabled: w.busy }),
      btn('Validar', () => start('validate'), '', { disabled: w.busy }),
      w.busy && h('span', { class: 'row muted' }, h('span', { class: 'dot run' }), 'Executando. Esta tela se atualiza sozinha.'),
    ),
    !st.ready && h('div', { class: 'mt3' }, alertBox('warn', 'Não dá para executar ainda', st.hint)),
  );
  // plano pendente
  const pr = w.plan_ready,
    lp = w.last_plan;
  const planCard = h('div', {});
  if (pr && lp) {
    const s = lp.summary;
    const destroyMode = s.mode === 'destroy';
    add(
      planCard,
      h(
        'div',
        { class: 'row mb3' },
        h('span', { class: 't-ok' }, `+${s.add} criar`),
        h('span', { class: 't-warn' }, `~${s.change} alterar`),
        h('span', { class: 't-bad' }, `−${s.destroy} destruir`),
        h('span', { class: 'muted' }, `plano #${lp.id}, ${ago(lp.started_at)}`),
        destroyMode && badge('failed', 'destruição'),
      ),
      s.changes && s.changes.length
        ? dataTable({
            key: 'infra-plan-' + id,
            rows: s.changes,
            search: c => c.address + ' ' + c.type,
            placeholder: 'Buscar recurso',
            columns: [
              { name: 'Recurso', sort: c => c.address, cell: c => h('span', { class: 'mono wrap' }, c.address) },
              { name: 'Tipo', sort: c => c.type, cell: c => h('span', { class: 'muted' }, c.type) },
              { name: 'O que acontece', sort: c => c.action, cell: c => badge(ACT[c.action][1], ACT[c.action][0]) },
            ],
          })
        : h(
            'p',
            { class: 'muted' },
            s.no_changes
              ? 'A infraestrutura já está como o código descreve. Nada a fazer.'
              : 'Sem detalhe de recursos: o plano foi gerado, mas a listagem não está disponível.',
          ),
      s.destroy > 0 &&
        !destroyMode &&
        h(
          'div',
          { class: 'mt3' },
          alertBox('bad', 'Este plano destrói ou recria recursos', 'Confira a lista acima: os dados desses recursos podem ser perdidos.'),
        ),
      can('admin')
        ? h(
            'div',
            { class: 'row mt3' },
            btn(
              destroyMode ? 'Destruir tudo' : 'Aplicar este plano',
              async () => {
                let confirmTxt;
                if (destroyMode) {
                  confirmTxt = await ask('Isto DESTRÓI os recursos. Digite o nome do workspace para confirmar.', {
                    type: w.name,
                    ok: 'Destruir',
                  });
                  if (!confirmTxt) return;
                } else if (!(await ask(`Aplicar o plano #${lp.id}? Vai criar ${s.add}, alterar ${s.change} e destruir ${s.destroy}.`)))
                  return;
                const r = await act(
                  () => api('POST', `/api/infra/${id}/action`, { action: 'apply', plan_id: lp.id, confirm: confirmTxt }),
                  'Aplicando',
                );
                if (r) setTimeout(render, 600);
              },
              destroyMode ? 'dan solid' : 'pri',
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
          : 'Use Planejar para ver exatamente o que seria criado, alterado ou destruído.',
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
            'div',
            { class: 'kv mt3 mb3' },
            r.outputs.flatMap(o => [
              h('div', { class: 'mono' }, o.name),
              h('div', { class: 'mono wrap' }, o.sensitive ? '(sensível)' : strVal(o.value)),
            ]),
          )
        : h('p', { class: 'muted mt3' }, r.note || 'Sem saídas.'),
      can('admin') &&
        r.outputs.some(o => o.name === 'worker_public_ips') &&
        btn(
          'Cadastrar workers como servidores do painel',
          async () => {
            const x = await act(() => api('POST', `/api/infra/${id}/action`, { action: 'register-servers' }));
            if (x)
              toast(
                count(x.added.length, 'servidor cadastrado', 'servidores cadastrados') +
                  (x.skipped.length ? `, ${x.skipped.length} já no painel` : ''),
              );
          },
          'sm pri',
        ),
    );
  };
  const outputsCard = section(
    'Resultado',
    'As saídas do código, como IPs e o endereço do balanceador. Os workers criados podem virar servidores do painel com um clique.',
    w.has_state
      ? [
          h('p', { class: 'muted mb3' }, count(outs.resources.length, 'recurso gerenciado', 'recursos gerenciados') + ' no estado.'),
          btn('Ver saídas', loadOuts, '', { icon: 'eye' }),
          outBox,
        ]
      : h('p', { class: 'muted' }, 'Aparece depois da primeira aplicação.'),
  );
  // histórico
  const showLog = async rid => {
    const r = await act(() => api('GET', '/api/infra/runs/' + rid));
    if (r) modal(`Execução #${rid}: ${r.action}`, h('pre', { class: 'log tall' }, r.log || '(sem saída ainda)'), null, null, 'wide');
  };
  const hist = dataTable({
    key: 'infra-runs-' + id,
    title: 'Histórico',
    rows: runs,
    search: r => [r.id, r.action, r.created_by].join(' '),
    placeholder: 'Buscar execução',
    size: 10,
    none: empty('Nenhuma execução ainda'),
    columns: [
      { name: 'Execução', sort: r => r.id, cell: r => ['#' + r.id + ' ', h('b', {}, r.action)] },
      {
        name: 'Resultado',
        sort: r => r.status,
        cell: r => [
          badge(r.status),
          r.summary?.add != null && h('span', { class: 'muted' }, ` +${r.summary.add} ~${r.summary.change} −${r.summary.destroy}`),
        ],
      },
      { name: 'Por', sort: r => r.created_by, cell: r => r.created_by },
      { name: 'Quando', sort: r => r.started_at, cell: r => h('span', { class: 'muted' }, ago(r.started_at)) },
      { name: '', cls: 'act', cell: r => btn('Ver log', () => showLog(r.id), 'sm') },
    ],
  });
  // arquivos
  const openFile = async f => {
    const r = await act(() => api('GET', `/api/infra/${id}/file?name=${encodeURIComponent(f)}`));
    if (r) modal(f, h('pre', { class: 'log tall' }, r.content), null, null, 'wide');
  };
  const files = section(
    'Código',
    `${shortPath(w.path)}. Aqui é só leitura: edite no repositório ou use Copiar e editar na lista de pastas.`,
    h(
      'div',
      { class: 'row' },
      w.files.map(f => btn(f, () => openFile(f), 'sm mono')),
    ),
    h('p', { class: 'hint mt3' }, 'Recursos declarados: ' + ([...new Set(w.resources_declared.map(r => r.type))].join(', ') || 'nenhum')),
  );
  const remove = async () => {
    if (
      (await ask(`Remover o workspace ${w.name} do painel? O código não é apagado.`)) &&
      (await act(() => api('DELETE', '/api/infra/' + id), 'Removido'))
    )
      go('#/infra');
  };
  const node = h(
    'div',
    {},
    crumbs(['#/infra', 'Infraestrutura como código'], [null, w.name]),
    head(
      w.name,
      h('span', { class: 'mono' }, shortPath(w.path)),
      can('admin') &&
        menuBtn(
          'Ações',
          item('trash', 'Planejar destruição', () => start('plan-destroy'), { danger: true, disabled: w.busy }),
          item('x', 'Remover do painel', remove, { danger: true }),
        ),
    ),
    h(
      'div',
      { class: 'sections' },
      actions,
      section('Revisar e aplicar', 'Só o plano mostrado aqui é aplicado. Se as variáveis mudarem, gere outro.', planCard),
      outputsCard,
      vars,
      files,
    ),
    hist,
  );
  return { node, poll: w.busy };
}
