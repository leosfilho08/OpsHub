/* Pipeline padrão: o que vale para todas as aplicações que seguem o padrão, e quais são elas. */
import { act, api } from '../core/api.js';
import { h } from '../core/dom.js';
import { count } from '../core/format.js';
import { render } from '../core/router.js';
import { EXTRA, can } from '../core/state.js';
import { dataTable } from '../core/table.js';
import { alertBox, badge, btn, empty, field, head, item, mark, menu, modal, section, tabsNav, toast, toggle } from '../core/ui.js';
import { settingName, settingValue } from './app/inherit.js';
import { planPreview, stageEditor } from './app/stage-editor.js';
import { strategyFields } from './app/strategy-fields.js';

const SWITCHES = {
  auto_deploy: ['Deploy automático a cada commit', 'O painel consulta os repositórios a cada minuto, ou na hora com o webhook.'],
  trivy: ['Procurar vulnerabilidades na imagem (Trivy)', 'Mostra as críticas que já têm correção.'],
  trivy_block: ['Vulnerabilidade crítica bloqueia o deploy', 'Desligado, o pipeline avisa e segue.'],
  require_ci: ['Exigir CI verde', 'Vale nas aplicações do GitHub e do GitLab, e precisa do token. Nas outras, não muda nada.'],
  require_approval: ['Aprovação de um administrador', 'O pipeline pausa até alguém aprovar.'],
  backup_before_deploy: ['Backup antes do deploy', 'Bancos vinculados e volumes.'],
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
          : h('div', { class: 'hint' }, 'Nenhum valor muda agora. Passa a acompanhar o padrão.'),
        a.needs_token &&
          h(
            'div',
            { class: 'hint' },
            mark('warn', 'Sem token do GitHub ou GitLab, os próximos deploys vão falhar na etapa CI. Cadastre em GitHub e GitLab.'),
          ),
      ),
    ),
  );

function configTab(d) {
  const off = !can('admin'),
    v = d.values,
    I = {};
  const preview = h('div', {});
  const draw = () =>
    preview.replaceChildren(
      planPreview({
        custom: stages.read(),
        ci: I.require_ci.checked,
        approval: I.require_approval.checked,
        backup: I.backup_before_deploy.checked,
        strategy: strategy.read().strategy,
      }),
    );
  const sw = key => {
    const [row, input] = toggle(...SWITCHES[key], v[key], { disabled: off, onchange: draw });
    I[key] = input;
    return row;
  };
  const rows = Object.fromEntries(Object.keys(SWITCHES).map(k => [k, sw(k)]));
  const stages = stageEditor(v.custom_stages, { disabled: off, onChange: draw }),
    strategy = strategyFields(v, { disabled: off, onChange: draw }),
    memory = h('input', { value: v.memory, disabled: off }),
    cpus = h('input', { value: v.cpus, disabled: off });
  const read = () => ({
    ...Object.fromEntries(Object.entries(I).map(([k, i]) => [k, i.checked])),
    ...strategy.read(),
    custom_stages: stages.read(),
    memory: memory.value.trim(),
    cpus: cpus.value.trim(),
  });
  const store = async body => {
    const r = await act(() => api('PUT', '/api/pipeline-defaults', body));
    if (!r) return false;
    toast(r.apps ? `Padrão salvo. Muda em ${count(r.apps, ...PLURAL)} no próximo deploy` : 'Padrão salvo. Nenhuma aplicação mudou');
    render();
    return true;
  };
  const save = async () => {
    const body = read(),
      plan = await act(() => api('POST', '/api/pipeline-defaults/preview', body));
    if (!plan) return;
    if (!plan.changed.length) return toast('Nada mudou');
    if (!plan.apps.length) return store(body);
    modal(
      `Mudar o padrão em ${count(plan.apps.length, ...PLURAL)}?`,
      h(
        'div',
        {},
        h('p', { class: 'muted' }, 'Vale a partir do próximo deploy de cada uma. As outras continuam como estão.'),
        impactList(plan.apps),
      ),
      () => store(body),
      'Salvar padrão',
    );
  };
  draw();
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
          'As que já existiam ficaram como estavam, para nenhum deploy mudar sem você saber. As novas já nascem seguindo.',
          h('a', { class: 'btn sm', href: '#/pipeline/aplicacoes' }, 'Escolher aplicações'),
        ),
      ),
    h('div', { class: 'card' }, h('h2', {}, 'Etapas do pipeline padrão'), preview),
    h(
      'div',
      { class: 'sections mt5' },
      section('Código', 'Quando o pipeline começa.', rows.auto_deploy),
      section(
        'Etapas extras',
        'Até 5, depois dos testes, dentro da pasta do código. A imagem e o comando precisam servir para todas as aplicações que seguem o padrão.',
        stages.node,
      ),
      section('Segurança', 'Segredos no código sempre bloqueiam.', rows.trivy, rows.trivy_block),
      section(
        'Liberação',
        'O que precisa acontecer antes de tocar na produção.',
        rows.require_ci,
        rows.require_approval,
        rows.backup_before_deploy,
      ),
      section('Estratégia de deploy', 'Como a versão nova assume o lugar da antiga. Só vale para aplicações web.', strategy.node),
      section(
        'Limites',
        'Quanto cada réplica pode usar.',
        h('div', { class: 'form' }, field('Memória', memory, '', 'Por exemplo 512m.'), field('CPUs', cpus, '', 'Por exemplo 1 ou 0.5.')),
      ),
      section(
        'Fica em cada aplicação',
        'O que depende do código não tem padrão.',
        h(
          'p',
          { class: 'muted' },
          'Branch, pasta, Dockerfile, testes, comando de release, porta e health check. Um terabits.toml no repositório vale mais do que o padrão e do que os ajustes da tela.',
        ),
      ),
      off
        ? h('p', { class: 'hint' }, 'Só um administrador muda o padrão.')
        : h(
            'div',
            { class: 'savebar' },
            h('span', { class: 'hint grow' }, 'Antes de salvar, você vê o que muda em cada aplicação.'),
            btn('Salvar padrão', save, 'pri'),
          ),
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
      h('p', { class: 'muted' }, 'Os ajustes próprios destas aplicações dão lugar ao padrão, a partir do próximo deploy.'),
      impactList(plan.apps),
    ),
    async () => {
      if (!(await act(() => api('POST', '/api/pipeline-defaults/follow', { app_ids }), 'Pronto. Vale a partir do próximo deploy')))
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
    following = d.apps.filter(a => a.follow.length).length;
  const node = h(
    'div',
    {},
    head('Pipeline padrão', 'Configure uma vez e use em todas as aplicações. Cada uma ainda pode ter ajustes próprios.'),
    tabsNav(
      'Seções da Pipeline padrão',
      [
        ['#/pipeline', 'Configuração'],
        ['#/pipeline/aplicacoes', 'Aplicações', d.apps.length ? `${following} de ${d.apps.length}` : null],
      ],
      onApps ? '#/pipeline/aplicacoes' : '#/pipeline',
    ),
    onApps ? appsTab(d) : configTab(d),
  );
  return { node };
};
