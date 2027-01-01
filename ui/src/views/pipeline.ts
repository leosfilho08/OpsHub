/* Pipeline padrão: o que vale para todas as aplicações que seguem o padrão, e quais são elas. */
import { act, api } from '../core/api';
import { fill, h } from '../core/dom';
import { count } from '../core/format';
import { icon } from '../core/icons';
import { rename, render } from '../core/router';
import { EXTRA, can, staff } from '../core/state';
import { dataTable } from '../core/table';
import { languagesTab } from './languages';
import { alertBox, badge, btn, empty, field, head, item, mark, menu, modal, section, segments, tabsNav, toast, toggle } from '../core/ui';
import { edited, unsaved } from '../core/unsaved';
import { codeEditor } from './app/code-editor';
import { saveSeen } from '../core/conflict';
import { settingName, settingValue } from './app/inherit';
import { MAX_STAGES, planPreview, stageEditor } from './app/stage-editor';
import { strategyFields } from './app/strategy-fields';
import { DEFAULT_WORDS } from './app/toml-words';
import { windowField } from './app/window-field';

const SWITCHES = {
  auto_deploy: ['Publicar a cada commit', 'O painel consulta os repositórios a cada minuto, ou na hora com o webhook.'],
  trivy: ['Procurar vulnerabilidades na imagem (Trivy)', 'Mostra as críticas que já têm correção.'],
  trivy_block: ['Vulnerabilidade crítica bloqueia a publicação', 'Desligado, a publicação avisa e segue.'],
  require_ci: ['Exigir CI verde', 'Vale nas aplicações do GitHub e do GitLab, e precisa do token. Nas outras, não muda nada.'],
  require_approval: ['Aprovação de um administrador', 'A publicação espera até alguém aprovar.'],
  backup_before_deploy: ['Backup antes de publicar', 'Bancos vinculados e volumes.'],
};

const PLURAL = ['aplicação', 'aplicações'];

/** O que muda em cada aplicação, uma por linha. */
const impactList = apps =>
  h(
    'ul',
    { class: 'impact' },
    apps.map(a =>
      h(
        'li',
        {},
        h('b', {}, a.name),
        a.changes.length
          ? a.changes.map(c =>
              h(
                'div',
                { class: 'hint' },
                c.key === 'strategy' && c.from.strategy === c.to.strategy
                  ? `${settingName(c.key)}: muda a troca gradual de tráfego`
                  : `${settingName(c.key)}: de ${settingValue(c.key, c.from)} para ${settingValue(c.key, c.to)}`,
              ),
            )
          : !a.needs_tests && h('div', { class: 'hint' }, 'Nenhum valor muda agora. Passa a acompanhar o padrão.'),
        a.needs_tests &&
          h('div', { class: 'hint' }, mark('warn', 'Não tem testes: a próxima publicação dela vai parar até alguém cadastrar.')),
        a.needs_token &&
          h(
            'div',
            { class: 'hint' },
            mark(
              'warn',
              'Sem token do GitHub ou GitLab, as próximas publicações vão falhar na etapa CI. Cadastre em Integrações, GitHub e GitLab.',
            ),
          ),
      ),
    ),
  );

