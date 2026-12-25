/* Ligação de uma aplicação com a Pipeline padrão: cada ajuste diz se segue o padrão, se é só dela (e pode voltar) ou se é regra obrigatória. */
import { fill, h } from '../../core/dom.js';
import { count } from '../../core/format.js';
import { icon } from '../../core/icons.js';
import { can } from '../../core/state.js';
import { STRATEGIES } from './strategy-fields.js';
import { sayWindow } from './window-field.js';

// nome de cada ajuste e como dizer o valor dele
const onOff = v => (v ? 'ligado' : 'desligado');
const NAMES = {
  auto_deploy: ['Deploy automático a cada commit', onOff],
  deploy_window: ['Horário para publicar', sayWindow],
  tests: ['Testes', v => v || 'nenhum'],
  custom_stages: ['Etapas extras', v => (v.length ? v.map(x => x.name).join(', ') : 'nenhuma')],
  trivy: ['Procurar vulnerabilidades', onOff],
  trivy_block: ['Vulnerabilidade crítica bloqueia', onOff],
  require_ci: ['Exigir CI verde', onOff],
  require_approval: ['Aprovação de um administrador', onOff],
  backup_before_deploy: ['Backup antes do deploy', onOff],
  release: ['Comando de release', v => v || 'nenhum'],
  strategy: [
    'Estratégia de deploy',
    v => (STRATEGIES.find(s => s[0] === (v.strategy || v)) || ['', String(v)])[1].split(/[:(]/)[0].trim().toLowerCase(),
  ],
  memory: ['Memória', String],
  cpus: ['CPUs', String],
};
const settingName = key => NAMES[key][0];
const settingValue = (key, value) => NAMES[key][1](value);

const STEPS = ['tests', 'release']; // o padrão só entra em quem não tem o próprio comando

/** canEdit: a pessoa pode mudar. fixed: ajustes definidos no código desta aplicação, que os campos só mostram. Devolve as peças que as abas da aplicação usam. */
function inheritance(a, canEdit, fixed = new Set()) {
  const link = a.pipeline,
    items = new Map(),
    following = new Set(link.follow),
    total = h('span', {});
  const summary = () => {
    const n = [...items.keys()].filter(k => following.has(k)).length;
    total.textContent =
      n === items.size
        ? fixed.size
          ? 'Fora o que o código desta aplicação define, tudo segue o padrão.'
          : 'Todos os ajustes desta página seguem o padrão.'
        : `${n} de ${count(items.size, 'ajuste', 'ajustes')} seguem o padrão.`;
    all.hidden = n === items.size;
  };
  const action = (key, text, name, fn) =>
    canEdit && [
      ' ',
      h('button', { type: 'button', class: 'linkish a', 'aria-label': `${name} em ${settingName(key)}`, onclick: fn }, text),
    ];
  const must = new Set(link.locked);
  const rule = (...text) => [
    h('span', { class: 'mark' }, icon('lock'), h('span', {}, text)),
    can('admin') && [' ', h('a', { href: '#/pipeline' }, 'Mudar para todas')],
  ];
  const paintStep = key => {
    const { line, filled } = items.get(key),
      std = link.defaults[key];
    if (must.has(key)) {
      if (filled()) return fill(line, rule('Obrigatório ter testes. Estes são só desta aplicação.'));
      return fill(
        line,
        rule(
          'Obrigatório ter testes. ',
          std ? ['Usa o da Pipeline padrão: ', h('code', {}, std), '.'] : 'Sem um comando aqui, o próximo deploy para.',
        ),
      );
    }
    line.hidden = !std;
    if (filled()) fill(line, 'Só desta aplicação. Apague o comando para usar o da Pipeline padrão.');
    else if (following.has(key))
      fill(
        line,
        h('span', {}, 'Usa o da Pipeline padrão: ', h('code', {}, std), '.'),
        action(key, 'Não usar aqui', 'Não usar o padrão', () => own(key)),
      );
    else
      fill(
        line,
        h('span', {}, 'Não usa o da Pipeline padrão.'),
        action(key, 'Seguir o padrão', 'Seguir o padrão', () => follow(key)),
      );
  };
  const paint = key => {
    if (STEPS.includes(key)) return paintStep(key);
    const { line } = items.get(key),
      std = settingValue(key, link.defaults[key]);
    if (must.has(key)) return fill(line, rule('Regra obrigatória: igual em todas as aplicações.'));
    if (following.has(key))
      return fill(
        line,
        link.from_code.includes(key) ? `O código da pipeline (terabits.toml) vale mais aqui. Padrão: ${std}.` : 'Segue o padrão.',
      );
    fill(
      line,
      h('span', {}, `Só desta aplicação. Padrão: ${std}.`),
      action(key, 'Seguir o padrão', 'Seguir o padrão', () => follow(key)),
    );
  };
  const follow = key => {
    following.add(key);
    items.get(key).write(link.defaults[key]);
    paint(key);
    summary();
  };
  const fixedNote = () => h('p', { class: 'hint inh' }, 'Definido no código da pipeline desta aplicação.');
  /** Testes e release: filled() diz se a aplicação tem o próprio comando; changed() roda quando ela passa a usar o padrão ou deixa. */
  const step = (key, filled, changed = () => {}) => line(key, changed, filled);
  /** Linha que acompanha um ajuste. write(valor) põe o valor do padrão no campo. */
  const line = (key, write, filled) => {
    if (fixed.has(key)) return fixedNote();
    if (!link.can_follow) return null;
    const el = h('p', { class: 'hint inh', role: 'status' });
    items.set(key, { line: el, write, filled });
    paint(key);
    summary();
    return el;
  };
  /** A pessoa mexeu no ajuste: ele passa a ser só desta aplicação. */
  const own = key => {
    if (!following.delete(key)) return;
    if (STEPS.includes(key)) items.get(key).write();
    paint(key);
    summary();
  };
  const all = h(
    'button',
    { type: 'button', class: 'btn sm', disabled: !canEdit, onclick: () => [...items.keys()].forEach(k => following.has(k) || follow(k)) },
    'Seguir o padrão em tudo',
  );
  return {
    line,
    own,
    step,
    fixedNote,
    repaint: key => items.has(key) && paint(key),
    follows: key => link.can_follow && following.has(key),
    /** Regra obrigatória: o campo só mostra o valor (nos testes, cada aplicação ainda pode ter os próprios). */
    locked: key => must.has(key) && !STEPS.includes(key),
    /** Comando que o padrão empresta a esta aplicação, se ela não tem o próprio. */
    lent: key => (items.has(key) && following.has(key) && !items.get(key).filled() ? link.defaults[key] : ''),
    active: link.can_follow,
    asked: () => (link.can_follow ? { pipeline_follow: Object.fromEntries([...items.keys()].map(k => [k, following.has(k)])) } : {}),
    bar: () => h('div', { class: 'row' }, total, all),
  };
}

export { inheritance, settingName, settingValue };
