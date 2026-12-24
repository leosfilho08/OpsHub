/* Abas Variáveis e Bancos vinculados. */
import { act, api } from '../../core/api.js';
import { h } from '../../core/dom.js';
import { render } from '../../core/router.js';
import { can } from '../../core/state.js';
import { ask, badge, empty } from '../../core/ui.js';

async function tabEnv(a) {
  const rows = await api('GET', `/api/apps/${a.id}/env`),
    body = h('tbody'),
    dels = [];
  const addRow = (k, v, secret) => {
    const kk = h('input', { value: k || '', placeholder: 'NOME', readOnly: !!k, class: 'mono' }),
      vv = h('input', { value: v || '', placeholder: 'valor', class: 'mono' }),
      sc = h('input', { type: 'checkbox', checked: secret !== false, style: 'width:auto', title: 'segredo (mascarado)' });
    const tr = h(
      'tr',
      {},
      h('td', {}, kk),
      h('td', {}, vv),
      h('td', {}, sc),
      h(
        'td',
        {},
        can('dev') &&
          h(
            'button',
            {
              class: 'btn sm dan',
              onclick: () => {
                if (k) dels.push(k);
                tr.remove();
              },
            },
            'remover',
          ),
      ),
    );
    tr._g = () => ({ key: kk.value.trim(), value: vv.value, secret: sc.checked });
    body.append(tr);
  };
  rows.forEach(r => addRow(r.key, r.value, r.secret));
  const node = h(
    'div',
    { class: 'card' },
    h(
      'p',
      { class: 'muted' },
      'As variáveis chegam ao container como variáveis de ambiente. Valores secretos aparecem mascarados. Depois de salvar, clique em Reiniciar para aplicar sem novo build.',
    ),
    h(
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
    can('dev') &&
      h(
        'div',
        { class: 'row', style: 'margin-top:12px' },
        h('button', { class: 'btn', onclick: () => addRow('', '', true) }, '+ Variável'),
        h(
          'button',
          {
            class: 'btn pri',
            onclick: async () => {
              const set = [...body.children].map(t => t._g()).filter(x => x.key);
              const ok = await act(() => api('PUT', `/api/apps/${a.id}/env`, { set, delete: dels }), 'Variáveis salvas');
              if (ok) {
                dels.length = 0;
                if (a.current && (await ask('Reiniciar agora para aplicar?')))
                  act(() => api('POST', `/api/apps/${a.id}/restart`), 'Reiniciado');
              }
            },
          },
          'Salvar',
        ),
        can('admin') &&
          h(
            'button',
            {
              class: 'btn right',
              onclick: async () => {
                if (!(await ask('Mostrar os valores secretos? Isso fica registrado na auditoria.'))) return;
                const r = await act(() => api('GET', `/api/apps/${a.id}/env?reveal=1`));
                if (r) {
                  body.replaceChildren();
                  r.forEach(x => addRow(x.key, x.value, x.secret));
                }
              },
            },
            'Revelar segredos',
          ),
      ),
  );
  return { node };
}

async function tabDbs(a) {
  const [linked, all] = await Promise.all([api('GET', `/api/apps/${a.id}/databases`), api('GET', '/api/databases')]);
  const free = all.filter(d => !linked.find(l => l.id === d.id)),
    sel = h(
      'select',
      { 'aria-label': 'Banco para vincular' },
      free.map(d => h('option', { value: d.id }, `${d.name} (${d.engine})`)),
    );
  const node = h(
    'div',
    { class: 'card' },
    h(
      'p',
      { class: 'muted' },
      'Ao vincular, a URL de conexão é injetada na aplicação (DATABASE_URL ou REDIS_URL) usando a rede interna; a senha nunca aparece na tela. Reinicie a aplicação para aplicar.',
    ),
    linked.length
      ? h(
          'table',
          {},
          h(
            'tbody',
            {},
            linked.map(l =>
              h(
                'tr',
                {},
                h('td', {}, h('b', {}, l.name)),
                h('td', {}, badge('skipped', l.engine)),
                h('td', { class: 'mono' }, l.env_name),
                h(
                  'td',
                  {},
                  can('dev') &&
                    h(
                      'button',
                      {
                        class: 'btn sm dan',
                        onclick: () => act(() => api('DELETE', `/api/apps/${a.id}/databases/${l.id}`), 'Desvinculado').then(render),
                      },
                      'desvincular',
                    ),
                ),
              ),
            ),
          ),
        )
      : empty('Nenhum banco vinculado.'),
    can('dev') &&
      h(
        'div',
        { class: 'row', style: 'margin-top:12px' },
        free.length
          ? [
              h('div', { style: 'min-width:260px' }, sel),
              h(
                'button',
                {
                  class: 'btn pri',
                  onclick: () =>
                    act(() => api('POST', `/api/apps/${a.id}/databases`, { database_id: Number(sel.value) }), 'Banco vinculado').then(
                      render,
                    ),
                },
                'Vincular',
              ),
            ]
          : h('span', { class: 'muted' }, 'Crie um banco em "Bancos de dados" para vincular.'),
      ),
  );
  return { node };
}

export { tabDbs, tabEnv };