/** Os ajustes do padrão em campos. Devolve { node, read() }; onChange(ajustes) roda a cada mudança. */
function settingsForm(v, off, onChange) {
  const locked = new Set(v.locked),
    I = {},
    changed = () => onChange(read());
  const sw = key => {
    const [row, input] = toggle(...(SWITCHES[key] as [string, string]), v[key], { disabled: off, onchange: changed });
    I[key] = input;
    return h('div', { class: 'ruled' }, row, lock(key));
  };
  // o cadeado de cada ajuste: ligado, nenhuma aplicação muda sozinha
  const lock = key => {
    const b = h('button', { type: 'button', class: 'btn sm lock', disabled: off }),
      input = I[key];
    const paint = () => {
      const on = locked.has(key);
      const text = !on ? 'Opcional' : input && !input.checked ? 'Sempre desligado' : 'Obrigatório';
      fill(b, icon(on ? 'lock' : 'unlock'), text);
      b.setAttribute('aria-pressed', String(on));
      b.setAttribute('aria-label', `${text}: regra de ${settingName(key)}`);
      b.title = on
        ? 'Igual em todas as aplicações. Clique para deixar cada uma mudar'
        : 'Cada aplicação pode mudar. Clique para tornar obrigatório';
    };
    b.onclick = () => {
      if (!locked.delete(key)) locked.add(key);
      edited(b);
      paint();
      changed();
    };
    input?.addEventListener('change', paint);
    paint();
    return b;
  };
  const rows = Object.fromEntries(Object.keys(SWITCHES).map(k => [k, sw(k)]));
  const stages = stageEditor(v.custom_stages, { disabled: off, onChange: changed }),
    strategy = strategyFields(v, { disabled: off, onChange: changed }),
    hours = windowField(v.deploy_window, { disabled: off, onChange: changed });
  const T = Object.fromEntries(
    ['test_image', 'test_command', 'release_command', 'memory', 'cpus'].map(k => [
      k,
      h('input', { value: v[k], disabled: off, class: k.includes('command') ? 'mono' : '', oninput: changed }),
    ]),
  );
  function read() {
    return {
      ...Object.fromEntries(Object.entries(I).map(([k, i]: [string, any]) => [k, i.checked])),
      ...Object.fromEntries(Object.entries(T).map(([k, i]) => [k, i.value.trim()])),
      ...strategy.read(),
      deploy_window: hours.read(),
      custom_stages: stages.read(),
      locked: [...locked],
    };
  }
  const node = h(
    'div',
    { class: 'sections' },
    section(
      'Código',
      'Quando a publicação começa.',
      rows.auto_deploy,
      h('div', { class: 'ruled top mt4' }, hours.node, lock('deploy_window')),
    ),
    section(
      'Testes',
      'Rodam antes do build, nas aplicações que não têm teste próprio.',
      h(
        'div',
        { class: 'form' },
        field('Imagem', T.test_image, '', 'Por exemplo node:22-alpine.'),
        field('Comando', T.test_command, '', 'Vazio: quem não tem teste próprio segue sem testes.'),
      ),
      h(
        'div',
        { class: 'ruled mt3' },
        h('p', { class: 'hint m0' }, 'Obrigatório: cada aplicação ainda pode ter os próprios testes, mas nenhuma publica sem.'),
        lock('tests'),
      ),
    ),
    section(
      'Etapas extras',
      `Até ${MAX_STAGES}, depois dos testes, dentro da pasta do código. A imagem e o comando precisam servir para todas as aplicações que seguem o padrão.`,
      stages.node,
      h(
        'div',
        { class: 'ruled mt3' },
        h('p', { class: 'hint m0' }, 'Obrigatório: todas rodam estas etapas, e só estas.'),
        lock('custom_stages'),
      ),
    ),
    section('Segurança', 'Segredos no código sempre bloqueiam.', rows.trivy, rows.trivy_block),
    section(
      'Liberação',
      'O que precisa acontecer antes de tocar na produção.',
      rows.require_ci,
      rows.require_approval,
      rows.backup_before_deploy,
      field('Comando de release', T.release_command, 'mt4', 'Roda antes de publicar, nas aplicações que não têm comando próprio.'),
    ),
    section(
      'Estratégia de publicação',
      'Como a versão nova assume o lugar da antiga. Só vale para aplicações web.',
      strategy.node,
      h('div', { class: 'ruled mt3' }, h('span'), lock('strategy')),
    ),
    section(
      'Limites',
      'Quanto cada réplica pode usar.',
      h(
        'div',
        { class: 'form' },
        h('div', {}, field('Memória', T.memory, '', 'Por exemplo 512m.'), h('div', { class: 'mt2' }, lock('memory'))),
        h('div', {}, field('CPUs', T.cpus, '', 'Por exemplo 1 ou 0.5.'), h('div', { class: 'mt2' }, lock('cpus'))),
      ),
    ),
    section(
      'Fica em cada aplicação',
      'O que depende do código não tem padrão.',
      h(
        'p',
        { class: 'muted' },
        'Branch, pasta, Dockerfile, porta e verificação de saúde. Um opsteira.toml no repositório vale mais do que o padrão e do que os ajustes da tela, menos no que é obrigatório.',
      ),
    ),
  );
  return { node, read, missing: hours.missing };
}

