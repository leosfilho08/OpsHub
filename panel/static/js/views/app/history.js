/* Histórico de commits: linha do tempo, detalhe com diff e commits de cada deploy. */
import { act, api } from '../../core/api.js';
import { fill, h } from '../../core/dom.js';
import { ago, sha7 } from '../../core/format.js';
import { render } from '../../core/router.js';
import { EXTRA, can } from '../../core/state.js';
import { badge, copy, empty, toast } from '../../core/ui.js';

const HS = {}; // filtros por aplicação (ficam na memória da página)

const hue = s => {
  let x = 0;
  for (const c of s || '?') x = (x * 31 + c.charCodeAt(0)) % 360;
  return x;
};

const initials = n =>
  (n || '?')
    .split(/[\s._-]+/)
    .filter(Boolean)
    .slice(0, 2)
    .map(x => x[0])
    .join('')
    .toUpperCase() || '?';

const avatar = n => h('span', { class: 'av', style: `background:hsl(${hue(n)} 55% 27%)`, title: n }, initials(n));

const stat = c =>
  h('span', { class: 'stat-b' }, h('span', { class: 'add' }, '+' + c.additions), ' ', h('span', { class: 'del' }, '−' + c.deletions));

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

const when = ts => new Date(ts * 1000).toLocaleString('pt-BR', { dateStyle: 'short', timeStyle: 'short' });

