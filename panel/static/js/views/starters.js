/* Projetos prontos para começar com um clique. */
import { act, api, download } from '../core/api.js';
import { h } from '../core/dom.js';
import { go } from '../core/router.js';
import { EXTRA, can } from '../core/state.js';
import { badge, chk, field, modal } from '../core/ui.js';

EXTRA.starters = async () => {
  const list = await api('GET', '/api/starters').catch(() => []);
  if (!list.length) return null;
  const KIND = { web: 'web', worker: 'worker', cron: 'cron', compose: 'compose' };
  const open = t => {
    const name = h('input', { placeholder: 'minha-api', value: '' }),
      gh = h('input', { placeholder: 'dono/repositorio (opcional)' }),
      gl = h('input', { placeholder: 'grupo/projeto ou grupo/sub/projeto (opcional)' }),
      sched = h('input', { value: t.schedule, class: 'mono' });
    const [mk, mkI] = chk('Criar o repositório (privado) se não existir', true),
      [dp, dpI] = chk('Publicar agora (rodar o primeiro pipeline)', true);
    modal(
      'Criar a partir de ' + t.name,
      h(
        'div',
        {},
        h('p', { class: 'muted' }, `${t.desc} Arquivos: ${t.files.join(', ')}.`),
        field('Nome da aplicação (minúsculas, números, hífen)', name),
        field('Repositório GitHub para receber o código', gh),
        field(
          'ou projeto GitLab (gitlab.com) para receber o código — deixe os dois vazios para usar um repositório local gerenciado pelo painel',
          gl,
        ),
        mk,
        t.kind === 'cron' && field('Agenda (cron)', sched),
        dp,
        t.needs_db && h('p', { class: 'muted' }, `Um banco ${t.needs_db} será criado e ligado (variável DATABASE_URL).`),
        h('p', { class: 'muted' }, 'Com GitHub ou GitLab, o painel precisa do token com permissão de escrita (menu GitHub e GitLab).'),
      ),
      async () => {
        const r = await act(
          () =>
            api('POST', `/api/starters/${t.id}/create`, {
              name: name.value,
              github_repo: gh.value,
              gitlab_repo: gl.value,
              create_repo: mkI.checked,
              schedule: sched.value,
              deploy: dpI.checked,
            }),
          'Aplicação criada',
        );
        if (!r) return false;
        go(r.deployment ? `#/apps/${r.app_id}/pipelines/${r.deployment}` : '#/apps/' + r.app_id);
      },
      'Criar',
    );
  };
  return h(
    'div',
    { class: 'card', style: 'margin-bottom:14px' },
    h('h2', {}, 'Começar de um projeto pronto (um clique)'),
    h(
      'p',
      { class: 'muted' },
      'Código inicial, Dockerfile com boas práticas e pipeline (terabits.toml) já configurados — o painel cria o repositório, a aplicação e publica.',
    ),
    h(
      'div',
      { class: 'grid g3' },
      list.map(t =>
        h(
          'div',
          { class: 'card tpl' },
          h(
            'div',
            { class: 'row' },
            h('b', {}, t.name),
            badge(t.kind === 'web' ? 'success' : t.kind === 'compose' ? 'running' : 'warning', KIND[t.kind]),
          ),
          h('div', { class: 'muted' }, t.stack),
          h('p', { style: 'margin:8px 0' }, t.desc),
          h(
            'div',
            { class: 'row' },
            can('dev') && h('button', { class: 'btn pri sm', onclick: () => open(t) }, 'Usar este modelo'),
            h('button', { class: 'btn sm', onclick: () => download(`/api/starters/${t.id}/zip`, `${t.id}.zip`) }, 'Baixar ZIP'),
          ),
        ),
      ),
    ),
  );
};
