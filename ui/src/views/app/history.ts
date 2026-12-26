/* Versões, Commits: linha do tempo, detalhe com diff e commits de cada publicação. */
import { act, api } from '../../core/api';
import { fill, h } from '../../core/dom';
import { ago, count, sha7 } from '../../core/format';
import { render } from '../../core/router';
import { can, EXTRA } from '../../core/state';
import { badge, btn, empty, ext, kpis, toast } from '../../core/ui';
import { avatar, openCommit, safeUrl, stat } from './commit';
import { commitMenu, commitState } from './versions';

const HS = {}; // filtros por aplicação (ficam na memória da página)

const dayLabel = ts => {
  const d = new Date(ts * 1000),
    t = new Date(),
    y = new Date(Date.now() - 864e5);
  const same = (a, b) => a.toDateString() === b.toDateString();
  return same(d, t)
    ? 'Hoje'
    : same(d, y)
      ? 'Ontem'
      : d.toLocaleDateString('pt-BR', {
          weekday: 'long',
          day: '2-digit',
          month: 'long',
          year: d.getFullYear() === t.getFullYear() ? undefined : 'numeric',
        });
};

function commitRow(a, c, onOpen) {
  return h(
    'div',
    {
      class: 'cm',
      onclick: () => onOpen(c), // com o mouse, a linha inteira abre; pelo teclado, o assunto é o botão
    },
    avatar(c.author),
    h(
      'div',
      { class: 'grow' },
      h(
        'div',
        { class: 't' },
        h('button', { class: 'linkish' }, c.subject || '(sem mensagem)'),
        c.is_merge && [' ', badge('info', 'merge')],
      ),
      h(
        'div',
        { class: 'm' },
        h('b', {}, c.author),
        h('span', {}, ago(c.authored_at)),
        c.files_count ? h('span', {}, c.files_count + (c.files_count === 1 ? ' arquivo' : ' arquivos')) : null,
        stat(c),
        h('span', { class: 'sha' }, c.short),
      ),
    ),
    c.state &&
      h(
        'div',
        { class: 'r', onclick: e => e.stopPropagation() }, // links e menu da linha não abrem o commit
        commitState(a, c),
        commitMenu(a, c),
      ),
  );
}