const safeUrl = u => (/^https?:\/\/[^\s"'<>]+$/.test(u || '') ? u : '');

function commitRow(a, c, onOpen) {
  const dep = c.deployments || [];
  return h(
    'div',
    {
      class: 'cm',
      onclick: () => onOpen(c), // com o mouse, a linha inteira abre; pelo teclado, o assunto é o botão
    },
    avatar(c.author),
    h(
      'div',
      { style: 'min-width:0;flex:1' },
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
      ),
    ),
    h(
      'div',
      { class: 'r' },
      h('span', { class: 'sha' }, c.short),
      dep.length
        ? h(
            'a',
            {
              href: `#/apps/${a.id}/pipelines/${dep[0]}`,
              class: 'plain',
              onclick: e => e.stopPropagation(),
              title: 'deploy que levou este commit',
            },
            badge('success', '#' + dep[0] + (dep.length > 1 ? ' +' + (dep.length - 1) : '')),
          )
        : badge('skipped', 'sem deploy'),
    ),
  );
}

function diffNode(text) {
  const box = h('div', { class: 'diff' });
  let file = false;
  text
    .split('\n')
    .slice(0, 4000)
    .forEach(l => {
      const cls = l.startsWith('diff --git')
        ? 'f'
        : l.startsWith('@@')
          ? 'h'
          : l.startsWith('+') && !l.startsWith('+++')
            ? 'a'
            : l.startsWith('-') && !l.startsWith('---')
              ? 'd'
              : '';
      if (l.startsWith('diff --git')) file = true;
      box.append(h('div', { class: cls }, l || ' '));
    });
  return file || text ? box : h('div', { class: 'muted', style: 'padding:10px' }, 'Sem alterações de conteúdo (commit de merge ou vazio).');
}

async function openCommit(a, sha) {
  let c;
  try {
    c = await api('GET', `/api/apps/${a.id}/history/${sha}`);
  } catch (e) {
    toast(e.message, true);
    return;
  }
  const url = safeUrl(c.url),
    diffBox = h('div', {});
  const dbtn = can('dev')
    ? h(
        'button',
        {
          class: 'btn sm',
          onclick: async () => {
            dbtn.disabled = true;
            dbtn.textContent = 'Carregando…';
            try {
              const r = await api('GET', `/api/apps/${a.id}/history/${c.sha}?diff=1`);
              const p = r.patch || {};
              fill(
                diffBox,
                p.error
                  ? h('div', { class: 'muted' }, p.error)
                  : [
                      diffNode(p.text || ''),
                      p.truncated &&
                        h('div', { class: 'muted', style: 'margin-top:6px' }, 'Diff cortado por tamanho; veja o restante no provedor Git.'),
                    ],
              );
              dbtn.remove();
            } catch (e) {
              toast(e.message, true);
              dbtn.disabled = false;
              dbtn.textContent = 'Ver alterações (diff)';
            }
          },
        },
        'Ver alterações (diff)',
      )
    : h('div', { class: 'muted' }, 'O diff completo aparece para quem tem o papel dev ou admin.');
  const body = h(
    'div',
    {},
    h(
      'div',
      { class: 'row', style: 'gap:10px;align-items:center' },
      avatar(c.author),
      h(
        'div',
        {},
        h('b', {}, c.author),
        ' ',
        h('span', { class: 'muted' }, c.author_email),
        h(
          'div',
          { class: 'muted' },
          when(c.authored_at) + (c.committer && c.committer !== c.author ? ' · aplicado por ' + c.committer : ''),
        ),
      ),
    ),
    c.body ? h('pre', { class: 'body' }, c.body) : h('div', { style: 'height:8px' }),
    h(
      'div',
      { class: 'row', style: 'gap:8px;flex-wrap:wrap' },
      h('span', { class: 'sha', title: c.sha }, c.sha),
      h(
        'button',
        {
          class: 'btn sm',
          onclick: () => {
            copy(c.sha, 'SHA copiado');
          },
        },
        'Copiar',
      ),
      url &&
        h(
          'a',
          { class: 'btn sm', href: url, target: '_blank', rel: 'noopener noreferrer' },
          'Abrir no ' + (url.includes('github.com') ? 'GitHub' : 'GitLab') + ' ↗',
        ),
      stat(c),
    ),
    c.parents.length
      ? h(
          'div',
          { class: 'muted', style: 'margin-top:8px' },
          'Pai' + (c.parents.length > 1 ? 's: ' : ': '),
          c.parents.map(p => h('span', { class: 'sha', style: 'margin-right:6px' }, p.slice(0, 7))),
        )
      : h('div', { class: 'muted', style: 'margin-top:8px' }, 'Primeiro commit do histórico.'),
    h('h3', { style: 'margin:16px 0 6px' }, 'Deploys que levaram este commit'),
    c.deployments.length
      ? h(
          'div',
          { class: 'dgroup' },
          c.deployments.map(d =>
            h(
              'a',
              { href: `#/apps/${a.id}/pipelines/${d.id}`, onclick: () => closeAll() },
              badge(d.status, '#' + d.id + ' · ' + ago(d.started_at)),
            ),
          ),
        )
      : h('div', { class: 'muted' }, 'Ainda não foi implantado por este painel.'),
    h('h3', { style: 'margin:16px 0 6px' }, c.files_count + (c.files_count === 1 ? ' arquivo alterado' : ' arquivos alterados')),
    c.files.length
      ? h(
          'table',
          { class: 'files' },
          h(
            'tbody',
            {},
            c.files.map(f =>
              h(
                'tr',
                {},
                h(
                  'td',
                  { style: 'width:28px' },
                  h(
                    'span',
                    {
                      class: 'fs fs-' + f.status,
                      title: { A: 'adicionado', M: 'modificado', D: 'removido', T: 'tipo alterado' }[f.status] || '',
                    },
                    f.status,
                  ),
                ),
                h('td', { class: 'mono', style: 'overflow-wrap:anywhere' }, f.path),
                h(
                  'td',
                  { style: 'text-align:right;white-space:nowrap' },
                  f.binary
                    ? h('span', { class: 'muted' }, 'binário')
                    : [h('span', { class: 'add' }, '+' + f.add), ' ', h('span', { class: 'del' }, '−' + f.del)],
                ),
              ),
            ),
          ),
        )
      : h('div', { class: 'muted' }, 'Nenhum arquivo (commit de merge ou vazio).'),
    c.files_count > c.files.length ? h('div', { class: 'muted' }, `Mostrando ${c.files.length} de ${c.files_count} arquivos.`) : null,
    h('div', { style: 'margin-top:14px' }, dbtn),
    diffBox,
  );
  const m = h(
    'div',
    {
      class: 'modal',
      onclick: e => {
        if (e.target === m) m.remove();
      },
    },
    h(
      'div',
      { class: 'card cmodal' },
      h('h2', {}, c.subject || '(sem mensagem)'),
      body,
      h(
        'div',
        { class: 'row', style: 'margin-top:16px;justify-content:flex-end' },
        h('button', { class: 'btn', onclick: () => m.remove() }, 'Fechar'),
      ),
    ),
  );
  document.body.append(m);
}

const closeAll = () => document.querySelectorAll('.modal').forEach(m => m.remove());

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
    placeholder: 'Buscar por mensagem, arquivo, autor ou SHA…',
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
    h(
      'button',
      {
        class: 'btn',
        onclick: async () => {
          const r = await act(() => api('POST', `/api/apps/${a.id}/history-sync`, {}), 'Histórico atualizado');
          if (r) {
            toast(r.added ? r.added + ' commit(s) novo(s)' : 'Já está em dia');
            reload();
          }
        },
      },
      '⟳ Atualizar histórico',
    );
  if (none)
    return {
      node: h(
        'div',
        { class: 'card' },
        empty('O histórico é capturado no primeiro deploy: o painel clona o repositório e guarda quem fez o quê.'),
        h('div', { class: 'row', style: 'justify-content:center' }, sync),
      ),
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
          { class: 'row', style: 'justify-content:center;margin-top:12px' },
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
          { style: 'flex:1;min-width:0' },
          h(
            'div',
            { class: 'row' },
            h('b', { style: 'overflow:hidden;text-overflow:ellipsis' }, x.name),
            h('span', { class: 'right muted' }, x.commits),
          ),
          h('div', { class: 'bar2' }, h('i', { style: `width:${Math.round((x.commits / total) * 100)}%` })),
          h(
            'div',
            { class: 'muted', style: 'font-size:12px;margin-top:2px' },
            h('span', { class: 'add' }, '+' + (x.additions || 0)),
            ' ',
            h('span', { class: 'del' }, '−' + (x.deletions || 0)),
            ' · último ' + ago(x.last_at),
          ),
        ),
      ),
    ),
  );
  const kpi = (v, l) => h('div', { class: 'card stat' }, h('b', {}, v), h('span', {}, l));
  const node = h(
    'div',
    {},
    h(
      'div',
      { class: 'grid g4', style: 'margin-bottom:16px' },
      kpi(d.total, filt ? 'commits (filtrados)' : 'commits no histórico'),
      kpi(d.authors.length, 'pessoas'),
      kpi('+' + adds, 'linhas adicionadas'),
      kpi('−' + dels, 'linhas removidas'),
    ),
    h(
      'div',
      { class: 'hs-top' },
      h(
        'div',
        { class: 'card' },
        h(
          'div',
          { class: 'hs-filter' },
          q,
          au,
          h(
            'button',
            {
              class: 'btn',
              onclick: () => {
                st.q = q.value.trim();
                st.limit = 50;
                reload();
              },
            },
            'Buscar',
          ),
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
            { class: 'muted', style: 'margin-bottom:8px' },
            'Mostrando só os commits do deploy ',
            h('a', { href: `#/apps/${a.id}/pipelines/${st.deployment}` }, '#' + st.deployment),
            '.',
          ),
        list,
        more,
      ),
      authors,
    ),
  );
  return { node };
};

