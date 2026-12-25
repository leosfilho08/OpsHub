/* Ligação de uma aplicação com a Pipeline padrão: cada ajuste diz se segue o padrão ou se é só dela, e pode voltar. */
import { fill, h } from '../../core/dom.js';
import { count } from '../../core/format.js';
import { STRATEGIES } from './strategy-fields.js';

// nome de cada ajuste e como dizer o valor dele
const onOff = v => (v ? 'ligado' : 'desligado');
const NAMES = {
  auto_deploy: ['Deploy automático a cada commit', onOff],
  custom_stages: ['Etapas extras', v => (v.length ? v.map(x => x.name).join(', ') : 'nenhuma')],
  trivy: ['Procurar vulnerabilidades', onOff],
  trivy_block: ['Vulnerabilidade crítica bloqueia', onOff],
  require_ci: ['Exigir CI verde', onOff],
  require_approval: ['Aprovação de um administrador', onOff],
  backup_before_deploy: ['Backup antes do deploy', onOff],
  strategy: [
    'Estratégia de deploy',
    v => (STRATEGIES.find(s => s[0] === (v.strategy || v)) || ['', String(v)])[1].split(/[:(]/)[0].trim().toLowerCase(),
  ],
  memory: ['Memória', String],
  cpus: ['CPUs', String],
};
const settingName = key => NAMES[key][0];
const settingValue = (key, value) => NAMES[key][1](value);

/** canEdit: a pessoa pode mudar. Devolve as peças que as abas da aplicação usam. */
function inheritance(a, canEdit) {
  const link = a.pipeline,
    items = new Map(),
    following = new Set(link.follow),
    total = h('span', {});
  const summary = () => {
    const n = [...items.keys()].filter(k => following.has(k)).length;
    total.textContent =
      n === items.size
        ? 'Todos os ajustes desta página seguem o padrão.'
        : `${n} de ${count(items.size, 'ajuste', 'ajustes')} seguem o padrão.`;
    all.hidden = n === items.size;
  };
  const paint = key => {
    const { line } = items.get(key),
      std = settingValue(key, link.defaults[key]);
    if (following.has(key))
      return fill(
        line,
        link.from_code.includes(key) ? `O código da pipeline (terabits.toml) vale mais aqui. Padrão: ${std}.` : 'Segue o padrão.',
      );
    fill(
      line,
      h('span', {}, `Só desta aplicação. Padrão: ${std}.`),
      canEdit && [
        ' ',
        h(
          'button',
          { type: 'button', class: 'linkish a', 'aria-label': 'Seguir o padrão em ' + settingName(key), onclick: () => follow(key) },
          'Seguir o padrão',
        ),
      ],
    );
  };
  const follow = key => {
    following.add(key);
    items.get(key).write(link.defaults[key]);
    paint(key);
    summary();
  };
  /** Linha que acompanha um ajuste. write(valor) põe o valor do padrão no campo. */
  const line = (key, write) => {
    if (!link.can_follow) return null;
    const el = h('p', { class: 'hint inh', role: 'status' });
    items.set(key, { line: el, write });
    paint(key);
    summary();
    return el;
  };
  /** A pessoa mexeu no ajuste: ele passa a ser só desta aplicação. */
  const own = key => {
    if (!following.delete(key)) return;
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
    active: link.can_follow,
    asked: () => (link.can_follow ? { pipeline_follow: Object.fromEntries([...items.keys()].map(k => [k, following.has(k)])) } : {}),
    bar: () => h('div', { class: 'row' }, total, all),
  };
}

export { inheritance, settingName, settingValue };
