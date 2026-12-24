/* Peças comuns às abas do Ansible: rascunho da tela, campos e barra de salvar. */
import { act, api } from '../../core/api.js';
import { fill, h } from '../../core/dom.js';
import { render } from '../../core/router.js';
import { badge, btn } from '../../core/ui.js';

export const AS = {
  tab: 'resumo',
  draft: {},
  inv: null,
  secrets: {},
  job: null,
  find: null,
  jobOffset: 0,
  jobLog: '',
  apply: { tags: [], limit: [], playbook: 'site', mode: 'check', version: '', restore_db: false, confirm: false },
};

export const TABS = [
  ['resumo', 'Resumo'],
  ['config', 'Configuração'],
  ['servidores', 'Servidores'],
  ['segredos', 'Segredos'],
  ['executar', 'Executar'],
  ['versoes', 'Versões'],
];

export const LV = { error: ['failed', 'erro'], warn: ['warning', 'atenção'], info: ['info', 'dica'] };

export const same = (a, b) => JSON.stringify(a) === JSON.stringify(b);

export const cur = (cfg, k) => (k in AS.draft ? AS.draft[k] : cfg.values[k]);

export const dirty = () => Object.keys(AS.draft).length > 0 || AS.inv !== null;

export function findingsBox(list) {
  if (!list) return null;
  if (!list.length) return h('div', { class: 'card okbox' }, '✓ Nenhum problema encontrado na configuração.');
  return h(
    'div',
    { class: 'card finds' },
    list.map(f =>
      h(
        'div',
        { class: 'check' },
        badge(LV[f.level] ? LV[f.level][0] : 'info', LV[f.level] ? LV[f.level][1] : f.level),
        h('div', {}, f.msg),
      ),
    ),
  );
}

let vt = null;

export function revalidate(cfg, box) {
  clearTimeout(vt);
  vt = setTimeout(async () => {
    try {
      const r = await api('POST', '/api/ansible/config/validate', { values: AS.draft, ...(AS.inv ? { inventory: AS.inv } : {}) });
      AS.find = r.findings;
      fill(box, findingsBox(r.findings));
    } catch (e) {
      fill(box, h('div', { class: 'card warnbox' }, e.message));
    }
  }, 450);
}

export function control(cfg, f, onchange) {
  const dis = !cfg.can_edit,
    v = cur(cfg, f.key),
    id = 'af-' + f.key;
  const set = x => {
    if (same(x, cfg.values[f.key])) delete AS.draft[f.key];
    else AS.draft[f.key] = x;
    onchange();
  };
  let el;
  if (f.type === 'bool') {
    const i = h('input', { type: 'checkbox', id, checked: !!v, disabled: dis, onchange: () => set(i.checked) });
    el = h('label', { class: 'switch' }, i, h('span', { class: 'sw' }), h('span', {}, f.label));
    return wrap(cfg, f, el, true);
  }
  if (f.type === 'choice') {
    el = h(
      'select',
      { id, disabled: dis, onchange: () => set(el.value) },
      f.choices.map(([k, l]) => h('option', { value: k, selected: k === v }, l)),
    );
  } else if (f.type === 'list') {
    el = h('textarea', {
      id,
      rows: Math.min(6, Math.max(2, (v || []).length + 1)),
      disabled: dis,
      class: 'mono',
      placeholder: 'um por linha',
      oninput: () =>
        set(
          el.value
            .split('\n')
            .map(x => x.trim())
            .filter(Boolean),
        ),
    });
    el.value = (v || []).join('\n');
  } else if (f.type === 'int') {
    el = h('input', {
      id,
      type: 'number',
      min: f.min,
      max: f.max,
      value: v,
      disabled: dis,
      oninput: () => set(el.value === '' ? '' : Number(el.value)),
    });
  } else {
    el = h('input', {
      id,
      value: v,
      disabled: dis,
      placeholder: f.placeholder || '',
      class: f.type === 'cidr' ? 'mono' : '',
      autocomplete: 'off',
      spellcheck: 'false',
      oninput: () => set(el.value.trim()),
    });
  }
  return wrap(cfg, f, el);
}

export function wrap(cfg, f, el, isBool) {
  const mod = f.key in AS.draft,
    savedCustom = cfg.customized.includes(f.key);
  return h(
    'div',
    { class: 'afield' + (f.danger ? ' danger' : '') + (mod ? ' mod' : ''), 'data-k': f.key },
    !isBool &&
      h(
        'label',
        { for: 'af-' + f.key },
        f.label,
        f.required && h('b', { style: 'color:var(--bad,#d33)' }, ' *'),
        mod && h('span', { class: 'chip' }, 'alterado'),
        !mod && savedCustom && h('span', { class: 'chip c2' }, 'personalizado'),
      ),
    isBool && mod && h('span', { class: 'chip', style: 'float:right' }, 'alterado'),
    el,
    f.help && h('div', { class: 'hint' }, f.help),
    (mod || savedCustom) &&
      cfg.can_edit &&
      h(
        'a',
        {
          href: '#',
          class: 'reset',
          onclick: e => {
            e.preventDefault();
            AS.draft[f.key] = f.default;
            if (same(f.default, cfg.values[f.key])) delete AS.draft[f.key];
            render();
          },
        },
        'voltar ao padrão',
      ),
  );
}

export function tabsBar() {
  return h(
    'div',
    { class: 'seg atabs', role: 'tablist' },
    TABS.map(([k, l]) =>
      h(
        'button',
        {
          class: AS.tab === k ? 'on' : '',
          role: 'tab',
          'aria-selected': String(AS.tab === k),
          onclick: () => {
            AS.tab = k;
            location.hash = '#/ansible/' + k;
          },
        },
        l,
        k === 'config' && dirty() && h('i', { class: 'dot' }),
      ),
    ),
  );
}

export function saveBar(cfg) {
  if (!dirty() || !cfg.can_edit) return null;
  const note = h('input', { placeholder: 'Descreva a mudança (opcional)', maxlength: 120, 'aria-label': 'Descrição da mudança' });
  return h(
    'div',
    { class: 'savebar' },
    h('span', {}, `${Object.keys(AS.draft).length} variável(is)` + (AS.inv ? ' + servidores' : '') + ' alterada(s) e ainda não salvas'),
    note,
    btn('Descartar', () => {
      AS.draft = {};
      AS.inv = null;
      render();
    }),
    btn(
      'Salvar',
      async () => {
        const r = await act(
          () => api('PUT', '/api/ansible/config', { values: AS.draft, note: note.value, ...(AS.inv ? { inventory: AS.inv } : {}) }),
          'Configuração salva (versão registrada)',
        );
        if (r) {
          AS.draft = {};
          AS.inv = null;
          render();
        }
      },
      'pri',
    ),
  );
}
