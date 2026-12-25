/* Abas Variáveis e Bancos vinculados. */
import { act, api } from '../../core/api.js';
import { h } from '../../core/dom.js';
import { engineName } from '../../core/format.js';
import { render } from '../../core/router.js';
import { can } from '../../core/state.js';
import { dataTable } from '../../core/table.js';
import { ask, btn, drawer, empty, field, item, menu, menuBtn, sel } from '../../core/ui.js';
import { checkRefs, moveToVault, usableVaults, varsTable } from '../vault-picker.js';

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
    {},
    h(
      'div',
      { class: 'dt-bar' },
      h('p', { class: 'hint m0 grow' }, 'Chegam ao container como variáveis de ambiente. Segredos aparecem mascarados.'),
      can('dev') &&
        menuBtn(
          'Ações',
          can('admin') && item('eye', 'Mostrar segredos', reveal),
          writable.length > 0 && local.length > 0 && item('key', 'Mover para o cofre', () => moveToVault(a, writable, local, render)),
          rows.some(r => r.vault) && item('check', 'Testar segredos do cofre', () => checkRefs(a)),
        ),
    ),
    table.node,
    can('dev') && h('div', { class: 'row mt4' }, btn('Salvar', save, 'pri'), btn('Adicionar variável', table.add, '', { icon: 'plus' })),
    can('admin') &&
      !vaults.length &&
      h(
        'p',
        { class: 'hint mt4' },
        'Quer guardar os segredos fora do painel? ',
        h('a', { href: '#/vaults' }, 'Conecte ou instale um cofre'),
        '.',
      ),
  );
  return { node };
}

async function tabDbs(a) {
  const [linked, all] = await Promise.all([api('GET', `/api/apps/${a.id}/databases`), api('GET', '/api/databases')]);
  const free = all.filter(d => !linked.some(l => l.id === d.id));
  const link = () => {
    const pick = sel(free.map(d => [d.id, `${d.name} (${engineName(d.engine)})`]));
    drawer(
      'Vincular banco',
      'A aplicação recebe o endereço de conexão em uma variável. A senha não aparece na tela.',
      h('div', {}, field('Banco', pick), h('p', { class: 'hint mt3' }, 'Reinicie a aplicação depois para ela enxergar a variável.')),
      {
        okLabel: 'Vincular',
        onOk: async () => {
          if (
            !(await act(
              () => api('POST', `/api/apps/${a.id}/databases`, { database_id: Number(pick.value) }),
              'Vinculado. Reinicie a aplicação',
            ))
          )
            return false;
          render();
        },
      },
    );
  };
  const unlink = async l => {
    if (!(await ask(`Desvincular ${l.name}? A aplicação perde a variável ${l.env_name} no próximo deploy.`, { ok: 'Desvincular' }))) return;
    if (await act(() => api('DELETE', `/api/apps/${a.id}/databases/${l.id}`), 'Desvinculado')) render();
  };
  const action = cls =>
    can('dev') && (free.length ? btn('Vincular banco', link, cls) : h('a', { class: 'btn ' + cls, href: '#/databases' }, 'Criar um banco'));
  return {
    node: dataTable({
      key: 'app-dbs:' + a.id,
      title: 'Bancos vinculados',
      rows: linked,
      actions: action('sm'),
      columns: [
        { name: 'Banco', cell: l => [h('b', {}, l.name), h('div', { class: 'hint' }, engineName(l.engine))] },
        { name: 'Variável', cls: 'mono', cell: l => l.env_name },
        {
          name: '',
          cls: 'act',
          cell: l =>
            can('dev') &&
            menu(
              'Ações de ' + l.name,
              item('unlink', 'Desvincular', () => unlink(l), { danger: true }),
            ),
        },
      ],
      none: empty('Nenhum banco vinculado', 'Ao vincular, a aplicação recebe o endereço de conexão sozinha.', action('pri')),
    }),
  };
}

export { tabDbs, tabEnv };
