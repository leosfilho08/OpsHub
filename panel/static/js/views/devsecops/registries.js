/* DevSecOps: aba Registries. */
import { act, api } from '../../core/api.js';
import { h } from '../../core/dom.js';
import { ago } from '../../core/format.js';
import { render } from '../../core/router.js';
import { can, EXTRA } from '../../core/state.js';
import { ask, empty, field, modal, toast } from '../../core/ui.js';

export async function tabRegistries() {
  const list = await api('GET', '/api/secops/registries');
  const add = () => {
    const n = h('input', { placeholder: 'GitHub Container Registry' }),
      host = h('input', { placeholder: 'ghcr.io' }),
      u = h('input', { placeholder: 'usuario' }),
      p = h('input', { type: 'password', placeholder: 'token com permissão de leitura de pacotes', autocomplete: 'off' });
    modal(
      'Novo registry privado',
      h(
        'div',
        {},
        h(
          'p',
          { class: 'muted' },
          'A senha fica cifrada no banco e só é usada em uma pasta de configuração temporária (0700) durante o pipeline, enviada por entrada padrão — nunca na linha de comando nem no docker login global.',
        ),
        field('Nome', n),
        field('Host', host),
        field('Usuário', u),
        field('Token / senha', p),
      ),
      async () => {
        const r = await act(
          () => api('POST', '/api/secops/registries', { name: n.value, host: host.value, username: u.value, password: p.value }),
          'Registry cadastrado',
        );
        if (!r) return false;
        render();
      },
      'Cadastrar',
    );
  };
  const test = async (r, btn) => {
    btn.disabled = true;
    const x = await act(() => api('POST', `/api/secops/registries/${r.id}/test`, {}));
    if (x) toast(x.ok ? 'Login ok' : 'Falhou: ' + x.detail, !x.ok);
    render();
  };
  return h(
    'div',
    {},
    EXTRA.buildCacheCard && (await EXTRA.buildCacheCard()),
    can('admin') &&
      h('div', { class: 'row', style: 'margin-bottom:12px' }, h('button', { class: 'btn pri', onclick: add }, '+ Novo registry')),
    list.length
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
                ['Nome', 'Host', 'Usuário', 'Último teste', ''].map(x => h('th', {}, x)),
              ),
            ),
            h(
              'tbody',
              {},
              list.map(r =>
                h(
                  'tr',
                  {},
                  h('td', {}, h('b', {}, r.name)),
                  h('td', { class: 'mono' }, r.host),
                  h('td', {}, r.username),
                  h(
                    'td',
                    {},
                    r.last_error
                      ? h('span', { style: 'color:var(--red)' }, '⚠ ' + r.last_error)
                      : r.last_ok
                        ? 'ok ' + ago(r.last_ok)
                        : 'nunca testado',
                  ),
                  h(
                    'td',
                    {},
                    h(
                      'div',
                      { class: 'row', style: 'gap:4px' },
                      h('button', { class: 'btn sm', onclick: e => test(r, e.target) }, 'Testar'),
                      h(
                        'button',
                        {
                          class: 'btn sm dan',
                          onclick: async () => {
                            if (
                              (await ask('Remover o registry?')) &&
                              (await act(() => api('DELETE', '/api/secops/registries/' + r.id), 'Removido'))
                            )
                              render();
                          },
                        },
                        'Remover',
                      ),
                    ),
                  ),
                ),
              ),
            ),
          ),
        )
      : empty(
          'Nenhum registry privado. Imagens públicas (GHCR público, Docker Hub) não precisam de cadastro; para o limite de downloads do Docker Hub, use Configurações → Docker Hub e imagens base.',
        ),
  );
}
