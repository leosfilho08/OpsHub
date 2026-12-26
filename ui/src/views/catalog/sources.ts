/* Catálogo: fontes (lojas). */
import { act, api } from '../../core/api';
import { h } from '../../core/dom';
import { when } from '../../core/format';
import { render } from '../../core/router';
import { can } from '../../core/state';
import { dataTable } from '../../core/table';
import { ask, btn, drawer, field, item, mark, menu, sel, toast, toggle } from '../../core/ui';

const KIND = { builtin: 'Do painel', portainer: 'Portainer', casaos: 'CasaOS ou ZimaOS' };
const download = s => act(() => api('POST', `/api/catalog/sources/${s.id}/refresh`));

function addSource() {
  const name = h('input', { placeholder: 'minha-loja' }),
    kind = sel(
      [
        ['portainer', 'Portainer (JSON de templates)'],
        ['casaos', 'CasaOS ou ZimaOS (zip com Apps/*/docker-compose.yml)'],
      ],
      'portainer',
    ),
    url = h('input', { placeholder: 'https://…', inputmode: 'url' });
  drawer(
    'Nova fonte',
    'Use só lojas em que você confia. O conteúdo nunca é executado: o painel mostra o que será instalado e barra o que é perigoso.',
    h('div', {}, field('Nome', name), field('Tipo', kind), field('Endereço', url)),
    {
      okLabel: 'Adicionar',
      onOk: async () => {
        const body = { name: name.value, kind: kind.value, url: url.value };
        if (!(await act(() => api('POST', '/api/catalog/sources', body), 'Fonte adicionada. Baixe os itens dela'))) return false;
        render();
      },
    },
  );
}

export async function tabSources() {
  const [list, cfg] = await Promise.all([api('GET', '/api/catalog/sources'), api('GET', '/api/catalog/settings')]);
  const stores = list.filter(s => !s.builtin),
    admin = can('admin');
  const refresh = async s => {
    toast(`Baixando ${s.name}`);
    const r = await download(s);
    if (r) toast(`${s.name}: ${r.items} itens, ${r.installable} instaláveis`);
    render();
  };
  const progress = h('span', { class: 'hint', role: 'status' });
  const refreshAll = async () => {
    let done = 0;
    for (const [n, s] of stores.entries()) {
      progress.textContent = `Baixando ${s.name} (${n + 1} de ${stores.length})`;
      if (await download(s)) done++;
    }
    toast(`${done} de ${stores.length} lojas atualizadas`);
    render();
  };
  const remove = async s => {
    if (
      (await ask(`Remover a fonte ${s.name}? Os itens dela saem do catálogo.`)) &&
      (await act(() => api('DELETE', '/api/catalog/sources/' + s.id), 'Fonte removida'))
    )
      render();
  };
  const [privRow] = toggle(
    'Permitir lojas na rede interna',
    'Endereços http e IPs privados. Os de metadados de nuvem (169.254.x.x) continuam bloqueados.',
    cfg.allow_private,
    {
      disabled: !admin,
      onchange: async e => {
        const on = e.target.checked;
        if (!(await act(() => api('PUT', '/api/catalog/settings', { allow_private: on }), 'Salvo'))) e.target.checked = !on;
      },
    },
  );
  return h(
    'div',
    {},
    dataTable({
      key: 'sources',
      title: 'Lojas',
      rows: list,
      actions: admin && [progress, btn('Atualizar todas', refreshAll, 'sm', { icon: 'refresh' }), btn('Nova fonte', addSource, 'sm pri')],
      columns: [
        {
          name: 'Loja',
          sort: s => s.name,
          cell: s => [
            h('b', {}, s.name),
            h('div', { class: 'hint wrap' }, s.url || 'funciona sem internet'),
            s.last_error && h('div', {}, mark('bad', s.last_error)),
          ],
        },
        { name: 'Tipo', sort: s => KIND[s.kind] || s.kind, cell: s => KIND[s.kind] || s.kind },
        { name: 'Itens', sort: s => s.item_count || 0, cell: s => s.item_count || 0 },
        {
          name: 'Última atualização',
          sort: s => s.last_fetch || 0,
          cell: s => (s.builtin ? '—' : s.last_fetch ? when(s.last_fetch) : h('span', { class: 'muted' }, 'nunca baixada')),
        },
        {
          name: '',
          cls: 'act',
          cell: s =>
            admin &&
            !s.builtin &&
            menu(
              'Ações de ' + s.name,
              item('refresh', 'Baixar itens', () => refresh(s)),
              item('trash', 'Remover', () => remove(s), { danger: true }),
            ),
        },
      ],
    }),
    h(
      'p',
      { class: 'hint mt3 mb5' },
      'A lista de uma loja só é baixada quando você pede. Os logos são baixados pelo painel conforme aparecem na tela e ficam guardados nele. Limites: JSON até 8 MB, zip até 400 MB e 2 MB por compose.',
    ),
    privRow,
  );
}