function configTab(d, startInCode) {
  const off = !can('admin'),
    preview = h('div', {}),
    body = h('div', { class: 'mt5' });
  let inCode = false,
    form;
  const draw = v =>
    preview.replaceChildren(
      planPreview({
        test: v.test_command,
        custom: v.custom_stages,
        ci: v.require_ci,
        approval: v.require_approval,
        backup: v.backup_before_deploy,
        release: v.release_command,
        strategy: v.strategy,
      }),
    );
  const editor = codeEditor(d.code, {
    url: '/api/pipeline-defaults/code',
    label: 'Código da pipeline padrão',
    readOnly: off,
    words: DEFAULT_WORDS,
    onSave: () => off || save(),
    describe: () => 'O desenho das etapas já mostra este código.',
    onValid: r => draw(r.values),
  });
  const codeView = h(
    'div',
    {},
    h(
      'p',
      { class: 'muted' },
      'A mesma configuração do formulário, em TOML. O que não estiver escrito volta ao valor de fábrica. Os comandos rodam em containers neste servidor.',
    ),
    editor.node,
  );
  const showForm = v => {
    form = settingsForm(v, off, draw);
    body.replaceChildren(form.node);
    draw(v);
  };
  const mode = h('div', { 'data-free': true });
  const paintMode = () =>
    mode.replaceChildren(
      segments(
        'Como editar',
        [
          ['form', 'Formulário'],
          ['code', 'Código'],
        ],
        inCode ? 'code' : 'form',
        v => swap(v === 'code'),
      ),
    );
  // os dois modos editam a mesma coisa: ao trocar, o que foi mudado em um vai para o outro
  async function swap(toCode) {
    if (toCode === inCode) return;
    const pending = unsaved();
    if (toCode) {
      const r = await act(() => api('POST', '/api/pipeline-defaults/code', { values: form.read(), code: editor.read() }));
      if (r) {
        inCode = true;
        body.replaceChildren(codeView);
        await editor.write(r.code);
      }
    } else {
      const r = await editor.check();
      if (r && r.ok) {
        inCode = false;
        showForm(r.values);
      } else toast('Corrija os erros do código para voltar ao formulário', true);
    }
    rename(inCode ? '#/pipeline/codigo' : '#/pipeline');
    if (pending) edited(body);
    else editor.clean();
    paintMode();
  }
  const store = async data => {
    const r = await saveSeen('PUT', '/api/pipeline-defaults', { ...data, seen: d.updated_at }, '');
    if (!r) return false;
    toast(r.apps ? `Padrão salvo. Muda em ${count(r.apps, ...PLURAL)} na próxima publicação` : 'Padrão salvo. Nenhuma aplicação mudou');
    render();
    return true;
  };
  const save = async () => {
    if (inCode) {
      const r = await editor.check();
      if (!r || !r.ok) return toast('Corrija os erros antes de salvar', true);
    } else if (form.missing()) return toast(form.missing(), true);
    const data = inCode ? { code: editor.read() } : form.read(),
      plan = await act(() => api('POST', '/api/pipeline-defaults/preview', data));
    if (!plan) return;
    if (!plan.changed.length && !plan.text_changed) return toast('Nada mudou');
    if (!plan.apps.length) return store(data);
    modal(
      `Mudar o padrão em ${count(plan.apps.length, ...PLURAL)}?`,
      h(
        'div',
        {},
        h('p', { class: 'muted' }, 'Vale a partir da próxima publicação de cada uma. As outras continuam como estão.'),
        impactList(plan.apps),
      ),
      () => store(data),
      'Salvar padrão',
    );
  };
  showForm(d.values);
  if (startInCode) {
    inCode = true;
    body.replaceChildren(codeView);
    editor.check();
  }
  paintMode();
  const following = d.apps.filter(a => a.follow.length).length;
  return h(
    'div',
    {},
    d.apps.length > 0 &&
      !following &&
      h(
        'div',
        { class: 'mb4' },
        alertBox(
          'info',
          'Nenhuma aplicação segue o padrão ainda',
          'As que já existiam ficaram como estavam, para nenhuma publicação mudar sem você saber. As novas já nascem seguindo.',
          h('a', { class: 'btn sm', href: '#/pipeline/aplicacoes' }, 'Escolher aplicações'),
        ),
      ),
    h(
      'div',
      { class: 'card' },
      h('div', { class: 'row between mb4' }, h('h2', { class: 'm0' }, 'Etapas da pipeline padrão'), mode),
      preview,
    ),
    body,
    off
      ? h('p', { class: 'hint' }, 'Só um administrador muda o padrão.')
      : h(
          'div',
          { class: 'savebar' },
          h('span', { class: 'hint grow' }, 'Antes de salvar, você vê o que muda em cada aplicação.'),
          btn('Salvar padrão', save, 'pri'),
        ),
  );
}

