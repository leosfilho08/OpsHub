/* O que dá para fazer com um banco: criar, vincular, ver a conexão, trocar a senha, parar e remover. */
import { act, api } from '../../core/api';
import { h } from '../../core/dom';
import { named } from '../../core/form';
import { bytes, ENGINES } from '../../core/format';
import { render } from '../../core/router';
import { can } from '../../core/state';
import { ask, chk, copy, divider, drawer, field, iconBtn, item, menu, modal, sel, toast } from '../../core/ui';
import { editLimits } from '../container-limits';
import { importFile } from './import';
import { goBackInTime } from './minute';

const path = (d, more = '') => `/api/databases/${d.id}${more}`;

const then = async (call, msg) => {
  if (await act(call, msg)) render();
};
const power = (d, action, msg) => then(() => api('POST', path(d, '/action'), { action }), msg);

async function createDb() {
  const [places, versions] = await Promise.all([
    can('admin') ? act(() => api('GET', '/api/storage')).then(r => r || []) : [],
    act(() => api('GET', '/api/databases/versions')).then(r => r || {}),
  ]);
  const name = h('input', { placeholder: 'loja-db', autocomplete: 'off' }),
    engine = sel(Object.entries(ENGINES), 'postgres'),
    version = h('select', {}),
    place = h(
      'select',
      {},
      h('option', { value: '' }, 'Volume do Docker (disco do sistema)'),
      places.map(l =>
        h('option', { value: l.id, disabled: !l.ok }, `${l.name}, ${l.path} (${l.ok ? bytes(l.free) + ' livres' : 'indisponível'})`),
      ),
    );
  const oldCpu = h(
    'p',
    { class: 'hint mt2', role: 'status' },
    'O processador deste servidor não tem AVX, que o MongoDB exige da versão 5 em diante. A 4.4 liga normalmente, mas não recebe mais correções do fabricante. Em uma máquina virtual, usar o tipo de processador «host» costuma liberar o AVX.',
  );
  const listVersions = () => {
    oldCpu.hidden = engine.value !== 'mongo' || (versions.mongo || []).includes('7');
    version.replaceChildren(...(versions[engine.value] || []).map((v, i) => h('option', { value: v }, i ? v : `${v} (sugerida)`)));
  };
  engine.addEventListener('change', listVersions);
  listVersions();
  named({ name, version });
  drawer(
    'Novo banco de dados',
    'Roda em um container com senha gerada, na rede interna do painel e em 127.0.0.1.',
    h(
      'div',
      {},
      field('Nome', name),
      field('Motor', engine),
      oldCpu,
      field('Versão', version, '', 'Vai trazer dados de outro servidor? Escolha a mesma versão de lá, ou uma mais nova.'),
      can('admin') && field('Onde guardar os dados', place),
      can('admin') &&
        !places.length &&
        h(
          'p',
          { class: 'hint mt2' },
          'Para usar outro disco, cadastre antes um local em ',
          h('a', { href: '#/storage' }, 'Armazenamento'),
          '.',
        ),
      h('p', { class: 'hint mt4' }, 'Precisa de outro motor? Procure no ', h('a', { href: '#/catalog' }, 'Catálogo'), '.'),
    ),
    {
      okLabel: 'Criar banco',
      onOk: async () => {
        const body = { name: name.value, engine: engine.value, version: version.value, storage_id: place.value ? +place.value : null };
        if (!(await act(() => api('POST', '/api/databases', body), 'Banco criado'))) return false;
        render();
      },
    },
  );
}

function removeDb(d) {
  const wipe = h('input', { type: 'checkbox' });
  modal(
    `Remover ${d.name}?`,
    h(
      'div',
      {},
      h('p', {}, 'O container é removido. Por padrão, os dados continuam guardados.'),
      d.links.length > 0 && h('p', {}, 'Param de funcionar: ', h('b', {}, d.links.map(l => l.name).join(', ')), '.'),
      d.data_path && h('label', { class: 'opt' }, wipe, h('span', {}, `Apagar também os dados em ${d.data_path} (não tem volta)`)),
    ),
    async () => {
      if (!(await act(() => api('DELETE', path(d, wipe.checked ? '?delete_data=1' : '')), 'Banco removido'))) return false;
      if (location.hash.startsWith('#/databases/')) location.hash = '#/databases';
      else render();
    },
    'Remover',
  );
}

async function showLogs(d) {
  const r = await act(() => api('GET', path(d, '/logs')));
  if (r) modal('Logs de ' + d.name, h('pre', { class: 'log' }, r.logs || '(vazio)'), null, null, 'wide');
}

async function reveal(d) {
  if (!(await ask('Mostrar a senha? Fica registrado na auditoria.'))) return;
  const r = await act(() => api('POST', path(d, '/reveal')));
  if (!r) return;
  const line = (label, value) => [
    h('div', {}, label),
    h(
      'div',
      { class: 'row nw' },
      h('span', { class: 'mono grow wrap' }, value),
      iconBtn('copy', 'Copiar ' + label.toLowerCase(), () => copy(value)),
    ),
  ];
  drawer(
    'Conexão de ' + d.name,
    'A senha aparece só agora. Não envie por mensagem.',
    h(
      'div',
      { class: 'kv' },
      line('Usuário', r.user),
      line('Senha', r.password),
      line('Banco', r.database),
      line('Das aplicações', r.url_internal),
      line('Da sua máquina', r.url_local),
    ),
  );
}

