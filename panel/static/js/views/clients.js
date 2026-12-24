/* Clientes, página pública de status e relatório de uso. */
import { act, api, download } from '../core/api.js';
import { fill, h } from '../core/dom.js';
import { money } from '../core/format.js';
import { render } from '../core/router.js';
import { EXTRA, can } from '../core/state.js';
import { ask, badge, btn, chk, copy, empty, field, head, modal, sel } from '../core/ui.js';

async function viewClients() {
  const [cs, apps] = await Promise.all([api('GET', '/api/clients'), api('GET', '/api/apps')]);
  const edit = c => {
    const f = {},
      picks = apps
        .filter(a => !a.preview_of)
        .map(a => {
          const i = h('input', { type: 'checkbox', checked: c && c.apps.some(x => x.id === a.id), style: 'width:auto' });
          i.dataset.id = a.id;
          return h('label', { class: 'opt' }, i, a.name);
        });
    const [pub, pubI] = chk('Página de status pública ligada', c ? c.status_public : true);
    modal(
      c ? 'Editar ' + c.name : 'Novo cliente',
      h(
        'div',
        {},
        h(
          'div',
          { class: 'form' },
          field('Nome', (f.name = h('input', { value: c ? c.name : '' }))),
          field('Título na página de status', (f.title = h('input', { value: c ? c.title : '', placeholder: 'igual ao nome' }))),
          field('Preço por CPU-hora (R$)', (f.price_cpu_h = h('input', { type: 'number', step: '0.0001', value: c ? c.price_cpu_h : 0 }))),
          field(
            'Preço por GB-hora de memória (R$)',
            (f.price_gb_h = h('input', { type: 'number', step: '0.0001', value: c ? c.price_gb_h : 0 })),
          ),
          field(
            'Preço por GB de backup (R$)',
            (f.price_backup_gb = h('input', { type: 'number', step: '0.0001', value: c ? c.price_backup_gb : 0 })),
          ),
        ),
        h('h3', { style: 'margin-top:12px' }, 'Aplicações deste cliente'),
        h('div', {}, picks),
        pub,
      ),
      async () => {
        const b = {
          name: f.name.value,
          title: f.title.value,
          price_cpu_h: Number(f.price_cpu_h.value),
          price_gb_h: Number(f.price_gb_h.value),
          price_backup_gb: Number(f.price_backup_gb.value),
          status_public: pubI.checked,
        };
        let r = c
          ? await act(
              () =>
                api('PUT', '/api/clients/' + c.id, {
                  ...b,
                  apps: picks
                    .map(l => l.querySelector('input'))
                    .filter(i => i.checked)
                    .map(i => Number(i.dataset.id)),
                }),
              'Salvo',
            )
          : await act(() => api('POST', '/api/clients', b), 'Cliente criado');
        if (!r) return false;
        if (!c)
          await api('PUT', '/api/clients/' + r.id, {
            apps: picks
              .map(l => l.querySelector('input'))
              .filter(i => i.checked)
              .map(i => Number(i.dataset.id)),
          }).catch(() => {});
        render();
      },
      'Salvar',
    );
  };
  const periods = [
    ['30', 'Últimos 30 dias'],
    ['mes', 'Mês atual'],
    ['ant', 'Mês anterior'],
  ];
  const range = p => {
    const now = new Date(),
      end = now.getTime() / 1000;
    if (p === 'mes') return [new Date(now.getFullYear(), now.getMonth(), 1).getTime() / 1000, end];
    if (p === 'ant')
      return [
        new Date(now.getFullYear(), now.getMonth() - 1, 1).getTime() / 1000,
        new Date(now.getFullYear(), now.getMonth(), 1).getTime() / 1000,
      ];
    return [end - 30 * 86400, end];
  };
  const card = c => {
    const out = h('div', {}),
      per = sel(periods, '30', false, 'Período do consumo de ' + c.name),
      full = location.origin + c.status_path;
    const load = async () => {
      const [s, e] = range(per.value),
        r = await act(() => api('GET', `/api/clients/${c.id}/usage?start=${s}&end=${e}`));
      if (!r) return;
      fill(
        out,
        h(
          'table',
          { style: 'margin-top:10px' },
          h(
            'thead',
            {},
            h(
              'tr',
              {},
              ['Aplicação', 'Disponib.', 'CPU média', 'Memória média', 'CPU-horas', 'GB-horas', 'Deploys'].map(x => h('th', {}, x)),
            ),
          ),
          h(
            'tbody',
            {},
            r.apps.map(a =>
              h(
                'tr',
                {},
                h('td', {}, a.app, h('span', { class: 'muted' }, ' ' + a.kind)),
                h('td', {}, a.uptime_pct == null ? '—' : a.uptime_pct + '%'),
                h('td', {}, a.avg_cpu_pct + '%'),
                h('td', {}, Math.round(a.avg_mem_mb) + ' MB'),
                h('td', {}, a.cpu_hours),
                h('td', {}, a.gb_hours),
                h('td', {}, a.deploys),
              ),
            ),
          ),
        ),
        h(
          'div',
          { class: 'row', style: 'gap:22px;margin-top:10px;flex-wrap:wrap' },
          h('div', {}, h('div', { class: 'muted' }, 'CPU'), h('b', {}, money(r.cost.cpu))),
          h('div', {}, h('div', { class: 'muted' }, 'Memória'), h('b', {}, money(r.cost.memory))),
          h('div', {}, h('div', { class: 'muted' }, 'Backups (' + r.totals.backup_gb + ' GB)'), h('b', {}, money(r.cost.backup))),
          h('div', {}, h('div', { class: 'muted' }, 'Total do período'), h('b', { style: 'font-size:20px' }, money(r.cost.total))),
          h(
            'button',
            { class: 'btn sm right', onclick: () => download(`/api/clients/${c.id}/usage.csv?start=${s}&end=${e}`, `uso-${c.slug}.csv`) },
            '⬇ CSV para cobrança',
          ),
        ),
        h('p', { class: 'muted', style: 'font-size:12px' }, r.note),
      );
    };
    return h(
      'div',
      { class: 'card' },
      h(
        'div',
        { class: 'row' },
        h('h2', { style: 'margin:0' }, c.name),
        badge(c.status_public ? 'success' : 'skipped', c.status_public ? 'status público' : 'status desligado'),
        h('span', { class: 'muted' }, c.apps.map(a => a.name).join(', ') || 'sem aplicações'),
        can('admin') && h('button', { class: 'btn sm right', onclick: () => edit(c) }, 'Editar'),
      ),
      h(
        'p',
        { class: 'hint' },
        c.users.length
          ? 'Entram no painel vendo só estas aplicações: ' + c.users.join(', ') + '. '
          : 'Ninguém deste cliente entra no painel ainda. ',
        can('admin') && h('a', { href: '#/users' }, 'Gerenciar em Usuários'),
      ),
      c.status_public &&
        h(
          'div',
          { class: 'row', style: 'margin:10px 0;flex-wrap:wrap' },
          h('a', { class: 'btn sm', href: c.status_path, target: '_blank', rel: 'noopener' }, 'Abrir página de status'),
          h('input', {
            readonly: true,
            'aria-label': 'Link da página de status',
            value: c.status_url || full,
            style: 'flex:1;min-width:220px',
            onfocus: e => e.target.select(),
          }),
          h(
            'button',
            {
              class: 'btn sm',
              onclick: () => {
                copy(c.status_url || full, 'Link copiado');
              },
            },
            'Copiar',
          ),
          can('admin') &&
            h(
              'button',
              {
                class: 'btn sm',
                onclick: async () => {
                  if (
                    (await ask('Gerar um link novo? O link atual deixa de funcionar.')) &&
                    (await act(() => api('POST', `/api/clients/${c.id}/rotate`), 'Link renovado'))
                  )
                    render();
                },
              },
              'Renovar link',
            ),
        ),
      h('div', { class: 'row' }, h('b', {}, 'Relatório de uso'), ((per.style.width = 'auto'), per), btn('Gerar', load, 'sm pri')),
      out,
    );
  };
  const node = h(
    'div',
    {},
    head(
      'Clientes',
      'Status público e relatório de uso por cliente',
      can('admin') && h('button', { class: 'btn pri', onclick: () => edit(null) }, '+ Novo cliente'),
    ),
    cs.length ? h('div', { class: 'grid' }, cs.map(card)) : empty('Nenhum cliente ainda. Crie um e associe as aplicações dele.'),
    h(
      'p',
      { class: 'muted' },
      'A página pública mostra só o nome das aplicações, se estão no ar, a disponibilidade de 30 dias e incidentes — nunca endereços, versões, logs ou variáveis. Quem tem o link pode ver; renove o link se ele vazar.',
    ),
  );
  return { node };
}

EXTRA.views.clients = viewClients;