const prevExtras = EXTRA.pipelineExtras;

EXTRA.pipelineExtras = (d, a) => {
  const base = prevExtras ? prevExtras(d, a) : null;
  if (!d || !d.commit_sha) return base;
  const box = h(
    'div',
    { class: 'card', style: 'margin-bottom:12px' },
    h('h3', {}, 'Commits deste deploy'),
    h('div', { class: 'muted' }, 'Carregando…'),
  );
  api('GET', `/api/deployments/${d.id}/history`)
    .then(r => {
      if (!r.total)
        return fill(
          box,
          h('h3', {}, 'Commits deste deploy'),
          h('div', { class: 'muted' }, 'Nenhum commit novo desde o deploy anterior (mesmo código).'),
          r.head_url &&
            h('a', { href: safeUrl(r.head_url), target: '_blank', rel: 'noopener noreferrer' }, 'ver o commit ' + sha7(r.head) + ' ↗'),
        );
      fill(
        box,
        h(
          'div',
          { class: 'row' },
          h('h3', { style: 'margin:0' }, `${r.total} ${r.total === 1 ? 'commit' : 'commits'} neste deploy`),
          h('span', { class: 'right' }, stat(r)),
        ),
        h(
          'div',
          { class: 'dgroup', style: 'margin:8px 0' },
          r.authors.map(x => h('span', { class: 'chip' }, avatar(x.name), x.name + ' · ' + x.commits)),
        ),
        r.items.slice(0, 6).map(c => commitRow(a, { ...c, deployments: [] }, x => openCommit(a, x.sha))),
        h(
          'div',
          { class: 'row', style: 'margin-top:8px' },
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
            'Ver todos no histórico',
          ),
        ),
      );
    })
    .catch(() => box.remove());
  return h('div', {}, box, base);
};
