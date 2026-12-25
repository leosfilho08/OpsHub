/* Projetos prontos para começar com um clique. */
import { act, api, download } from '../core/api.js';
import { h } from '../core/dom.js';
import { linked } from '../core/places.js';
import { go } from '../core/router.js';
import { EXTRA } from '../core/state.js';
import { badge, chk, field, item, menu, modal, section } from '../core/ui.js';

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
        field('Ou projeto GitLab (gitlab.com). Com os dois vazios, o painel usa um repositório local', gl),
        mk,
        t.kind === 'cron' && field('Agenda (cron)', sched),
        dp,
        t.needs_db && h('p', { class: 'muted' }, `Um banco ${t.needs_db} será criado e ligado (variável DATABASE_URL).`),
        h(
          'p',
          { class: 'muted' },
          linked('Com GitHub ou GitLab, o painel precisa do token com permissão de escrita (Integrações, GitHub e GitLab).'),
        ),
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
  return section(
    'Projeto pronto',
    'Código inicial, Dockerfile e pipeline já configurados. O painel cria o repositório, a aplicação e publica.',
    h(
      'div',
      { class: 'items' },
      list.map(t =>
        h(
          'div',
          { class: 'it row it-p' },
          h(
            'div',
            { class: 'grow' },
            h('b', {}, t.name),
            ' ',
            badge('skipped', KIND[t.kind]),
            h('div', { class: 'hint' }, t.desc),
            h('div', { class: 'faint small' }, t.stack),
          ),
          h('button', { class: 'btn sm', onclick: () => open(t) }, 'Usar'),
          menu(
            'Mais opções de ' + t.name,
            item('download', 'Baixar ZIP', () => download(`/api/starters/${t.id}/zip`, `${t.id}.zip`)),
          ),
        ),
      ),
    ),
  );
};
