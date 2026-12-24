/* Catálogo de aplicações e bancos, serviços instalados, fontes e armazenamento. */
import { act, api } from '../core/api.js';
import { fill, h } from '../core/dom.js';
import { bytes, when } from '../core/format.js';
import { IC } from '../core/icons.js';
import { go, render } from '../core/router.js';
import { EXTRA, can } from '../core/state.js';
import { ask, badge, btn, copy, empty, field, head, modal, toast } from '../core/ui.js';

const slug = s =>
  String(s)
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, '-')
    .replace(/^-+|-+$/g, '')
    .slice(0, 30);

IC['#/catalog'] = 'M3 3h7v7H3z M14 3h7v7h-7z M3 14h7v7H3z M17.5 14v7 M14 17.5h7';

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

async function tabCatalog() {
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

async function tabInstalled() {
  const list = await api('GET', '/api/services');
  const act2 = (s, a, msg) => async () => {
    if (await act(() => api('POST', `/api/services/${s.id}/action`, { action: a }), msg)) render();
  };
  const reveal = async s => {
    if (!(await ask('Mostrar as variáveis (inclui senhas)? Fica registrado na auditoria.'))) return;
    const r = await act(() => api('POST', `/api/services/${s.id}/reveal`, {}));
    if (r)
      modal(
        'Variáveis de ' + s.name,
        h(
          'div',
          { class: 'kv' },
          Object.entries(r.env)
            .map(([k, v]) => [h('div', {}, k), h('div', { class: 'mono' }, v)])
            .flat(),
        ),
      );
  };
  const logs = async s => {
    const r = await act(() => api('GET', `/api/services/${s.id}/logs`));
    if (r) modal('Logs de ' + s.name, h('pre', { class: 'log' }, r.logs || '(vazio)'));
  };
  const remove = s => {
    const del = h('input', { type: 'checkbox' });
    modal(
      'Remover ' + s.name,
      h(
        'div',
        {},
        h('p', {}, 'O container é removido. Por padrão, os dados continuam no disco.'),
        s.data_base && h('label', { class: 'opt' }, del, h('span', {}, `Apagar também os dados em ${s.data_base} (não tem volta)`)),
      ),
      async () => {
        const r = await act(() => api('DELETE', `/api/services/${s.id}${del.checked ? '?delete_data=1' : ''}`), 'Removido');
        if (!r) return false;
        render();
      },
      'Remover',
    );
  };
  return list.length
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
              ['Serviço', 'Estado', 'Acesso', 'Dados', ''].map(x => h('th', {}, x)),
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
                  h('div', { class: 'muted mono', style: 'font-size:12px' }, s.image),
                  s.is_db && badge('info', 'banco'),
                ),
                h(
                  'td',
                  {},
                  badge(
                    s.status === 'running' ? 'success' : s.status === 'error' ? 'failed' : 'skipped',
                    s.status === 'running' ? 'rodando' : s.status === 'error' ? 'erro' : s.status === 'absent' ? 'sem container' : 'parado',
                  ),
                ),
                h(
                  'td',
                  { class: 'mono', style: 'font-size:12px' },
                  s.ports.length
                    ? s.ports.map(p => `${s.expose ? '0.0.0.0' : '127.0.0.1'}:${p.host_port}→${p.container_port}`).join(' ')
                    : '—',
                ),
                h('td', { class: 'muted', style: 'font-size:12px' }, s.storage ? `${s.storage.name} · ${s.data_base}` : 'volume do Docker'),
                h(
                  'td',
                  {},
                  can('admin') &&
                    h(
                      'div',
                      { class: 'row', style: 'flex-wrap:wrap;gap:4px' },
                      s.status === 'running'
                        ? [
                            h('button', { class: 'btn sm', onclick: act2(s, 'stop', 'Parado') }, 'Parar'),
                            h('button', { class: 'btn sm', onclick: act2(s, 'restart', 'Reiniciado') }, 'Reiniciar'),
                          ]
                        : h('button', { class: 'btn sm pri', onclick: act2(s, 'start', 'Iniciado') }, 'Iniciar'),
                      h('button', { class: 'btn sm', onclick: () => logs(s) }, 'Logs'),
                      h('button', { class: 'btn sm', onclick: () => reveal(s) }, 'Variáveis'),
                      h('button', { class: 'btn sm dan', onclick: () => remove(s) }, 'Remover'),
                    ),
                ),
              ),
            ),
          ),
        ),
        h(
          'p',
          { class: 'hint', style: 'margin-top:10px' },
          'Bancos PostgreSQL, MySQL e Redis oficiais ficam em "Bancos de dados" (com backup e vínculo).',
        ),
      )
    : empty('Nada instalado pelo catálogo ainda.');
}

