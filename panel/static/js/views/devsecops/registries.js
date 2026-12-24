/* DevSecOps: aba Registries. */
import { act, api } from '../../core/api.js';
import { h } from '../../core/dom.js';
import { ago } from '../../core/format.js';
import { render } from '../../core/router.js';
import { can, EXTRA } from '../../core/state.js';
import { secret } from '../../core/secret.js';
import { ask, badge, empty, field, modal, toast } from '../../core/ui.js';

/** Para onde vão as imagens das versões publicadas. */
async function publishCard() {
  const c = await api('GET', '/api/image-publish');
  const ref = h('input', {
    value: c.ref,
    placeholder: 'ghcr.io/sua-empresa',
    disabled: !can('admin'),
    'aria-label': 'Endereço do registry das imagens',
  });
  return h(
    'div',
    { class: 'card', style: 'margin-bottom:14px' },
    h(
      'div',
      { class: 'row' },
      h('h2', { style: 'margin:0' }, 'Guardar as versões num registry'),
      badge(...(!c.ref ? ['neutral', 'desligado'] : c.login ? ['success', 'ligado'] : ['warning', 'ligado, sem login cadastrado'])),
    ),
    h(
      'p',
      { class: 'hint', style: 'margin:6px 0 8px' },
      'Cada versão aprovada na segurança é enviada ao GHCR ou ao seu registry antes do deploy, e o rollback busca a imagem lá se ela não estiver mais neste computador. Cadastre o login abaixo (no GHCR, um token com permissão de escrita de pacotes). Deixe vazio para desligar.',
    ),
    h(
      'div',
      { class: 'row' },
      ref,
      can('admin') &&
        h(
          'button',
          {
            class: 'btn pri',
            onclick: async () => {
              if (await act(() => api('POST', '/api/image-publish', { ref: ref.value }), 'Salvo: vale no próximo deploy')) render();
            },
          },
          'Salvar',
        ),
    ),
  );
}

export async function tabRegistries() {
  const list = await api('GET', '/api/secops/registries');
  const add = () => {
    const n = h('input', { placeholder: 'GitHub Container Registry' }),
      host = h('input', { placeholder: 'ghcr.io' }),
      u = h('input', { placeholder: 'usuario' }),
      p = secret({ placeholder: 'token com permissão de leitura de pacotes', label: 'Token ou senha' });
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
    await publishCard(),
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
