/* Catálogo: serviços instalados. */
import { act, api } from '../../core/api.js';
import { h } from '../../core/dom.js';
import { render } from '../../core/router.js';
import { can } from '../../core/state.js';
import { ask, badge, empty, modal } from '../../core/ui.js';

export async function tabInstalled() {
  const list = await api('GET', '/api/services');
  const act2 = (s, a, msg) => async () => {
    if (await act(() => api('POST', `/api/services/${s.id}/action`, { action: a }), msg)) render();
  };
  const reveal = async s => {
    if (!(await ask('Mostrar as variáveis (inclui senhas)? Fica registrado na auditoria.'))) return;
    const r = await act(() => api('POST', `/api/services/${s.id}/reveal`, {}));
    if (r)
      modal(
        'Variáveis de ' + s.name,
        h(
          'div',
          { class: 'kv' },
          Object.entries(r.env)
            .map(([k, v]) => [h('div', {}, k), h('div', { class: 'mono' }, v)])
            .flat(),
        ),
      );
  };
  const logs = async s => {
    const r = await act(() => api('GET', `/api/services/${s.id}/logs`));
    if (r) modal('Logs de ' + s.name, h('pre', { class: 'log' }, r.logs || '(vazio)'));
  };
  const remove = s => {
    const del = h('input', { type: 'checkbox' });
    modal(
      'Remover ' + s.name,
      h(
        'div',
        {},
        h('p', {}, 'O container é removido. Por padrão, os dados continuam no disco.'),
        s.data_base && h('label', { class: 'opt' }, del, h('span', {}, `Apagar também os dados em ${s.data_base} (não tem volta)`)),
      ),
      async () => {
        const r = await act(() => api('DELETE', `/api/services/${s.id}${del.checked ? '?delete_data=1' : ''}`), 'Removido');
        if (!r) return false;
        render();
      },
      'Remover',
    );
  };
  return list.length
    ? h(
        'div',
        { class: 'card' },
        h(
          'table',
          {},
          h(
            'thead',
            {},
            h(
              'tr',
              {},
              ['Serviço', 'Estado', 'Acesso', 'Dados', ''].map(x => h('th', {}, x)),
            ),
          ),
          h(
            'tbody',
            {},
            list.map(s =>
              h(
                'tr',
                {},
                h(
                  'td',
                  {},
                  h('b', {}, s.name),
                  h('div', { class: 'muted mono', style: 'font-size:12px' }, s.image),
                  s.is_db && badge('info', 'banco'),
                ),
                h(
                  'td',
                  {},
                  badge(
                    s.status === 'running' ? 'success' : s.status === 'error' ? 'failed' : 'skipped',
                    s.status === 'running' ? 'rodando' : s.status === 'error' ? 'erro' : s.status === 'absent' ? 'sem container' : 'parado',
                  ),
                ),
                h(
                  'td',
                  { class: 'mono', style: 'font-size:12px' },
                  s.ports.length
                    ? s.ports.map(p => `${s.expose ? '0.0.0.0' : '127.0.0.1'}:${p.host_port}→${p.container_port}`).join(' ')
                    : '—',
                ),
                h('td', { class: 'muted', style: 'font-size:12px' }, s.storage ? `${s.storage.name} · ${s.data_base}` : 'volume do Docker'),
                h(
                  'td',
                  {},
                  can('admin') &&
                    h(
                      'div',
                      { class: 'row', style: 'flex-wrap:wrap;gap:4px' },
                      s.status === 'running'
                        ? [
                            h('button', { class: 'btn sm', onclick: act2(s, 'stop', 'Parado') }, 'Parar'),
                            h('button', { class: 'btn sm', onclick: act2(s, 'restart', 'Reiniciado') }, 'Reiniciar'),
                          ]
                        : h('button', { class: 'btn sm pri', onclick: act2(s, 'start', 'Iniciado') }, 'Iniciar'),
                      h('button', { class: 'btn sm', onclick: () => logs(s) }, 'Logs'),
                      h('button', { class: 'btn sm', onclick: () => reveal(s) }, 'Variáveis'),
                      h('button', { class: 'btn sm dan', onclick: () => remove(s) }, 'Remover'),
                    ),
                ),
              ),
            ),
          ),
        ),
        h(
          'p',
          { class: 'hint', style: 'margin-top:10px' },
          'Bancos PostgreSQL, MySQL e Redis oficiais ficam em "Bancos de dados" (com backup e vínculo).',
        ),
      )
    : empty('Nada instalado pelo catálogo ainda.');
}