async function tabSources() {
  const [list, cfg] = await Promise.all([api('GET', '/api/catalog/sources'), api('GET', '/api/catalog/settings')]);
  const refresh = async (s, btn) => {
    btn.disabled = true;
    btn.textContent = 'baixando…';
    const r = await act(() => api('POST', `/api/catalog/sources/${s.id}/refresh`), null);
    if (r) toast(`${r.items} itens (${r.installable} instaláveis)`);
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

async function tabStorage() {
  const locs = await api('GET', '/api/storage');
  const add = async () => {
    const found = can('admin') ? (await act(() => api('GET', '/api/storage/discover'))) || [] : [];
    const n = h('input', { placeholder: 'ssd1' }),
      p = h('input', { placeholder: '/mnt/ssd1' }),
      sys = h('input', { type: 'checkbox' });
    const pick = h(
      'select',
      {
        onchange: e => {
          if (e.target.value) {
            p.value = e.target.value;
            if (!n.value) n.value = slug(e.target.value.split('/').pop() || 'disco').padEnd(3, '0');
          }
        },
      },
      h('option', { value: '' }, 'Escolher entre os discos detectados…'),
      found
        .filter(f => !f.blocked)
        .map(f =>
          h(
            'option',
            { value: f.suggestion },
            `${f.mountpoint} — ${f.fstype}, ${bytes(f.free)} livres de ${bytes(f.total)}${f.system_disk ? ' (disco do sistema)' : ''}`,
          ),
        ),
    );
    modal(
      'Novo local de armazenamento',
      h(
        'div',
        {},
        h(
          'p',
          { class: 'muted' },
          'Uma pasta num disco montado neste computador. Os dados ficam em <pasta>/terabits/…. Discos NTFS/exFAT/FAT/CIFS são recusados (sem permissões Linux).',
        ),
        pick,
        field('Nome', n),
        field('Pasta (caminho absoluto)', p),
        h('label', { class: 'opt' }, sys, h('span', {}, 'Aceito usar o disco do sistema (se o caminho estiver nele)')),
      ),
      async () => {
        const r = await act(
          () => api('POST', '/api/storage', { name: n.value, path: p.value, allow_system_disk: sys.checked }),
          'Local cadastrado',
        );
        if (!r) return false;
        render();
      },
      'Cadastrar',
    );
  };
  return h(
    'div',
    {},
    h(
      'div',
      { class: 'row', style: 'margin-bottom:12px' },
      can('admin') && h('button', { class: 'btn pri', onclick: add }, '+ Novo local'),
    ),
    locs.length
      ? h(
          'div',
          { class: 'grid g3' },
          locs.map(l =>
            h(
              'div',
              { class: 'card' },
              h(
                'div',
                { class: 'row' },
                h('span', { class: 'dot ' + (l.ok ? 'ok' : 'bad') }),
                h('b', {}, l.name),
                l.system_disk && badge('warning', 'disco do sistema'),
              ),
              h(
                'div',
                { class: 'kv', style: 'margin:10px 0' },
                h('div', {}, 'Pasta'),
                h('div', { class: 'mono' }, l.path),
                h('div', {}, 'Disco'),
                h('div', { class: 'mono' }, `${l.device || '?'} · ${l.fstype}`),
                h('div', {}, 'Espaço'),
                h('div', {}, `${bytes(l.free)} livres de ${bytes(l.total)}`),
                h('div', {}, 'Em uso por'),
                h('div', {}, l.in_use + ' banco(s)/serviço(s)'),
              ),
              !l.ok && h('div', { class: 'hint', style: 'color:var(--red)' }, '⛔ ' + l.problem),
              l.warning && h('div', { class: 'hint' }, '⚠ ' + l.warning),
              can('admin') &&
                h(
                  'div',
                  { class: 'row', style: 'margin-top:8px' },
                  h(
                    'button',
                    {
                      class: 'btn sm dan',
                      disabled: l.in_use > 0,
                      title: l.in_use ? 'há dados nele' : '',
                      onclick: async () => {
                        if (
                          (await ask('Remover o cadastro? Os arquivos no disco não são apagados.')) &&
                          (await act(() => api('DELETE', '/api/storage/' + l.id), 'Removido'))
                        )
                          render();
                      },
                    },
                    'Remover cadastro',
                  ),
                ),
            ),
          ),
        )
      : empty('Nenhum local cadastrado. Cadastre o disco onde os bancos e serviços devem guardar dados.'),
  );
}

EXTRA.views.catalog = async parts => {
  const tab = parts[1] || 'apps';
  const tabs = [
    ['apps', 'Catálogo'],
    ['installed', 'Instalados'],
    ['sources', 'Fontes'],
    ['storage', 'Armazenamento'],
  ];
  const body = await ({ apps: tabCatalog, installed: tabInstalled, sources: tabSources, storage: tabStorage }[tab] || tabCatalog)();
  return {
    node: h(
      'div',
      {},
      head('Catálogo', 'Aplicativos e bancos de lojas (Portainer, CasaOS/ZimaOS), instalados no disco que você escolher'),
      h(
        'div',
        { class: 'tabs' },
        tabs.map(([k, l]) => h('a', { href: '#/catalog' + (k === 'apps' ? '' : '/' + k), class: k === tab ? 'on' : '' }, l)),
      ),
      body,
    ),
  };
};
