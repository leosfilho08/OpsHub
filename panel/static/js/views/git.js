/* Integração com GitHub e GitLab. */
import { act, api } from '../core/api.js';
import { h } from '../core/dom.js';
import { render } from '../core/router.js';
import { can } from '../core/state.js';
import { badge, empty, field, head, toast } from '../core/ui.js';

async function viewGithub() {
  const g = await api('GET', '/api/github'),
    st = g.settings,
    gl = st.gitlab || {};
  const mk = (ph, set, hint) =>
    h('input', { type: 'password', placeholder: set ? 'token salvo (' + hint + ') — deixe vazio para manter' : ph, autocomplete: 'off' });
  const tok = mk('ghp_… ou github_pat_…', st.token_set, st.token_hint),
    gtok = mk('glpat-…', gl.token_set, gl.token_hint);
  const hosts = h('input', {
      value: (gl.hosts || []).join(', '),
      placeholder: 'gitlab.suaempresa.com (só para GitLab self-managed; gitlab.com já vale)',
      class: 'mono',
    }),
    pub = h('input', { value: st.public_url || '', placeholder: 'https://painel.suaempresa.com' });
  const save = async () => {
    const body = { public_url: pub.value, gitlab_hosts: hosts.value };
    if (tok.value) body.token = tok.value;
    if (gtok.value) body.gitlab_token = gtok.value;
    if (await act(() => api('PUT', '/api/github', body), 'Configuração Git salva')) render();
  };
  const test = async provider => {
    const r = await act(() => api('POST', '/api/github/test', { provider }));
    if (r) toast('Conectado como ' + r.login + (r.host ? ' em ' + r.host : ''));
  };
  const prov = r =>
    r.provider === 'gitlab'
      ? badge('warning', 'GitLab')
      : r.provider === 'github'
        ? badge('info', 'GitHub')
        : badge('skipped', 'outro Git');
  const node = h(
    'div',
    {},
    head('GitHub e GitLab', 'Status no commit, CI como portão do deploy, previews e métricas — nos dois provedores'),
    h(
      'div',
      { class: 'grid g2' },
      h(
        'div',
        { class: 'card' },
        h('h2', {}, 'GitHub'),
        h(
          'p',
          { class: 'muted' },
          'Token com permissão de "Commit statuses" e leitura de "Actions", "Pull requests" e "Webhooks". Ele nunca volta para a tela.',
        ),
        field('Token de acesso do GitHub', tok),
        h(
          'div',
          { class: 'row', style: 'margin-top:10px' },
          can('admin') && h('button', { class: 'btn', disabled: !st.token_set, onclick: () => test('github') }, 'Testar GitHub'),
          st.token_set ? badge('success', 'token configurado') : badge('warning', 'sem token'),
        ),
      ),
      h(
        'div',
        { class: 'card' },
        h('h2', {}, 'GitLab (gitlab.com ou self-managed)'),
        h(
          'p',
          { class: 'muted' },
          'Token de acesso pessoal ou de projeto com o escopo "api" (status no commit, pipelines, merge requests e webhooks). O token global só é enviado para gitlab.com e para os hosts listados abaixo; também funciona um token por aplicação.',
        ),
        field('Token de acesso do GitLab', gtok),
        field('Hosts de GitLab self-managed (separados por vírgula)', hosts),
        h(
          'div',
          { class: 'row', style: 'margin-top:10px' },
          can('admin') && h('button', { class: 'btn', disabled: !gl.token_set, onclick: () => test('gitlab') }, 'Testar GitLab'),
          gl.token_set ? badge('success', 'token configurado') : badge('warning', 'sem token'),
        ),
      ),
    ),
    h(
      'div',
      { class: 'grid g2', style: 'margin-top:16px' },
      h(
        'div',
        { class: 'card' },
        h('h2', {}, 'Painel'),
        field('URL pública do painel (aparece no link do status do commit e nos webhooks)', pub),
        h('div', { class: 'row', style: 'margin-top:14px' }, can('admin') && h('button', { class: 'btn pri', onclick: save }, 'Salvar')),
      ),
      h(
        'div',
        { class: 'card' },
        h('h2', {}, 'Como funciona'),
        h(
          'div',
          { class: 'trail' },
          h('span', { class: 'step' }, 'push'),
          h('span', { class: 'arrow' }, '→'),
          h('span', { class: 'step' }, 'Actions / GitLab CI'),
          h('span', { class: 'arrow' }, '→'),
          h('span', { class: 'step' }, 'portão "ci"'),
          h('span', { class: 'arrow' }, '→'),
          h('span', { class: 'step' }, 'deploy'),
        ),
        h(
          'ul',
          { style: 'margin:0;padding-left:20px' },
          h('li', {}, 'Cada pipeline publica o status "terabits/deploy" no commit (pendente → sucesso/falha).'),
          h('li', {}, 'Com "exigir CI", o deploy só segue se os checks do commit passarem; produção não é tocada se falharem.'),
          h('li', {}, 'A cada deploy o painel guarda o histórico de commits (quem fez o quê) na aba Histórico da aplicação.'),
          h('li', {}, 'Rollback e escala não esperam o CI.'),
        ),
      ),
    ),
    h(
      'div',
      { class: 'card', style: 'margin-top:16px' },
      h('h2', {}, 'Aplicações'),
      g.apps.length
        ? h(
            'table',
            {},
            h(
              'thead',
              {},
              h(
                'tr',
                {},
                ['Aplicação', 'Provedor', 'Repositório', 'CI exigido', 'Último CI', 'Sucesso', 'PRs/MRs abertos', ''].map(x =>
                  h('th', {}, x),
                ),
              ),
            ),
            h(
              'tbody',
              {},
              g.apps.map(r => {
                const d = r.state,
                  last = d && d.last;
                return h(
                  'tr',
                  {},
                  h('td', {}, h('a', { href: '#/apps/' + r.app_id }, r.app)),
                  h('td', {}, prov(r)),
                  h('td', { class: 'mono muted' }, r.repo_url.replace(/^https?:\/\//, '').slice(0, 40)),
                  h('td', {}, r.require_ci ? badge('success', 'sim') : badge('skipped', 'não')),
                  h(
                    'td',
                    {},
                    !r.is_git
                      ? badge('skipped', 'sem CI')
                      : !r.has_token
                        ? badge('warning', 'sem token')
                        : last
                          ? [
                              badge(
                                last.conclusion === 'success' ? 'success' : last.conclusion === 'failure' ? 'failed' : 'running',
                                last.conclusion || 'em execução',
                              ),
                              ' ',
                              last.html_url ? h('a', { href: last.html_url, target: '_blank', rel: 'noopener' }, last.name || 'run') : '',
                            ]
                          : '—',
                  ),
                  h('td', {}, d && d.success_ratio != null ? Math.round(d.success_ratio * 100) + '%' : '—'),
                  h('td', {}, d ? d.open_pulls : '—'),
                  h(
                    'td',
                    {},
                    can('dev') &&
                      r.is_git &&
                      h(
                        'button',
                        {
                          class: 'btn sm',
                          onclick: async () => {
                            await act(
                              () => api('PATCH', `/api/apps/${r.app_id}`, { require_ci: !r.require_ci }),
                              r.require_ci ? 'CI não é mais exigido' : 'CI agora é exigido',
                            );
                            render();
                          },
                        },
                        r.require_ci ? 'Não exigir CI' : 'Exigir CI',
                      ),
                  ),
                );
              }),
            ),
          )
        : empty('Nenhuma aplicação.'),
    ),
  );
  return { node };
}

export { viewGithub };
