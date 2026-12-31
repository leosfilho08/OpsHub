/* Peças comuns às abas do Ansible: rascunho da tela, campos e barra de salvar. */
import { asError } from '../../core/errors';
import { act, api } from '../../core/api';
import { fill, h } from '../../core/dom';
import { count } from '../../core/format';
import { go, render } from '../../core/router';
import { alertBox, btn, mark } from '../../core/ui';
import { keepsDraft } from '../../core/unsaved';

export const AS: Record<string, any> = {
  tab: 'resumo',
  draft: {},
  inv: null,
  secrets: {},
  job: null,
  find: null,
  jobOffset: 0,
  jobLog: '',
  apply: { repo: null, tags: [], limit: [], groups: {}, playbook: 'site', mode: 'check', version: '', restore_db: false, confirm: false },
};

export const TABS = [
  ['resumo', 'Situação'],
  ['executar', 'Executar'],
  ['repositorios', 'Playbooks'],
  ['config', 'Configuração'],
];

/** Endereços das abas que viraram parte de outra: [aba, bloco dentro dela]. */
export const OLD_TABS = {
  modelos: ['executar'],
  servidores: ['config', 'servidores'],
  segredos: ['config', 'segredos'],
  versoes: ['config', 'versoes'],
};

/** Vai para o log desta execução na aba Executar. */
export function openJob(id) {
  Object.assign(AS, { job: id, jobOffset: 0, jobLog: '', follow: true });
  if (location.hash === '#/ansible/executar') render();
  else go('#/ansible/executar');
}

export const same = (a, b) => JSON.stringify(a) === JSON.stringify(b);

export const cur = (cfg, k) => (k in AS.draft ? AS.draft[k] : cfg.values[k]);

export const dirty = () => Object.keys(AS.draft).length > 0 || AS.inv !== null;
keepsDraft(dirty);

const FIND = { error: 'bad', warn: 'warn', info: 'info' };

/** `fix(f)`: o botão que resolve cada item, quando a lista não está na própria tela em que se resolve. */
export function findingsBox(list, fix?) {
  if (!list) return null;
  if (!list.length) return alertBox('ok', 'Nenhum problema encontrado na configuração.');
  return h(
    'div',
    { class: 'finds' },
    list.map(f => h('div', { class: 'check row nw between' }, mark(FIND[f.level] || 'info', f.msg), fix && f.key && fix(f))),
  );
}

let vt: number | undefined;

export function revalidate(_cfg, box) {
  clearTimeout(vt);
  if (AS.inv && AS.inv.some(s => !s.name || !s.host)) return fill(box, alertBox('info', 'Preencha o nome e o endereço de cada servidor'));
  vt = setTimeout(async () => {
    try {
      const r = await api('POST', '/api/ansible/config/validate', { values: AS.draft, ...(AS.inv ? { inventory: AS.inv } : {}) });
      AS.find = r.findings;
      fill(box, findingsBox(r.findings));
    } catch (e) {
      fill(box, alertBox('warn', 'Não deu para conferir agora', asError(e).message));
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

export function wrap(cfg, f, el, isBool?) {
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
        f.required && h('b', { class: 't-bad', title: 'obrigatório' }, ' *'),
        mod && h('span', { class: 'chip' }, 'alterado'),
        !mod && savedCustom && h('span', { class: 'chip c2' }, 'personalizado'),
      ),
    el,
    isBool && mod && h('span', { class: 'chip' }, 'alterado'),
    f.help && h('div', { class: 'hint' }, f.help),
    (mod || savedCustom) &&
      cfg.can_edit &&
      h(
        'button',
        {
          type: 'button',
          class: 'linkish reset',
          onclick: () => {
            AS.draft[f.key] = f.default;
            if (same(f.default, cfg.values[f.key])) delete AS.draft[f.key];
            render();
          },
        },
        'voltar ao padrão',
      ),
  );
}

export function saveBar(cfg) {
  if (!dirty() || !cfg.can_edit) return null;
  const note = h('input', { placeholder: 'Descreva a mudança (opcional)', maxlength: 120, 'aria-label': 'Descrição da mudança' });
  return h(
    'div',
    { class: 'savebar' },
    h(
      'span',
      {},
      [Object.keys(AS.draft).length > 0 && count(Object.keys(AS.draft).length, 'campo', 'campos'), AS.inv && 'a lista de servidores']
        .filter(Boolean)
        .join(' e ') + ' com mudança ainda não salva',
    ),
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
