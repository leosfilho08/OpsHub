/* Abas Variáveis e Bancos vinculados. */
import { act, api } from '../../core/api';
import { saveSeen } from '../../core/conflict';
import { h } from '../../core/dom';
import { codeField } from '../../core/editor';
import { ago, count, engineName } from '../../core/format';
import { render } from '../../core/router';
import { can } from '../../core/state';
import { dataTable } from '../../core/table';
import { ask, btn, drawer, empty, field, item, menu, menuBtn, sel, toast } from '../../core/ui';
import { actionName } from '../audit-names';
import { parseEnv } from './env-file';
import { checkRefs, moveToVault, usableVaults, varsTable } from '../vault-picker';

/** Cola um arquivo .env inteiro. Nada é gravado aqui: as linhas entram na tabela para conferir e salvar. */
function pasteFile(table) {
  const file = codeField({ label: 'Conteúdo do arquivo .env', lang: 'shell', height: 260, hint: 'DATABASE_URL=postgres://…\nDEBUG=false' });
  drawer('Colar um arquivo .env', 'As variáveis com o mesmo nome trocam de valor. As outras continuam como estão.', file.node, {
    okLabel: 'Pôr na tabela',
    onOk: () => {
      const { vars, skipped } = parseEnv(file.read());
      if (!vars.length) return (toast('Não achei nenhuma linha no formato NOME=valor', true), false);
      const { added, changed } = table.merge(vars);
      const said = [
        added && count(added, 'nova', 'novas'),
        changed && count(changed, 'trocada', 'trocadas'),
        skipped && count(skipped, 'linha ignorada', 'linhas ignoradas'),
      ];
      toast(`${said.filter(Boolean).join(', ') || 'Tudo já estava igual'}. Confira e salve`);
    },
  });
}

async function showHistory(a) {
  const rows = await act(() => api('GET', `/api/apps/${a.id}/env/history`));
  if (!rows) return;
  drawer(
    'Histórico das variáveis',
    'Quem mudou o quê. Os valores não ficam guardados.',
    rows.length
      ? h(
          'ul',
          { class: 'plain-list' },
          rows.map(r =>
            h(
              'li',
              { class: 'mb3' },
              h('div', {}, h('b', {}, r.user), ` ${ago(r.at)}`),
              h('div', { class: 'hint wrap' }, [actionName(r.action), r.about].filter(Boolean).join(' '), r.detail && `: ${r.detail}`),
            ),
          ),
        )
      : empty('Nenhuma mudança registrada'),
  );
}

async function tabEnv(a) {
  const [rows, vaults] = await Promise.all([api('GET', `/api/apps/${a.id}/env`), usableVaults(a)]);
  const table = varsTable(rows, { vaults }),
    writable = vaults.filter(v => v.can_write),
    local = rows.filter(r => !r.vault && r.value);
  const save = async () => {
    if (!(await saveSeen('PUT', `/api/apps/${a.id}/env`, table.changes(), 'Variáveis salvas'))) return;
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
          item('copy', 'Colar um arquivo .env', () => pasteFile(table)),
          item('clock', 'Ver o histórico', () => showHistory(a)),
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
    if (!(await ask(`Desvincular ${l.name}? A aplicação perde a variável ${l.env_name} na próxima publicação.`, { ok: 'Desvincular' })))
      return;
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
