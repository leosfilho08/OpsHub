/* A página de um banco: uso, conexão, aplicações, tabelas e consulta. */
import { act, api } from '../../core/api';
import { h } from '../../core/dom';
import { ago, bytes, ENGINES } from '../../core/format';
import { render } from '../../core/router';
import { can } from '../../core/state';
import { alertBox, badge, btn, crumbs, empty, head, kpis, kv, menuBtn, section, tabsNav } from '../../core/ui';
import { changePassword, changeVersion, dbMenu, limits, linkTo, path, power, reveal, showLogs } from './actions';
import { queryTab, tablesTab, word } from './data';
import { importFile } from './import';

const STATE = { running: 'no ar', exited: 'parado', restarting: 'não inicia', absent: 'sem container', error: 'sem container' };

const memory = mb => bytes(mb * 1048576);

function usage(d) {
  const u = d.usage,
    limit = d.limits.memory_mb;
  if (!u) return null;
  return kpis('Uso do banco', [
    [d.engine === 'redis' ? 'Dados na memória' : 'Dados no disco', bytes(u.bytes)],
    u.memory_mb != null && [
      'Memória',
      memory(u.memory_mb),
      limit && `de ${memory(limit)}`,
      limit && u.memory_mb > limit * 0.9 ? 'warn' : '',
    ],
    u.cpu != null && ['Processador', u.cpu.toFixed(1).replace('.', ',') + '%', 'de um núcleo'],
    [
      'Conexões',
      String(u.connections),
      u.max_connections && `até ${u.max_connections}`,
      u.connections > u.max_connections * 0.8 ? 'warn' : '',
    ],
  ]);
}

/** Por que o banco não fica no ar, o que fazer e os botões para isso. */
function trouble(d) {
  const t = d.trouble;
  return h(
    'div',
    {},
    alertBox(
      'bad',
      `O banco não inicia: ${t.title[0].toLowerCase()}${t.title.slice(1)}`,
      t.cause,
      t.switch_to && can('admin') && btn(`Usar a versão ${t.switch_to}`, () => changeVersion(d), 'pri'),
      can('dev') &&
        btn('Tentar de novo', () =>
          power(d, d.status === 'restarting' ? 'restart' : 'start', 'Banco ligado de novo. Confira a situação em instantes'),
        ),
      can('dev') && btn('Ver logs', () => showLogs(d)),
    ),
    h('h2', { class: 'mt4' }, 'O que fazer'),
    h(
      'ol',
      {},
      t.fix.map(x => h('li', {}, x)),
    ),
    t.evidence && [h('p', { class: 'hint mt3' }, 'O que o banco disse:'), h('pre', { class: 'log' }, t.evidence)],
  );
}

function summary(d, apps) {
  const admin = can('admin'),
    free = apps.filter(a => !d.links.some(l => l.id === a.id));
  const backup = async () => {
    if (await act(() => api('POST', path(d, '/backup')), 'Backup criado')) render();
  };
  return h(
    'div',
    {},
    usage(d),
    h(
      'div',
      { class: 'sections mt6' },
      section(
        'Conexão',
        'As aplicações vinculadas recebem o endereço e a senha sozinhas.',
        kv({
          Endereço: h('span', { class: 'mono wrap' }, `${d.host}:${d.inner_port}`),
          'Neste servidor': d.port ? h('span', { class: 'mono' }, `${d.exposed ? '0.0.0.0' : '127.0.0.1'}:${d.port}`) : 'não abre porta',
          'Onde ficam os dados': d.storage ? [d.storage.name, h('div', { class: 'hint mono wrap' }, d.data_path)] : 'volume do Docker',
        }),
        admin &&
          h(
            'div',
            { class: 'row mt4' },
            btn('Ver usuário e senha', () => reveal(d), '', { icon: 'key' }),
            d.status === 'running' && btn('Trocar a senha', () => changePassword(d)),
          ),
      ),
      section(
        'Aplicações',
        'Quem usa este banco.',
        d.links.length
          ? d.links.map(l =>
              h('p', {}, h('a', { href: '#/apps/' + l.id }, h('b', {}, l.name)), h('span', { class: 'hint mono' }, ' ' + l.env_name)),
            )
          : h('p', { class: 'muted' }, 'Nenhuma aplicação vinculada.'),
        can('dev') &&
          free.length > 0 &&
          h(
            'div',
            { class: 'mt4' },
            btn('Vincular a uma aplicação', () => linkTo(d, apps), '', { icon: 'link' }),
          ),
      ),
      section(
        'Cópias de segurança',
        'Backups feitos pelo painel e arquivos de outro servidor.',
        h(
          'p',
          {},
          d.last_backup_at ? `A última foi feita ${ago(d.last_backup_at)}. ` : 'Nenhuma ainda. ',
          d.backup_every_h ? `Repete a cada ${d.backup_every_h} h.` : 'O backup agendado está desligado.',
        ),
        h(
          'div',
          { class: 'row mt4' },
          can('dev') && d.status === 'running' && btn('Fazer backup agora', backup, '', { icon: 'download' }),
          admin && d.status === 'running' && btn('Importar um arquivo', () => importFile(d), '', { icon: 'upload' }),
          h('a', { class: 'btn', href: '#/backups' }, 'Ver backups'),
        ),
      ),
      admin &&
        section(
          'Limites',
          'Quanto o container do banco pode usar.',
          h('p', {}, d.limits.memory_mb ? `Memória: ${memory(d.limits.memory_mb)}.` : 'Memória sem limite.'),
          h(
            'div',
            { class: 'mt4' },
            btn('Mudar os limites', () => limits(d)),
          ),
        ),
    ),
  );
}

async function viewDatabase(id, tab) {
  const [d, apps] = await Promise.all([api('GET', `/api/databases/${encodeURIComponent(id)}/page`), api('GET', '/api/apps')]),
    base = '#/databases/' + d.id,
    many = word(d)[2],
    tabs = [
      [base, 'Resumo'],
      [base + '/tabelas', many[0].toUpperCase() + many.slice(1), d.usage && (d.usage.total ?? d.usage.tables.length)],
      can('admin') && [base + '/consulta', 'Consulta'],
    ].filter(Boolean),
    current = (tabs.find(t => t[0] === `${base}/${tab}`) || tabs[0])[0];
  const closed = () =>
    d.trouble
      ? alertBox('bad', 'O banco não inicia', d.trouble.cause, h('a', { class: 'btn', href: base }, 'Ver o que fazer'))
      : d.problem
        ? alertBox('bad', 'O banco não respondeu', d.problem, btn('Tentar de novo', render))
        : empty('O banco está parado', 'Inicie o banco para ver o que há nele.');
  const body = current === base ? summary(d, apps) : !d.usage ? closed() : current.endsWith('/tabelas') ? tablesTab(d) : queryTab(d);
  return {
    node: h(
      'div',
      {},
      crumbs(['#/databases', 'Bancos de dados'], [null, d.name]),
      head(
        [d.name, ' ', badge(d.status === 'running' ? 'success' : 'failed', STATE[d.status] || d.status)],
        [ENGINES[d.engine], d.usage && d.usage.version].filter(Boolean).join(' '),
        dbMenu(d, apps, menuBtn),
      ),
      tabsNav('Seções do banco', tabs, current),
      current === base && d.trouble && trouble(d),
      current === base && d.problem && closed(),
      body,
    ),
    poll: current === base,
    every: 15000,
  };
}

export { STATE, viewDatabase };
