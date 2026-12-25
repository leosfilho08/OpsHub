/* Busca de segredos nos cofres externos (só nomes, nunca valores) e a tabela de variáveis que sabe usá-los. */
import { icon } from '../core/icons.js';
import { act, api } from '../core/api.js';
import { fill, h } from '../core/dom.js';
import { can, staff } from '../core/state.js';
import { badge, btn, empty, field, modal, sel } from '../core/ui.js';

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
const usableVaults = async app => {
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
      if (my === seq) fill(list, h('p', { class: 'muted' }, e.message));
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
    removed = [];
  const add = (key = '', value = '', secret = true) => {
    const name = h('input', { value: key, placeholder: 'NOME', readOnly: !!key, class: 'mono', 'aria-label': 'Nome da variável' }),
      val = h('input', { value, placeholder: 'valor', class: 'mono', 'aria-label': `Valor de ${key || 'nova variável'}` }),
      sec = h('input', { type: 'checkbox', checked: secret !== false, class: 'w-auto', title: 'segredo (mascarado)' }),
      where = h('div', { class: 'hint ref' });
    const show = () => fill(where, isRef(val.value) && [badge('success', 'no cofre'), ' ', refLabel(val.value)]);
    val.oninput = show;
    show();
    const tr = h(
      'tr',
      {},
      h('td', {}, name),
      h('td', {}, h('div', { class: 'grow' }, val, where)),
      h('td', {}, sec),
      h(
        'td',
        {},
        editable &&
          h(
            'div',
            { class: 'row nw' },
            vaults.length > 0 &&
              h(
                'button',
                {
                  class: 'btn sm',
                  onclick: () =>
                    pickSecret(vaults, ref => {
                      val.value = ref;
                      sec.checked = true;
                      show();
                    }),
                },
                'cofre…',
              ),
            h(
              'button',
              {
                class: 'btn sm dan',
                onclick: () => {
                  if (key) removed.push(key);
                  tr.remove();
                },
              },
              'remover',
            ),
          ),
      ),
    );
    tr.read = () => ({ key: name.value.trim(), value: val.value, secret: sec.checked });
    body.append(tr);
  };
  const current = () => [...body.children].map(tr => tr.read()).filter(r => r.key);
  const load = list => {
    body.replaceChildren();
    list.forEach(r => add(r.key, r.value, r.secret));
  };
  load(rows);
  return {
    add: () => add(),
    load,
    rows: current,
    changes: () => ({ set: current(), delete: removed.filter(k => !current().some(r => r.key === k)) }),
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
          ['Nome', 'Valor', 'Secreto', ''].map(x => h('th', {}, x)),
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

/* Botão que testa se cada referência da aplicação ainda abre. */
const checkRefsButton = app =>
  btn('Testar segredos do cofre', async () => {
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
              { class: 'row', style: 'padding:6px 0' },
              badge(x.ok ? 'success' : 'failed', x.ok ? 'ok' : 'falhou'),
              h('b', { class: 'mono' }, x.key),
              h('span', { class: 'muted' }, x.message),
            ),
          ),
        ),
      );
  });

export { checkRefsButton, isRef, moveToVault, usableVaults, varsTable };
