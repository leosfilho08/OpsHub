/* Bancos de dados gerenciados. */
import { act, api } from '../core/api.js';
import { h } from '../core/dom.js';
import { bytes } from '../core/format.js';
import { render } from '../core/router.js';
import { can } from '../core/state.js';
import { ask, badge, empty, field, head, modal, toast } from '../core/ui.js';

const ENGINES = { postgres: 'PostgreSQL', mysql: 'MySQL', mariadb: 'MariaDB', mongo: 'MongoDB', redis: 'Redis' };

async function viewDatabases() {
  const [dbs, apps] = await Promise.all([api('GET', '/api/databases'), api('GET', '/api/apps')]);
  const create = async () => {
    const locs = can('admin') ? (await act(() => api('GET', '/api/storage'))) || [] : [];
    const n = h('input', { placeholder: 'loja-db' }),
      e = h(
        'select',
        {},
        Object.entries(ENGINES).map(([k, t]) => h('option', { value: k }, t)),
      );
    const st = h(
      'select',
      {},
      h('option', { value: '' }, 'Volume do Docker (disco do sistema)'),
      locs.map(l =>
        h('option', { value: l.id, disabled: !l.ok }, `${l.name} — ${l.path} (${bytes(l.free)} livres${l.ok ? '' : ' · indisponível'})`),
      ),
    );
    modal(
      'Novo banco de dados',
      h(
        'div',
        {},
        field('Nome', n),
        field('Motor', e),
        can('admin') && field('Onde guardar os dados', st),
        can('admin') &&
          !locs.length &&
          h(
            'p',
            { class: 'hint' },
            'Para guardar em outro disco, cadastre antes um local em ',
            h('a', { href: '#/catalog/storage' }, 'Catálogo → Armazenamento'),
            '.',
          ),
        h(
          'p',
          { class: 'muted' },
          'O banco roda em um container com senha gerada. Só é acessível pela rede interna do painel e por 127.0.0.1. Quer outro banco? Veja o ',
          h('a', { href: '#/catalog' }, 'Catálogo'),
          '.',
        ),
      ),
      async () => {
        const r = await act(
          () => api('POST', '/api/databases', { name: n.value, engine: e.value, storage_id: st.value ? +st.value : null }),
          'Banco criado',
        );
        if (!r) return false;
        render();
      },
      'Criar',
    );
  };
  const removeDb = d => {
    const del = h('input', { type: 'checkbox' });
    modal(
      'Remover ' + d.name,
      h(
        'div',
        {},
        h('p', {}, 'O container é removido. Por padrão, os dados continuam guardados.'),
        d.data_path && h('label', { class: 'opt' }, del, h('span', {}, `Apagar também os dados em ${d.data_path} (não tem volta)`)),
      ),
      async () => {
        const r = await act(() => api('DELETE', `/api/databases/${d.id}${del.checked ? '?delete_data=1' : ''}`), 'Banco removido');
        if (!r) return false;
        render();
      },
      'Remover',
    );
  };
  const logs = async d => {
    const r = await act(() => api('GET', `/api/databases/${d.id}/logs`));
    if (r) modal('Logs de ' + d.name, h('pre', { class: 'log' }, r.logs || '(vazio)'));
  };
  const reveal = async d => {
    if (!(await ask('Mostrar a senha? Fica registrado na auditoria.'))) return;
    const r = await act(() => api('POST', `/api/databases/${d.id}/reveal`));
    if (r)
      modal(
        'Conexão de ' + d.name,
        h(
          'div',
          {},
          h('label', {}, 'Dentro do Docker (aplicações do painel)'),
          h('pre', { class: 'log' }, r.url_internal),
          h('label', {}, 'Da sua máquina (DBeaver, psql…)'),
          h('pre', { class: 'log' }, r.url_local),
          h(
            'div',
            { class: 'kv', style: 'margin-top:10px' },
            h('div', {}, 'Usuário'),
            h('div', { class: 'mono' }, r.user),
            h('div', {}, 'Senha'),
            h('div', { class: 'mono' }, r.password),
            h('div', {}, 'Banco'),
            h('div', { class: 'mono' }, r.database),
          ),
        ),
      );
  };
  const edit = async d => {
    const det = await act(() => api('GET', '/api/databases/' + d.id));
    if (!det) return;
    const mem = h('input', { type: 'number', min: 32, value: det.limits.memory_mb || '', placeholder: 'sem limite' }),
      cpu = h('input', { type: 'number', step: '0.1', min: 0.1, value: det.limits.cpus || '', placeholder: 'sem limite' }),
      rst = h(
        'select',
        {},
        ['no', 'on-failure', 'unless-stopped', 'always'].map(x => h('option', { selected: x === det.limits.restart }, x)),
      );
    modal(
      'Editar ' + d.name,
      h(
        'div',
        {},
        h(
          'p',
          { class: 'muted' },
          'Ajusta o container sem tocar nos dados. Para trocar nome ou motor, crie outro banco e restaure um backup nele.',
        ),
        field('Memória máxima (MB)', mem),
        field('CPUs máximas', cpu),
        field('Reiniciar automaticamente', rst),
      ),
      async () => {
        const r = await act(
          () => api('PUT', '/api/databases/' + d.id, { memory_mb: mem.value, cpus: cpu.value, restart: rst.value }),
          'Banco atualizado',
        );
        if (!r) return false;
        render();
      },
    );
  };
  const linkTo = d => {
    const free = apps.filter(a => !d.links.find(l => l.id === a.id));
    const sel = h(
        'select',
        {},
        free.map(a => h('option', { value: a.id }, a.name)),
      ),
      env = h('input', { value: d.env_name });
    modal(
      'Vincular ' + d.name + ' a uma aplicação',
      h(
        'div',
        {},
        h(
          'div',
          { class: 'card', style: 'margin-bottom:8px' },
          h('b', {}, 'Como funciona'),
          h(
            'ol',
            { style: 'margin:6px 0 0;padding-left:18px' },
            h('li', {}, 'O painel guarda a senha do banco (nunca aparece na tela).'),
            h('li', {}, 'Ao vincular, a aplicação recebe a variável abaixo com a URL interna de conexão.'),
            h('li', {}, 'Reinicie a aplicação para ela enxergar a variável.'),
          ),
        ),
        field('Aplicação', sel),
        field('Nome da variável', env),
      ),
      async () => {
        if (!sel.value) {
          toast('Nenhuma aplicação disponível', true);
          return false;
        }
        const r = await act(
          () => api('POST', `/api/apps/${sel.value}/databases`, { database_id: d.id, env_name: env.value }),
          'Vinculado. Reinicie a aplicação para aplicar.',
        );
        if (!r) return false;
        render();
      },
      'Vincular',
    );
  };
  const node = h(
    'div',
    {},
    head(
      'Bancos de dados',
      'Instâncias gerenciadas, vínculos e backups',
      can('dev') && h('button', { class: 'btn pri', onclick: create }, '+ Novo banco'),
    ),
    dbs.length
      ? h(
          'div',
          { class: 'grid g3' },
          dbs.map(d => {
            const up = d.status === 'running';
            return h(
              'div',
              { class: 'card' },
              h(
                'div',
                { class: 'row' },
                h('span', { class: 'dot ' + (up ? 'ok' : 'bad') }),
                h('b', {}, d.name),
                badge(
                  up ? 'success' : 'failed',
                  up
                    ? 'rodando'
                    : d.status === 'exited'
                      ? 'parado'
                      : d.status === 'absent' || d.status === 'error'
                        ? 'sem container'
                        : d.status,
                ),
                h('span', { class: 'badge right' }, ENGINES[d.engine]),
              ),
              h(
                'div',
                { class: 'kv', style: 'margin:10px 0' },
                h('div', {}, 'Host interno'),
                h('div', { class: 'mono' }, d.host + ':' + d.inner_port),
                h('div', {}, 'Porta local'),
                h(
                  'div',
                  { class: 'mono' },
                  d.port ? (d.exposed ? '0.0.0.0:' : '127.0.0.1:') + d.port + (d.exposed ? ' (aberta para a rede)' : '') : '—',
                ),
                h('div', {}, 'Conexão'),
                h('div', { class: 'mono' }, d.url_masked),
                h('div', {}, 'Dados'),
                h(
                  'div',
                  { class: 'mono', style: 'font-size:12px;word-break:break-all' },
                  d.storage ? `${d.storage.name} · ${d.data_path}` : 'volume do Docker',
                ),
                h('div', {}, 'Aplicações'),
                h(
                  'div',
                  {},
                  d.links.length
                    ? d.links.map(l =>
                        h(
                          'span',
                          { style: 'margin-right:8px' },
                          h('a', { href: '#/apps/' + l.id }, l.name),
                          can('dev') &&
                            h(
                              'a',
                              {
                                href: '#',
                                title: 'desvincular',
                                onclick: async e => {
                                  e.preventDefault();
                                  if (await act(() => api('DELETE', `/api/apps/${l.id}/databases/${d.id}`), 'Desvinculado')) render();
                                },
                              },
                              '✕',
                            ),
                        ),
                      )
                    : '—',
                ),
              ),
              h(
                'div',
                { class: 'row' },
                can('dev') &&
                  (up
                    ? [
                        h(
                          'button',
                          {
                            class: 'btn sm',
                            onclick: async () => {
                              if (await act(() => api('POST', `/api/databases/${d.id}/action`, { action: 'stop' }), 'Banco parado'))
                                render();
                            },
                          },
                          'Parar',
                        ),
                        h(
                          'button',
                          {
                            class: 'btn sm',
                            onclick: async () => {
                              if (await act(() => api('POST', `/api/databases/${d.id}/action`, { action: 'restart' }), 'Reiniciado'))
                                render();
                            },
                          },
                          'Reiniciar',
                        ),
                      ]
                    : h(
                        'button',
                        {
                          class: 'btn sm pri',
                          onclick: async () => {
                            if (await act(() => api('POST', `/api/databases/${d.id}/action`, { action: 'start' }), 'Banco iniciado'))
                              render();
                          },
                        },
                        'Iniciar',
                      )),
                can('dev') && h('button', { class: 'btn sm', onclick: () => linkTo(d) }, 'Vincular a app'),
                can('dev') && h('button', { class: 'btn sm', onclick: () => logs(d) }, 'Logs'),
                can('admin') && h('button', { class: 'btn sm', onclick: () => edit(d) }, 'Editar'),
                can('admin') && h('button', { class: 'btn sm', onclick: () => reveal(d) }, 'Ver senha'),
              ),
              h(
                'div',
                { class: 'row', style: 'margin-top:8px' },
                can('dev') &&
                  h(
                    'button',
                    {
                      class: 'btn sm',
                      onclick: () => act(() => api('POST', `/api/databases/${d.id}/backup`), 'Backup criado (veja o menu Backups)'),
                    },
                    'Backup agora',
                  ),
                h('a', { class: 'btn sm', href: '#/backups' }, 'Backups'),
                can('admin') && h('button', { class: 'btn sm dan right', onclick: () => removeDb(d) }, 'Remover'),
              ),
            );
          }),
        )
      : empty('Nenhum banco ainda. Clique em "+ Novo banco".'),
  );
  return { node, poll: true, every: 15000 };
}

export { viewDatabases };
