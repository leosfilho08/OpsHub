/* Abas Variáveis e Bancos vinculados. */
import { act, api } from '../../core/api.js';
import { h } from '../../core/dom.js';
import { render } from '../../core/router.js';
import { can } from '../../core/state.js';
import { ask, badge, btn, empty } from '../../core/ui.js';
import { checkRefsButton, moveToVault, usableVaults, varsTable } from '../vault-picker.js';

async function tabEnv(a) {
  const [rows, vaults] = await Promise.all([api('GET', `/api/apps/${a.id}/env`), usableVaults(a)]);
  const table = varsTable(rows, { vaults }),
    writable = vaults.filter(v => v.can_write),
    local = rows.filter(r => !r.vault && r.value);
  const save = async () => {
    if (!(await act(() => api('PUT', `/api/apps/${a.id}/env`, table.changes()), 'Variáveis salvas'))) return;
    table.saved();
    if (a.current && (await ask('Reiniciar agora para aplicar?'))) await act(() => api('POST', `/api/apps/${a.id}/restart`), 'Reiniciado');
    render();
  };
  const reveal = async () => {
    if (!(await ask('Mostrar os valores secretos? Isso fica registrado na auditoria.'))) return;
    const r = await act(() => api('GET', `/api/apps/${a.id}/env?reveal=1`));
    if (r) table.load(r);
  };
  const node = h(
    'div',
    { class: 'card' },
    h(
      'p',
      { class: 'muted' },
      'As variáveis chegam ao container como variáveis de ambiente. Valores secretos aparecem mascarados. Depois de salvar, clique em Reiniciar para aplicar sem novo build.',
    ),
    table.node,
    can('dev') &&
      h(
        'div',
        { class: 'row', style: 'margin-top:12px' },
        h('button', { class: 'btn', onclick: table.add }, '+ Variável'),
        btn('Salvar', save, 'pri'),
        writable.length > 0 &&
          local.length > 0 &&
          h('button', { class: 'btn', onclick: () => moveToVault(a, writable, local, render) }, 'Mover para o cofre'),
        rows.some(r => r.vault) && checkRefsButton(a),
        can('admin') && h('button', { class: 'btn right', onclick: reveal }, 'Revelar segredos'),
      ),
    can('admin') &&
      !vaults.length &&
      h(
        'p',
        { class: 'hint', style: 'margin:12px 0 0' },
        'Quer guardar os segredos fora do painel? ',
        h('a', { href: '#/vaults' }, 'Conecte ou instale um cofre'),
        '.',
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