const names = keys => keys.map(settingName).join(', ');
const stateOf = a => (!a.own.length ? 'all' : a.follow.length ? 'some' : 'none');
const STATE = {
  all: ['success', 'segue o padrão'],
  some: ['info', 'segue em parte'],
  none: ['skipped', 'não segue'],
};

/** Mostra o que muda e, com o sim da pessoa, faz as aplicações seguirem o padrão em tudo. */
async function followAll(apps) {
  const app_ids = apps.map(a => a.id),
    plan = await act(() => api('POST', '/api/pipeline-defaults/follow', { app_ids, dry_run: true }));
  if (!plan) return;
  modal(
    apps.length === 1 ? `Seguir o padrão em ${apps[0].name}?` : `Seguir o padrão em ${count(apps.length, ...PLURAL)}?`,
    h(
      'div',
      {},
      h('p', { class: 'muted' }, 'Os ajustes próprios destas aplicações dão lugar ao padrão, a partir da próxima publicação.'),
      impactList(plan.apps),
    ),
    async () => {
      if (!(await act(() => api('POST', '/api/pipeline-defaults/follow', { app_ids }), 'Pronto. Vale a partir da próxima publicação')))
        return false;
      render();
    },
    'Seguir o padrão',
  );
}

function appsTab(d) {
  const out = d.apps.filter(a => a.own.length);
  return dataTable({
    key: 'pipeline-apps',
    rows: d.apps,
    order: [0, 'asc'],
    search: a => a.name,
    placeholder: 'Buscar aplicação',
    filters: [
      {
        id: 'state',
        label: 'Todas as situações',
        options: Object.entries(STATE).map(([k, s]) => [k, s[1][0].toUpperCase() + s[1].slice(1)]),
        test: (a, x) => stateOf(a) === x,
      },
    ],
    actions: can('admin') && out.length > 1 && btn('Todas seguirem o padrão', () => followAll(out), 'sm'),
    columns: [
      { name: 'Aplicação', sort: a => a.name, cell: a => h('a', { href: `#/apps/${a.id}/flow` }, a.name) },
      { name: 'Situação', sort: a => STATE[stateOf(a)][1], cell: a => badge(...STATE[stateOf(a)]) },
      {
        name: 'Diferente do padrão',
        cell: a => [
          a.different.length ? names(a.different) : h('span', { class: 'muted' }, a.own.length ? 'Igual hoje, mas não muda junto' : 'Nada'),
          a.from_code.length > 0 && h('div', { class: 'hint' }, 'Pelo código da pipeline: ' + names(a.from_code)),
        ],
      },
      {
        name: '',
        cls: 'act',
        cell: a =>
          menu(
            'Ações de ' + a.name,
            can('admin') && a.own.length > 0 && item('check', 'Seguir o padrão em tudo', () => followAll([a])),
            item('settings', 'Abrir a pipeline dela', null, { href: `#/apps/${a.id}/flow` }),
          ),
      },
    ],
    none: empty(
      'Nenhuma aplicação ainda',
      'As que você cadastrar já nascem seguindo o padrão.',
      can('dev') && h('a', { class: 'btn', href: '#/start' }, 'Cadastrar aplicação'),
    ),
  });
}

EXTRA.views.pipeline = async parts => {
  const d = await api('GET', '/api/pipeline-defaults'),
    onApps = parts[1] === 'aplicacoes',
    onLanguages = parts[1] === 'linguagens' && staff('dev'),
    following = d.apps.filter(a => a.follow.length).length;
  const node = h(
    'div',
    {},
    head(
      'Pipeline padrão',
      'Configure uma vez e use em todas as aplicações. Cada uma ainda pode ter ajustes próprios, menos no que tiver o cadeado.',
    ),
    tabsNav(
      'Seções da Pipeline padrão',
      [
        ['#/pipeline', 'Configuração'],
        ['#/pipeline/aplicacoes', 'Aplicações', d.apps.length ? `${following} de ${d.apps.length}` : null],
        staff('dev') && ['#/pipeline/linguagens', 'Linguagens'],
      ].filter(Boolean),
      onApps ? '#/pipeline/aplicacoes' : onLanguages ? '#/pipeline/linguagens' : '#/pipeline',
    ),
    onLanguages ? await languagesTab() : onApps ? appsTab(d) : configTab(d, parts[1] === 'codigo'),
  );
  return { node };
};
