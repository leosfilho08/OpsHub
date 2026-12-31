/* Busca de segredos nos cofres externos (só nomes, nunca valores) e a tabela de variáveis que sabe usá-los. */
import { asError } from '../core/errors';
import { icon } from '../core/icons';
import { act, api } from '../core/api';
import { fill, h } from '../core/dom';
import { can, staff } from '../core/state';
import { badge, empty, field, iconBtn, mark, modal, sel } from '../core/ui';
import { edited } from '../core/unsaved';
import { parseEnv } from './app/env-file';

const isRef = v => String(v || '').startsWith('cofre://');

const decode = t => {
  try {
    return decodeURIComponent(t);
  } catch {
    return t;
  }
};

// "cofre://equipe/Banco#senha" vira "equipe › Banco › senha"
const refLabel = v => {
  const m = /^cofre:\/\/([^/]+)\/([^#]+)(?:#(.*))?$/.exec(v);
  return m ? [m[1], decode(m[2]), m[3] && decode(m[3])].filter(Boolean).join(' › ') : v;
};

// Cofres que esta pessoa pode usar nesta aplicação (sem aplicação: num grupo de variáveis comuns)
const usableVaults = async (app?) => {
  if (!staff('dev')) return [];
  const all = await api('GET', '/api/vaults').catch(() => []);
  return all.filter(v => !app || !v.app_ids.length || v.app_ids.includes(app.id) || v.app_ids.includes(app.preview_of));
};

/* Janela em dois passos: cofre e item, depois o campo. Chama onPick(referência). */
function pickSecret(vaults, onPick) {
  const vault = sel(
    vaults.map(v => [v.id, `${v.name} (${v.kind_label})`]),
    vaults[0].id,
  );
  const search = h('input', { type: 'search', placeholder: 'nome do item' });
  const list = h('div', { class: 'picklist', 'aria-live': 'polite' });
  let seq = 0,
    timer;
  const option = (label, hint, onclick) =>
    h('button', { type: 'button', class: 'pick', onclick }, h('b', {}, label), hint && h('span', { class: 'hint' }, hint));
  const load = async () => {
    const my = ++seq;
    fill(list, h('p', { class: 'muted' }, 'Abrindo o cofre…'));
    try {
      const items = await api('GET', `/api/vaults/${vault.value}/items?q=${encodeURIComponent(search.value.trim())}`);
      if (my !== seq) return;
      fill(list, items.length ? items.map(i => option(i.name, i.group, () => fields(i))) : empty('Nenhum item com esse nome.'));
    } catch (e) {
      if (my === seq) fill(list, h('p', { class: 'muted' }, asError(e).message));
    }
  };
  const fields = async item => {
    const my = ++seq;
    const found = await act(() => api('GET', `/api/vaults/${vault.value}/fields?item=${encodeURIComponent(item.ref)}`));
    if (!found || my !== seq) return;
    fill(
      list,
      h('button', { type: 'button', class: 'btn sm', onclick: load }, icon('back'), 'Itens'),
      h('p', {}, 'Qual campo de ', h('b', {}, item.name), '?'),
      found.length
        ? found.map(f =>
            option(f.name, '', () => {
              onPick(f.ref);
              close();
            }),
          )
        : empty('Este item não tem campos preenchidos.'),
    );
  };
  vault.onchange = load;
  search.oninput = () => {
    clearTimeout(timer);
    timer = setTimeout(load, 300);
  };
  const close = modal(
    'Buscar no cofre',
    h(
      'div',
      {},
      h('div', { class: 'form' }, field('Cofre', vault), field('Buscar', search)),
      list,
      h(
        'p',
        { class: 'hint' },
        'O painel mostra só os nomes. A variável guarda o caminho até o segredo, e o valor é lido na hora de publicar.',
      ),
    ),
  );
  load();
}

/* Tabela editável de variáveis, usada pela aplicação e pelos grupos.
   Devolve {node, add, changes(), rows()}; `changes` é o corpo que a API espera. */
function varsTable(rows, { vaults = [], editable = can('dev') } = {}) {
  const body = h('tbody'),
    removed: string[] = [],
    base = new Map<string, any>(); // o que veio do servidor: só vai de volta o que a pessoa mudou
  const add = (key = '', value = '', secret = true, named = key) => {
    const name = h('input', { value: named, placeholder: 'NOME', readOnly: !!key, class: 'mono', 'aria-label': 'Nome da variável' }),
      val = h('input', { value, placeholder: 'valor', class: 'mono', 'aria-label': `Valor de ${named || 'nova variável'}` }),
      sec = h('input', {
        type: 'checkbox',
        checked: secret !== false,
        class: 'w-auto',
        'aria-label': `${named || 'Nova variável'} é segredo`,
        title: 'Segredo: aparece mascarado',
      }),
      where = h('div', { class: 'hint ref' });
    const show = () => fill(where, isRef(val.value) && [badge('success', 'no cofre'), ' ', refLabel(val.value)]);
    val.oninput = show;
    show();
    // colar várias linhas no nome é colar um arquivo .env
    name.addEventListener('paste', e => {
      const text = e.clipboardData!.getData('text'),
        { vars } = parseEnv(text);
      if (!/\n|=/.test(text) || !vars.length) return;
      e.preventDefault();
      if (!name.value) tr.remove();
      merge(vars);
    });
    const tr: any = h(
      'tr',
      {},
      h('td', {}, name),
      h('td', {}, h('div', { class: 'grow' }, val, where)),
      h('td', {}, sec),
      h(
        'td',
        { class: 'act' },
        editable &&
          h(
            'div',
            { class: 'row nw end' },
            vaults.length > 0 &&
              iconBtn('key', 'Usar um segredo do cofre', () =>
                pickSecret(vaults, ref => {
                  val.value = ref;
                  sec.checked = true;
                  edited(body);
                  show();
                }),
              ),
            iconBtn('trash', `Remover ${named || 'esta variável'}`, () => {
              if (key) (removed.push(key), edited(body));
              tr.remove();
            }),
          ),
      ),
    );
    tr.write = value => {
      val.value = value;
      show();
    };
    tr.read = () => ({ key: name.value.trim(), value: val.value, secret: sec.checked });
    body.append(tr);
  };
  const current = () => [...body.children].map((tr: any) => tr.read()).filter(r => r.key);
  // valores que chegam de um arquivo: troca os que já existem e acrescenta os novos
  const SECRET = /PASS|SECRET|TOKEN|KEY|CREDENTIAL|PRIVATE|SENHA|_UR[LI]$|DSN/i;
  const merge = vars => {
    const rows = new Map([...body.children].map((tr: any) => [tr.read().key, tr]));
    let added = 0,
      changed = 0;
    for (const { key, value } of vars) {
      const tr: any = rows.get(key);
      if (!tr) (add('', value, SECRET.test(key), key), added++);
      else if (tr.read().value !== value) (tr.write(value), changed++);
    }
    if (added || changed) edited(body);
    return { added, changed };
  };
  const load = list => {
    base.clear();
    list.forEach(r => base.set(r.key, r));
    body.replaceChildren();
    list.forEach(r => add(r.key, r.value, r.secret));
  };
  load(rows);
  return {
    add: () => add(),
    merge,
    load,
    rows: current,
    changes: () => {
      const rows = current(),
        set = rows.filter(r => {
          const was = base.get(r.key);
          return !was || was.value !== r.value || !!was.secret !== r.secret;
        }),
        gone = removed.filter(k => !rows.some(r => r.key === k));
      // `seen` diz ao servidor o que esta tela leu: se outra pessoa mudou a mesma variável, ele não grava por cima
      return { set, delete: gone, seen: Object.fromEntries([...set.map(r => r.key), ...gone].map(k => [k, base.get(k)?.at ?? null])) };
    },
    saved: () => (removed.length = 0),
    node: h(
      'table',
      {},
      h(
        'thead',
        {},
        h(
          'tr',
          {},
          ['Nome', 'Valor', 'Secreto', ''].map(x => h('th', {}, x || h('span', { class: 'sr-only' }, 'Ações'))),
        ),
      ),
      body,
    ),
  };
}

/* Escolhe quais variáveis guardadas no painel vão para um cofre. */
function moveToVault(app, vaults, rows, onDone) {
  const to = sel(
    vaults.map(v => [v.id, `${v.name} (${v.kind_label})`]),
    vaults[0].id,
  );
  const boxes = rows.map(r => [r.key, h('input', { type: 'checkbox', checked: r.secret, class: 'w-auto' })]);
  modal(
    'Mover para o cofre',
    h(
      'div',
      {},
      h('p', { class: 'muted' }, 'O valor é gravado no cofre, conferido e apagado do painel. No lugar fica só o caminho até ele.'),
      field('Cofre', to),
      h(
        'div',
        { class: 'mt3' },
        boxes.map(([k, i]) => h('label', { class: 'opt' }, i, h('span', { class: 'mono' }, k))),
      ),
    ),
    async () => {
      const keys = boxes.filter(([, i]) => i.checked).map(([k]) => k);
      if (
        !(await act(
          () => api('POST', `/api/apps/${app.id}/vault/move`, { vault_id: Number(to.value), keys }),
          'Variáveis movidas para o cofre',
        ))
      )
        return false;
      onDone();
    },
    'Mover',
  );
}

/* Testa se cada referência da aplicação ainda abre. */
async function checkRefs(app) {
  const r = await act(() => api('GET', `/api/apps/${app.id}/vault/check`));
  if (r)
    modal(
      'Segredos no cofre',
      h(
        'div',
        {},
        r.map(x =>
          h(
            'div',
            { class: 'check' },
            mark(x.ok ? 'ok' : 'bad'),
            h('div', {}, h('b', { class: 'mono' }, x.key), h('div', { class: 'hint' }, x.message)),
          ),
        ),
      ),
      null,
    );
}

export { checkRefs, isRef, moveToVault, usableVaults, varsTable };
