/* Detalhe de um commit: autor, arquivos e diferenças. */
import { api } from '../../core/api.js';
import { fill, h } from '../../core/dom.js';
import { ago } from '../../core/format.js';
import { can } from '../../core/state.js';
import { badge, copy, toast } from '../../core/ui.js';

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

export const avatar = n => h('span', { class: 'av', style: `background:hsl(${hue(n)} 55% 27%)`, title: n }, initials(n));

export const stat = c =>
  h('span', { class: 'stat-b' }, h('span', { class: 'add' }, '+' + c.additions), ' ', h('span', { class: 'del' }, '−' + c.deletions));

const when = ts => new Date(ts * 1000).toLocaleString('pt-BR', { dateStyle: 'short', timeStyle: 'short' });

export const safeUrl = u => (/^https?:\/\/[^\s"'<>]+$/.test(u || '') ? u : '');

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

export async function openCommit(a, sha) {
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
