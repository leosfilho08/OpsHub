/* Catálogo: lista de aplicativos e a janela de instalação. */
import { act, api } from '../../core/api.js';
import { fill, h } from '../../core/dom.js';
import { bytes } from '../../core/format.js';
import { go } from '../../core/router.js';
import { can } from '../../core/state.js';
import { badge, btn, copy, empty, field, modal, toast } from '../../core/ui.js';

export const slug = s =>
  String(s)
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, '-')
    .replace(/^-+|-+$/g, '')
    .slice(0, 30);

const avatar = t => h('div', { class: 'cat-av', 'aria-hidden': 'true' }, (t || '?').trim().charAt(0).toUpperCase());

const copyBtn = text => btn('Copiar', () => copy(text), 'sm');

async function storagePicker(required) {
  const locs = await api('GET', '/api/storage');
  const sel = h(
    'select',
    {},
    required ? null : h('option', { value: '' }, 'Volume do Docker (disco do sistema)'),
    locs.map(l =>
      h('option', { value: l.id, disabled: !l.ok }, `${l.name} — ${l.path} (${bytes(l.free)} livres${l.ok ? '' : ' · indisponível'})`),
    ),
  );
  const info = h('div', { class: 'hint' });
  const upd = () => {
    const l = locs.find(x => String(x.id) === sel.value);
    fill(
      info,
      l
        ? [
            l.ok ? `Disco ${l.device || '?'} · ${l.fstype} · montado em ${l.mountpoint}.` : `⚠ ${l.problem}`,
            l.warning ? ' ⚠ ' + l.warning : '',
            l.system_disk ? ' Este local está no disco do sistema.' : '',
          ]
        : 'Sem local escolhido, os dados ficam num volume do Docker (normalmente em /var/lib/docker, no disco do sistema).',
    );
  };
  sel.onchange = upd;
  upd();
  return { locs, sel, info };
}

async function installDialog(it) {
  const d = await act(() => api('GET', '/api/catalog/items/' + it.id));
  if (!d) return;
  if (d.unsupported) return toast('Não instalável: ' + d.unsupported, true);
  const needDisk = d.volumes.length > 0;
  const sp = await storagePicker(needDisk);
  if (needDisk && !sp.locs.some(l => l.ok)) {
    return modal(
      'Escolha onde guardar os dados',
      h(
        'div',
        {},
        h('p', {}, `${d.title} grava dados em disco. Cadastre antes um local de armazenamento (um disco ou pasta do computador).`),
        h(
          'a',
          { class: 'btn pri', href: '#/catalog/storage', onclick: () => document.querySelector('.modal')?.remove() },
          'Cadastrar local de armazenamento',
        ),
      ),
    );
  }
  const name = h('input', { value: slug(d.key) || slug(d.title), placeholder: 'meu-servico' });
  const expose = h('input', { type: 'checkbox' });
  const envIn = {};
  const envRows = d.env
    .filter(e => !e.preset)
    .map(e => {
      const i = h('input', {
        type: e.secret ? 'password' : 'text',
        value: e.default || '',
        placeholder: e.secret ? 'deixe em branco para gerar uma senha forte' : '',
        autocomplete: 'off',
      });
      envIn[e.name] = i;
      return field(`${e.label && e.label !== e.name ? e.label + ' · ' : ''}${e.name}`, i);
    });
  const body = h(
    'div',
    {},
    h('p', { class: 'muted' }, d.description || ''),
    d.engine &&
      h(
        'div',
        { class: 'card', style: 'margin:8px 0' },
        '✔ Banco integrado: terá backup agendado, URL de conexão e vínculo com aplicações, como os bancos criados na página Bancos de dados.',
      ),
    d.warnings.length > 0 &&
      h(
        'div',
        { class: 'card', style: 'margin:8px 0;border-color:#b86e00' },
        h('b', {}, 'Atenção'),
        h(
          'ul',
          { style: 'margin:6px 0 0;padding-left:18px' },
          d.warnings.map(w => h('li', {}, w)),
        ),
      ),
    h(
      'div',
      { class: 'kv', style: 'margin:8px 0' },
      h('div', {}, 'Imagem'),
      h('div', { class: 'mono' }, d.image),
      h('div', {}, 'Portas'),
      h('div', { class: 'mono' }, d.ports.length ? d.ports.map(p => p.container + '/' + p.proto).join(', ') : '—'),
      h('div', {}, 'Pastas de dados'),
      h('div', { class: 'mono' }, d.volumes.length ? d.volumes.map(v => v.container).join(', ') : 'nenhuma'),
    ),
    field('Nome do serviço', name),
    needDisk || can('admin') ? field(needDisk ? 'Onde guardar os dados' : 'Local de armazenamento (opcional)', sp.sel) : null,
    sp.info,
    envRows.length > 0 && h('div', {}, h('h3', {}, 'Configuração'), envRows),
    !d.engine &&
      d.ports.length > 0 &&
      h(
        'label',
        { class: 'opt' },
        expose,
        h(
          'span',
          {},
          'Abrir as portas para a rede (0.0.0.0). Sem marcar, só este computador acessa (127.0.0.1) — use um proxy/túnel para publicar.',
        ),
      ),
  );
  modal(
    'Instalar ' + d.title,
    body,
    async () => {
      const env = {};
      Object.entries(envIn).forEach(([k, i]) => {
        if (i.value !== '') env[k] = i.value;
      });
      const r = await act(
        () =>
          api('POST', `/api/catalog/items/${it.id}/install`, {
            name: name.value,
            storage_id: sp.sel.value ? +sp.sel.value : null,
            env,
            expose: expose.checked,
          }),
        'Instalado',
      );
      if (!r) return false;
      if (r.kind === 'database') {
        toast('Banco criado — veja em Bancos de dados');
        go('#/databases');
        return;
      }
      const gen = Object.entries(r.generated || {});
      modal(
        'Serviço instalado',
        h(
          'div',
          {},
          h('p', {}, `${name.value} está iniciando em ${r.bind}.`),
          r.ports.length > 0 &&
            h(
              'div',
              { class: 'kv' },
              r.ports
                .map(p => [
                  h('div', {}, `Porta ${p.container}/${p.proto}`),
                  h('div', { class: 'mono' }, `${r.bind === '0.0.0.0' ? 'ip-do-servidor' : '127.0.0.1'}:${p.host}`),
                ])
                .flat(),
            ),
          gen.length > 0 &&
            h(
              'div',
              { class: 'card', style: 'margin-top:10px' },
              h('b', {}, 'Senhas geradas'),
              h('p', { class: 'muted' }, 'Aparecem agora; depois só um administrador consegue revelar (fica na auditoria).'),
              h(
                'div',
                { class: 'kv' },
                gen
                  .map(([k, v]) => [
                    h('div', {}, k),
                    h('div', { class: 'mono', style: 'display:flex;gap:8px;align-items:center' }, v, copyBtn(v)),
                  ])
                  .flat(),
              ),
            ),
        ),
        () => true,
        'Entendi',
      );
      go('#/catalog/installed');
    },
    'Instalar',
  );
}

