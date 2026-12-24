/* Backups de bancos, volumes e do painel. */
import { act, api, download } from '../core/api.js';
import { h } from '../core/dom.js';
import { ago, bytes, when } from '../core/format.js';
import { render } from '../core/router.js';
import { can } from '../core/state.js';
import { ask, badge, empty, field, head, modal } from '../core/ui.js';
import { rebuildCard } from './backups-rebuild.js';

async function viewBackups() {
  const [r, rb] = await Promise.all([
      api('GET', '/api/backups'),
      can('admin') ? api('GET', '/api/rebuild').catch(e => ({ running: false, missing: [], steps: [], error: e.message })) : null,
    ]),
    o = r.overview,
    items = r.items;
  const policy = (d, title = `Política de backup — ${d.name}`, url = `/api/databases/${d.id}/backup-policy`) => {
    const e = h('input', { type: 'number', value: d.every_h, min: 0, max: 720 }),
      k = h('input', { type: 'number', value: d.keep, min: 1, max: 90 });
    modal(
      title,
      h(
        'div',
        {},
        field('Fazer backup a cada (horas, 0 = desligado)', e),
        field('Quantos backups manter', k),
        h(
          'p',
          { class: 'muted' },
          'Os backups mais antigos além do limite são apagados. Backups feitos antes de deploy e antes de restaurar nunca são apagados automaticamente.',
        ),
      ),
      async () => {
        if (!(await act(() => api('PUT', url, { every_h: Number(e.value), keep: Number(k.value) }), 'Política salva'))) return false;
        render();
      },
      'Salvar',
    );
  };
  const restore = b => {
    const c = h('input', { placeholder: b.ref_name });
    modal(
      'Restaurar backup',
      h(
        'div',
        {},
        h(
          'p',
          {},
          'Os dados atuais de ',
          h('b', {}, b.ref_name),
          ' serão substituídos pelo conteúdo de ',
          h('span', { class: 'mono' }, b.file),
          ' (',
          when(b.created_at),
          ').',
        ),
        h(
          'p',
          { class: 'muted' },
          'Antes de restaurar, o painel salva o estado atual em um backup de segurança, para você poder desfazer.',
        ),
        field(`Digite "${b.ref_name}" para confirmar`, c),
      ),
      async () => {
        const x = await act(() => api('POST', `/api/backups/${b.id}/restore`, { confirm: c.value }), 'Restaurado');
        if (!x) return false;
        render();
      },
      'Restaurar',
    );
  };
  const TRG = {
    manual: 'manual',
    schedule: 'agendado',
    'pre-deploy': 'antes do deploy',
    'pre-rollback': 'antes do rollback',
    'pre-restore': 'antes de restaurar',
  };
  const row = b =>
    h(
      'tr',
      {},
      h('td', {}, when(b.created_at)),
      h(
        'td',
        {},
        h('b', {}, b.ref_name),
        ' ',
        badge('skipped', b.kind === 'database' ? 'banco' : b.kind === 'volume' ? 'volume' : b.kind === 'service' ? 'cofre' : 'painel'),
      ),
      h(
        'td',
        {},
        badge(b.trigger === 'manual' ? 'skipped' : 'warning', TRG[b.trigger] || b.trigger),
        b.status === 'ok' && b.note.startsWith('antes ') ? h('div', { class: 'muted' }, b.note) : '',
      ),
      h(
        'td',
        {},
        b.status === 'ok' ? bytes(b.size) : badge('failed', 'falhou'),
        b.status !== 'ok' && b.note ? h('div', { class: 'muted' }, b.note.slice(0, 80)) : '',
      ),
      h(
        'td',
        {},
        can('admin') &&
          b.status === 'ok' &&
          b.exists && [
            b.kind !== 'panel' && h('button', { class: 'btn sm', onclick: () => restore(b) }, 'Restaurar'),
            ' ',
            h('button', { class: 'btn sm', onclick: () => download(`/api/backups/${b.id}/download`, b.file) }, 'Baixar'),
            ' ',
            h(
              'button',
              {
                class: 'btn sm dan',
                onclick: async () =>
                  (await ask('Apagar este backup?')) && act(() => api('DELETE', '/api/backups/' + b.id), 'Apagado').then(render),
              },
              'Apagar',
            ),
          ],
      ),
    );
  const node = h(
    'div',
    {},
    head('Backups', `Bancos, volumes das aplicações e o próprio painel · ${bytes(o.total_bytes)} em disco`),
    rebuildCard(rb),
    h(
      'div',
      { class: 'card', style: 'margin-bottom:14px' },
      h('h2', {}, 'Bancos de dados'),
      o.databases.length
        ? h(
            'table',
            {},
            h(
              'thead',
              {},
              h(
                'tr',
                {},
                ['Banco', 'Agenda', 'Último backup', 'Guardados', ''].map(x => h('th', {}, x)),
              ),
            ),
            h(
              'tbody',
              {},
              o.databases.map(d =>
                h(
                  'tr',
                  {},
                  h('td', {}, h('b', {}, d.name), ' ', badge('skipped', d.engine)),
                  h('td', {}, d.every_h ? `a cada ${d.every_h} h · manter ${d.keep}` : badge('warning', 'desligada')),
                  h('td', {}, d.last ? ago(d.last.created_at) : badge('warning', 'nunca')),
                  h('td', {}, d.count),
                  h(
                    'td',
                    {},
                    can('dev') && [
                      h(
                        'button',
                        {
                          class: 'btn sm',
                          onclick: () => act(() => api('POST', `/api/databases/${d.id}/backup`), 'Backup criado').then(render),
                        },
                        'Backup agora',
                      ),
                      ' ',
                      h('button', { class: 'btn sm', onclick: () => policy(d) }, 'Agenda'),
                    ],
                  ),
                ),
              ),
            ),
          )
        : empty('Nenhum banco criado.'),
    ),
    h(
      'div',
      { class: 'grid g2', style: 'margin-bottom:14px' },
      h(
        'div',
        { class: 'card' },
        h('h2', {}, 'Volumes das aplicações'),
        o.apps.some(a => a.volumes.length)
          ? h(
              'table',
              {},
              h(
                'tbody',
                {},
                o.apps
                  .filter(a => a.volumes.length)
                  .map(a =>
                    h(
                      'tr',
                      {},
                      h('td', {}, h('a', { href: `#/apps/${a.id}/config` }, a.name)),
                      h('td', { class: 'muted' }, a.volumes.map(v => v.path).join(', ')),
                      h(
                        'td',
                        {},
                        can('dev') &&
                          h(
                            'button',
                            {
                              class: 'btn sm',
                              onclick: () => act(() => api('POST', `/api/apps/${a.id}/backup-volumes`), 'Volumes salvos').then(render),
                            },
                            'Backup agora',
                          ),
                      ),
                    ),
                  ),
              ),
            )
          : empty('Nenhuma aplicação usa volumes. Defina em Aplicação → Configuração.'),
        h(
          'p',
          { class: 'muted', style: 'margin-top:8px' },
          o.volumes.every_h
            ? `Cópia automática a cada ${o.volumes.every_h} h, guardando ${o.volumes.keep} de cada volume. Durante a cópia, quem usa o volume fica parado por alguns instantes. `
            : 'A cópia automática dos volumes está desligada. ',
          'Aplicações com "backup antes do deploy" também salvam bancos vinculados e volumes antes de cada publicação.',
        ),
        can('admin') &&
          h(
            'button',
            { class: 'btn sm', onclick: () => policy(o.volumes, 'Política de backup dos volumes', '/api/backups/volumes/policy') },
            'Agenda dos volumes',
          ),
      ),
      h(
        'div',
        { class: 'card' },
        h('h2', {}, 'Banco do próprio painel'),
        h(
          'div',
          { class: 'kv' },
          h('div', {}, 'Último'),
          h('div', {}, o.panel.last ? ago(o.panel.last) : 'nunca'),
          h('div', {}, 'Agenda'),
          h('div', {}, o.panel.every_h ? `a cada ${o.panel.every_h} h · manter ${o.panel.keep}` : 'desligada'),
        ),
        h(
          'p',
          { class: 'muted' },
          'Contém usuários, aplicações e segredos. O arquivo fica com permissão restrita; guarde cópias fora deste servidor.',
        ),
        can('admin') &&
          h(
            'button',
            { class: 'btn', onclick: () => act(() => api('POST', '/api/backups/panel'), 'Backup do painel criado').then(render) },
            'Backup agora',
          ),
      ),
    ),
    h(
      'div',
      { class: 'card' },
      h('h2', {}, 'Histórico'),
      items.length
        ? h(
            'table',
            {},
            h(
              'thead',
              {},
              h(
                'tr',
                {},
                ['Quando', 'Origem', 'Tipo', 'Tamanho', ''].map(x => h('th', {}, x)),
              ),
            ),
            h('tbody', {}, items.map(row)),
          )
        : empty('Nenhum backup ainda.'),
    ),
  );
  return rb && rb.running ? { node, poll: true, every: 3000 } : { node };
}

export { viewBackups };