/** Cria outra senha no banco e nas aplicações vinculadas */
function changePassword(d) {
  const names = d.links.map(l => l.name).join(', '),
    [row, restart] = chk('Reiniciar as aplicações vinculadas agora', true);
  modal(
    `Trocar a senha de ${d.name}?`,
    h(
      'div',
      {},
      h('p', {}, 'O painel cria uma senha nova. O banco reinicia e fica alguns segundos sem responder.'),
      d.links.length
        ? [h('p', {}, 'Recebem a senha nova quando reiniciam: ', h('b', {}, names), '.'), row]
        : h('p', { class: 'muted' }, 'Nenhuma aplicação está vinculada a este banco.'),
      h('p', { class: 'hint mt3' }, 'Quem usa a senha copiada à mão, como outro programa ou outro servidor, precisa receber a nova.'),
    ),
    async () => {
      const r = await act(() => api('POST', path(d, '/password'), { restart: restart.checked }));
      if (!r) return false;
      if (r.failed.length) toast('Senha trocada, mas não reiniciou: ' + r.failed.join('; '), true);
      else toast(r.restarted.length ? 'Senha trocada e aplicações reiniciadas' : 'Senha trocada');
      render();
    },
    'Trocar a senha',
  );
}

/** Só para o banco que nunca ligou: recria o container na versão que este servidor roda. */
async function changeVersion(d) {
  const v = d.trouble.switch_to;
  if (
    await ask(
      `Recriar ${d.name} na versão ${v}? O nome, a senha e as aplicações vinculadas continuam iguais. Se já houver dados gravados, nada é trocado.`,
      { ok: `Usar a versão ${v}` },
    )
  )
    then(() => api('POST', path(d, '/version'), { version: v }), 'Banco recriado. Confira a situação em instantes');
}

async function limits(d) {
  const x = await act(() => api('GET', path(d)));
  if (x) editLimits({ name: d.name, note: 'Ajusta o container sem tocar nos dados.', limits: x.limits, url: path(d), onDone: render });
}

function linkTo(d, apps) {
  const app = sel(
      apps.filter(a => !d.links.some(l => l.id === a.id)).map(a => [a.id, a.name]),
      '',
    ),
    env = h('input', { class: 'mono' });
  const suggest = () => {
    env.value = apps.find(a => a.id === Number(app.value))?.db_env?.[d.engine] || d.env_name;
  };
  app.addEventListener('change', suggest);
  suggest();
  named({ env_name: env });
  drawer(
    `Vincular ${d.name} a uma aplicação`,
    'A aplicação recebe o endereço de conexão em uma variável. A senha não aparece na tela.',
    h(
      'div',
      {},
      field('Aplicação', app),
      field('Nome da variável', env),
      h('p', { class: 'hint mt3' }, 'Reinicie a aplicação depois para ela enxergar a variável.'),
    ),
    {
      okLabel: 'Vincular',
      onOk: async () => {
        const body = { database_id: d.id, env_name: env.value };
        if (!(await act(() => api('POST', `/api/apps/${app.value}/databases`, body), 'Vinculado. Reinicie a aplicação'))) return false;
        render();
      },
    },
  );
}

async function unlink(d, l) {
  if (
    await ask(`Desvincular ${d.name} de ${l.name}? A aplicação perde a variável de conexão na próxima publicação.`, { ok: 'Desvincular' })
  )
    then(() => api('DELETE', `/api/apps/${l.id}/databases/${d.id}`), 'Desvinculado');
}

/** `as`: como o menu aparece; na lista são os três pontos e, na página do banco, o botão Ações. */
function dbMenu(d, apps, as?) {
  const up = d.status === 'running',
    on = up || d.status === 'restarting',
    dev = can('dev'),
    admin = can('admin');
  return (as || menu)(
    as ? 'Ações' : 'Ações de ' + d.name,
    admin && item('key', 'Ver conexão e senha', () => reveal(d)),
    admin && up && item('refresh', 'Trocar a senha', () => changePassword(d)),
    dev && apps.some(a => !d.links.some(l => l.id === a.id)) && item('link', 'Vincular a uma aplicação', () => linkTo(d, apps)),
    dev && item('logs', 'Ver logs', () => showLogs(d)),
    admin && item('settings', 'Limites', () => limits(d)),
    divider(),
    dev && item('download', 'Fazer backup agora', () => act(() => api('POST', path(d, '/backup')), 'Backup criado. Está em Backups')),
    item('history', 'Ver backups', null, { href: '#/backups' }),
    admin && up && item('upload', 'Importar um arquivo', () => importFile(d)),
    dev && d.pitr && item('undo', 'Voltar no tempo', () => goBackInTime(d)),
    dev && divider(),
    dev && !on && item('play', 'Iniciar', () => power(d, 'start', 'Banco iniciado')),
    dev && on && item('refresh', 'Reiniciar', () => power(d, 'restart', 'Reiniciado')),
    dev &&
      on &&
      item(
        'stop',
        'Parar',
        async () => (await ask(`Parar ${d.name}? As aplicações vinculadas ficam sem o banco.`)) && power(d, 'stop', 'Banco parado'),
        { danger: true },
      ),
    dev && d.links.length > 0 && d.links.map(l => item('unlink', 'Desvincular de ' + l.name, () => unlink(d, l), { danger: true })),
    admin && item('trash', 'Remover banco', () => removeDb(d), { danger: true }),
  );
}

export { changePassword, changeVersion, createDb, dbMenu, limits, linkTo, path, power, reveal, showLogs };