export async function tabCatalog() {
  const q = h('input', { type: 'search', placeholder: 'Buscar aplicativo ou banco…', style: 'flex:1;min-width:200px' });
  const onlyDb = h('input', { type: 'checkbox' }),
    showBlocked = h('input', { type: 'checkbox' });
  const grid = h('div', { class: 'grid g3' }),
    count = h('div', { class: 'muted', style: 'margin:6px 0' });
  let t;
  const load = async () => {
    const r = await act(() => api('GET', `/api/catalog?q=${encodeURIComponent(q.value)}${onlyDb.checked ? '&db=1' : ''}`));
    if (!r) return;
    const shown = r.filter(i => showBlocked.checked || !i.unsupported);
    fill(
      count,
      `${shown.length} ${shown.length === 1 ? 'item' : 'itens'}` +
        (r.length !== shown.length ? ` (${r.length - shown.length} ocultos por não serem instaláveis)` : ''),
    );
    fill(
      grid,
      shown
        .slice(0, 120)
        .map(i =>
          h(
            'div',
            { class: 'card cat-card' + (i.unsupported ? ' dim' : '') },
            h(
              'div',
              { class: 'row' },
              avatar(i.title),
              h('div', { class: 'grow' }, h('b', {}, i.title), h('div', { class: 'muted', style: 'font-size:12px' }, i.source)),
              i.is_db && badge('info', 'banco'),
            ),
            h('p', { class: 'muted cat-desc' }, i.description || '—'),
            h('div', { class: 'mono', style: 'font-size:12px;overflow:hidden;text-overflow:ellipsis' }, i.image),
            i.unsupported
              ? h('div', { class: 'hint', style: 'margin-top:8px' }, '⛔ ' + i.unsupported)
              : h(
                  'div',
                  { class: 'row', style: 'margin-top:10px' },
                  can('admin')
                    ? h('button', { class: 'btn sm pri', onclick: () => installDialog(i) }, 'Instalar')
                    : h('span', { class: 'muted' }, 'só administradores instalam'),
                ),
          ),
        ),
    );
    if (shown.length > 120) grid.append(h('div', { class: 'empty' }, 'Mostrando os 120 primeiros; refine a busca.'));
    if (!shown.length) grid.append(empty('Nada encontrado. Atualize as fontes na aba "Fontes" ou ajuste a busca.'));
  };
  q.oninput = () => {
    clearTimeout(t);
    t = setTimeout(load, 250);
  };
  onlyDb.onchange = showBlocked.onchange = load;
  await load();
  return h(
    'div',
    {},
    h(
      'div',
      { class: 'row', style: 'gap:14px;flex-wrap:wrap' },
      q,
      h('label', { class: 'opt' }, onlyDb, 'Só bancos de dados'),
      h('label', { class: 'opt' }, showBlocked, 'Mostrar os não instaláveis'),
    ),
    count,
    grid,
    h(
      'p',
      { class: 'hint' },
      'O painel não executa o arquivo da loja: lê só imagem, portas, variáveis e pastas, recusa o que pede poder de root (privileged, devices, docker.sock, rede do host…) e sempre grava os dados dentro do disco que você escolher.',
    ),
  );
}