EXTRA.handlers.commits = async a => {
  const st = (HS[a.id] = HS[a.id] || { q: '', author: '', deployment: '', limit: 50 });
  const qs = new URLSearchParams({ limit: st.limit });
  ['q', 'author', 'deployment'].forEach(k => st[k] && qs.set(k, st[k]));
  const d = await api('GET', `/api/apps/${a.id}/history?${qs}`);
  const none = !d.total && !st.q && !st.author && !st.deployment;
  const total = d.authors.reduce((s, x) => s + x.commits, 0) || 1,
    adds = d.authors.reduce((s, x) => s + (x.additions || 0), 0),
    dels = d.authors.reduce((s, x) => s + (x.deletions || 0), 0);
  const reload = () => render();
  const q = h('input', {
    value: st.q,
    placeholder: 'Buscar por mensagem, arquivo, autor ou SHA e Enter',
    type: 'search',
    'aria-label': 'Buscar commits (Enter para buscar)',
    onkeydown: e => {
      if (e.key === 'Enter') {
        st.q = q.value.trim();
        st.limit = 50;
        reload();
      }
    },
  });
  const au = h(
    'select',
    {
      'aria-label': 'Filtrar por autor',
      onchange: () => {
        st.author = au.value;
        st.limit = 50;
        reload();
      },
    },
    h('option', { value: '' }, 'Todos os autores'),
    d.authors.map(x => h('option', { value: x.name, selected: x.name === st.author }, `${x.name} (${x.commits})`)),
  );
  const sync =
    can('dev') &&
    btn(
      'Atualizar histórico',
      async () => {
        const r = await act(() => api('POST', `/api/apps/${a.id}/history-sync`, {}));
        if (!r) return;
        toast(r.added ? count(r.added, 'commit novo', 'commits novos') : 'Já está em dia');
        reload();
      },
      '',
      { icon: 'refresh' },
    );
  if (can('dev') && !none && Date.now() - (st.checkedAt || 0) > 60000) {
    // busca o que há de novo no repositório sem segurar a tela
    st.checkedAt = Date.now();
    api('POST', `/api/apps/${a.id}/history-sync`, {})
      .then(r => r.added && location.hash === `#/apps/${a.id}/commits` && render())
      .catch(() => {}); // sem internet: a lista guardada continua valendo
  }
  if (none)
    return {
      node: empty('Nenhum commit guardado ainda', 'Na primeira publicação, o painel lê o repositório e guarda quem fez o quê.', sync),
    };
  const filt = st.q || st.author || st.deployment;
  const list = h('div', {});
  let lastDay = '';
  d.items.forEach(c => {
    const dl = dayLabel(c.authored_at);
    if (dl !== lastDay) {
      list.append(h('div', { class: 'hs-day' }, dl));
      lastDay = dl;
    }
    list.append(commitRow(a, c, x => openCommit(a, x.sha)));
  });
  if (!d.items.length) list.append(empty('Nenhum commit com esses filtros.'));
  const more =
    d.total > d.items.length
      ? h(
          'div',
          { class: 'row center mt3' },
          h(
            'button',
            {
              class: 'btn',
              onclick: () => {
                st.limit += 50;
                reload();
              },
            },
            `Carregar mais (${d.items.length} de ${d.total})`,
          ),
        )
      : null;
  const authors = h(
    'div',
    { class: 'card' },
    h('h2', {}, 'Quem contribuiu'),
    d.authors.map(x =>
      h(
        'div',
        {
          class: 'hs-au' + (st.author === x.name ? ' on' : ''),
          role: 'button',
          tabindex: 0,
          'aria-pressed': String(st.author === x.name),
          onkeydown: e => (e.key === 'Enter' || e.key === ' ') && (e.preventDefault(), e.currentTarget.click()),
          onclick: () => {
            st.author = st.author === x.name ? '' : x.name;
            st.limit = 50;
            reload();
          },
          title: 'filtrar por este autor',
        },
        avatar(x.name),
        h(
          'div',
          { class: 'grow' },
          h('div', { class: 'row' }, h('b', { class: 'clip' }, x.name), h('span', { class: 'right muted' }, x.commits)),
          h('div', { class: 'bar2' }, h('i', { style: `width:${Math.round((x.commits / total) * 100)}%` })),
          h(
            'div',
            { class: 'hint' },
            h('span', { class: 'add' }, '+' + (x.additions || 0)),
            ' ',
            h('span', { class: 'del' }, '−' + (x.deletions || 0)),
            ' · último ' + ago(x.last_at),
          ),
        ),
      ),
    ),
  );
  const node = h(
    'div',
    {},
    kpis('Resumo do histórico', [
      [filt ? 'Commits filtrados' : 'Commits', d.total],
      ['Pessoas', d.authors.length],
      ['Linhas adicionadas', '+' + adds.toLocaleString('pt-BR')],
      ['Linhas removidas', '−' + dels.toLocaleString('pt-BR')],
    ]),
    h(
      'div',
      { class: 'hs-top' },
      h(
        'div',
        {},
        h(
          'div',
          { class: 'hs-filter' },
          q,
          au,
          filt &&
            h(
              'button',
              {
                class: 'btn',
                onclick: () => {
                  st.q = st.author = st.deployment = '';
                  reload();
                },
              },
              'Limpar',
            ),
          sync,
        ),
        st.deployment &&
          h(
            'div',
            { class: 'muted mb2' },
            'Mostrando só os commits da publicação ',
            h('a', { href: `#/apps/${a.id}/pipelines/${st.deployment}` }, '#' + st.deployment),
            '.',
          ),
        list,
        more,
      ),
      authors,
    ),
  );
  return { node, poll: a.running_pipeline };
};

const prevExtras = EXTRA.pipelineExtras;

EXTRA.pipelineExtras = (d, a) => {
  const base = prevExtras ? prevExtras(d, a) : null;
  if (!d || !d.commit_sha) return base;
  const box = h('div', { class: 'card mb3' }, h('h3', {}, 'Commits desta publicação'), h('div', { class: 'muted' }, 'Carregando…'));
  api('GET', `/api/deployments/${d.id}/history`)
    .then(r => {
      if (!r.total)
        return fill(
          box,
          h('h3', {}, 'Commits desta publicação'),
          h('div', { class: 'muted' }, 'Nenhum commit novo desde a publicação anterior (mesmo código).'),
          r.head_url && ext(safeUrl(r.head_url), 'ver o commit ' + sha7(r.head)),
        );
      fill(
        box,
        h(
          'div',
          { class: 'row' },
          h('h3', { class: 'm0' }, `${r.total} ${r.total === 1 ? 'commit' : 'commits'} nesta publicação`),
          h('span', { class: 'right' }, stat(r)),
        ),
        h(
          'div',
          { class: 'dgroup mt2 mb2' },
          r.authors.map(x => h('span', { class: 'chip' }, avatar(x.name), x.name + ' · ' + x.commits)),
        ),
        r.items.slice(0, 6).map(c => commitRow(a, { ...c, deployments: [] }, x => openCommit(a, x.sha))),
        h(
          'div',
          { class: 'row mt2' },
          r.total > 6 && h('span', { class: 'muted' }, 'e mais ' + (r.total - 6) + '…'),
          h(
            'a',
            {
              class: 'btn sm right',
              href: `#/apps/${a.id}/commits`,
              onclick: () => {
                HS[a.id] = { q: '', author: '', deployment: String(d.id), limit: 50 };
              },
            },
            'Ver todos os commits',
          ),
        ),
      );
    })
    .catch(() => box.remove());
  return h('div', {}, box, base);
};
