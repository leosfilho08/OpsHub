/* Catálogo: fontes (lojas). */
import { act, api } from '../../core/api.js';
import { h } from '../../core/dom.js';
import { when } from '../../core/format.js';
import { render } from '../../core/router.js';
import { can } from '../../core/state.js';
import { ask, field, modal, toast } from '../../core/ui.js';

export async function tabSources() {
  const [list, cfg] = await Promise.all([api('GET', '/api/catalog/sources'), api('GET', '/api/catalog/settings')]);
  const refresh = async (s, btn) => {
    btn.disabled = true;
    btn.textContent = 'baixando…';
    const r = await act(() => api('POST', `/api/catalog/sources/${s.id}/refresh`), null);
    if (r) toast(`${r.items} itens (${r.installable} instaláveis)`);
    render();
  };
  const refreshAll = async btn => {
    btn.disabled = true;
    const stores = list.filter(s => !s.builtin);
    let done = 0;
    for (const s of stores) {
      btn.textContent = `Baixando ${s.name} (${stores.indexOf(s) + 1} de ${stores.length})…`;
      if (await act(() => api('POST', `/api/catalog/sources/${s.id}/refresh`), null)) done++;
    }
    toast(`${done} de ${stores.length} lojas atualizadas`);
    render();
  };
  const add = () => {
    const n = h('input', { placeholder: 'minha-loja' }),
      k = h(
        'select',
        {},
        h('option', { value: 'portainer' }, 'Portainer (JSON de templates)'),
        h('option', { value: 'casaos' }, 'CasaOS / ZimaOS (zip com Apps/*/docker-compose.yml)'),
      ),
      u = h('input', { placeholder: 'https://…' });
    modal(
      'Nova fonte',
      h(
        'div',
        {},
        field('Nome', n),
        field('Tipo', k),
        field('URL', u),
        h(
          'p',
          { class: 'hint' },
          'Use só fontes em que você confia: o conteúdo é de terceiros. Ele nunca é executado; o painel mostra o que será instalado e bloqueia o perigoso.',
        ),
      ),
      async () => {
        const r = await act(
          () => api('POST', '/api/catalog/sources', { name: n.value, kind: k.value, url: u.value }),
          'Fonte adicionada — clique em Atualizar',
        );
        if (!r) return false;
        render();
      },
      'Adicionar',
    );
  };
  const priv = h('input', {
    type: 'checkbox',
    checked: cfg.allow_private,
    onchange: async e => {
      if (!(await act(() => api('PUT', '/api/catalog/settings', { allow_private: e.target.checked }), 'Salvo')))
        e.target.checked = !e.target.checked;
    },
  });
  return h(
    'div',
    {},
    h(
      'div',
      { class: 'row', style: 'margin-bottom:12px' },
      can('admin') && h('button', { class: 'btn pri', onclick: add }, '+ Nova fonte'),
      can('admin') && h('button', { class: 'btn', onclick: e => refreshAll(e.currentTarget) }, 'Atualizar todas'),
    ),
    h(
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
            ['Fonte', 'Tipo', 'Itens', 'Última atualização', ''].map(x => h('th', {}, x)),
          ),
        ),
        h(
          'tbody',
          {},
          list.map(s =>
            h(
              'tr',
              {},
              h(
                'td',
                {},
                h('b', {}, s.name),
                h('div', { class: 'muted mono', style: 'font-size:12px;word-break:break-all' }, s.url || 'embutida (funciona offline)'),
                s.last_error && h('div', { class: 'hint', style: 'color:var(--red)' }, '⚠ ' + s.last_error),
              ),
              h('td', {}, s.kind),
              h('td', {}, s.item_count || 0),
              h('td', { class: 'muted' }, s.builtin ? '—' : s.last_fetch ? when(s.last_fetch) : 'nunca (baixa só quando você clica)'),
              h(
                'td',
                {},
                !s.builtin &&
                  h(
                    'div',
                    { class: 'row', style: 'gap:4px' },
                    h('button', { class: 'btn sm', onclick: e => refresh(s, e.target) }, 'Atualizar'),
                    h(
                      'button',
                      {
                        class: 'btn sm dan',
                        onclick: async () => {
                          if (
                            (await ask('Remover a fonte e os itens dela?')) &&
                            (await act(() => api('DELETE', '/api/catalog/sources/' + s.id), 'Removida'))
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
    ),
    h(
      'label',
      { class: 'opt' },
      priv,
      h(
        'span',
        {},
        'Permitir fontes na rede interna (http / IPs privados). Endereços de metadados de nuvem (169.254.x.x) continuam sempre bloqueados.',
      ),
    ),
    h('p', { class: 'hint' }, 'Nada é baixado sem você clicar em Atualizar. Limites: JSON até 8 MB, zip até 400 MB, 2 MB por compose.'),
  );
}
