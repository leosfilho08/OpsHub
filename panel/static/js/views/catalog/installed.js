/* Catálogo: serviços instalados, com o que está sendo instalado agora no topo. */
import { act, api } from '../../core/api.js';
import { fill, h } from '../../core/dom.js';
import { bytes } from '../../core/format.js';
import { render } from '../../core/router.js';
import { can } from '../../core/state.js';
import { ask, badge, btn, empty, field, menu, modal } from '../../core/ui.js';
import { address, openLink, setExpose } from './access.js';
import { bar, describe, follow, installs, openInstall, watch } from './live.js';

const STATE = {
  running: ['success', 'ligado'],
  error: ['failed', 'com erro'],
  absent: ['failed', 'sem container'],
  restarting: ['warning', 'reiniciando'],
};

const again = s => () => act(() => api('POST', `/api/services/${s.id}/action`, { action: 'start' }), 'Ligado').then(r => r && render());

async function reveal(s) {
  if (!(await ask('Mostrar as variáveis (inclui senhas)? Fica registrado na auditoria.'))) return;
  const r = await act(() => api('POST', `/api/services/${s.id}/reveal`, {}));
  if (r)
    modal(
      'Variáveis de ' + s.name,
      h(
        'div',
        { class: 'kv' },
        Object.entries(r.env).flatMap(([k, v]) => [h('div', {}, k), h('div', { class: 'mono' }, v)]),
      ),
    );
}

async function logs(s) {
  const r = await act(() => api('GET', `/api/services/${s.id}/logs`));
  if (r) modal('Registro de ' + s.name, h('pre', { class: 'log' }, r.logs || '(vazio)'));
}

function remove(s) {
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
      if (!(await act(() => api('DELETE', `/api/services/${s.id}${del.checked ? '?delete_data=1' : ''}`), 'Removido'))) return false;
      render();
    },
    'Remover',
  );
}

async function expose(s) {
  const text = s.expose
    ? 'Fechar o acesso pela rede? Só este servidor vai conseguir abrir. O serviço reinicia agora.'
    : 'Liberar para a rede? Qualquer aparelho que alcance este servidor poderá abrir; veja antes se o serviço pede senha. O serviço reinicia agora.';
  if ((await ask(text, { ok: s.expose ? 'Fechar acesso' : 'Liberar' })) && (await setExpose(s, !s.expose))) render();
}

async function move(s) {
  const locs = ((await act(() => api('GET', '/api/storage'))) || []).filter(l => l.ok && !l.temporary && l.id !== (s.storage || {}).id);
  if (!locs.length)
    return modal(
      'Cadastre outro local primeiro',
      h(
        'div',
        {},
        h('p', {}, 'Ainda não há outro disco ou pasta cadastrado para receber os dados.'),
        h(
          'a',
          { class: 'btn pri', href: '#/catalog/storage', onclick: () => document.querySelector('.modal')?.remove() },
          'Cadastrar local',
        ),
      ),
    );
  const pick = h(
    'select',
    {},
    locs.map(l => h('option', { value: l.id }, `${l.name}: ${l.path} (${bytes(l.free)} livres)`)),
  );
  modal(
    'Mudar os dados de ' + (s.title || s.name),
    h(
      'div',
      {},
      field('Novo local', pick),
      h('p', {}, 'O serviço fica desligado durante a cópia e volta sozinho no local novo. Os dados atuais não são apagados.'),
    ),
    async () => {
      const r = await act(() => api('POST', `/api/services/${s.id}/move`, { storage_id: +pick.value }));
      if (!r) return false;
      follow(r.id);
    },
    'Copiar e mudar',
  );
}

function service(s) {
  const [cls, label] = STATE[s.status] || ['skipped', 'desligado'];
  const on = s.status === 'running',
    url = on && address(s),
    title = s.title || s.name;
  const action = (a, msg) => () => act(() => api('POST', `/api/services/${s.id}/action`, { action: a }), msg).then(r => r && render());
  return h(
    'article',
    { class: 'card svc', 'data-name': s.name },
    h(
      'div',
      { class: 'svc-h' },
      h('div', { class: 'cat-av', 'aria-hidden': 'true' }, title.charAt(0).toUpperCase()),
      h('div', { class: 'grow' }, h('h2', {}, title), title !== s.name && h('div', { class: 'muted' }, s.name)),
      badge(cls, label),
    ),
    url && h('a', { class: 'svc-url', href: url, target: '_blank', rel: 'noopener noreferrer' }, url),
    on &&
      s.web &&
      !s.web.ready &&
      h('p', { class: 'hint' }, 'A página ainda não respondeu. Logo depois de instalar, isso pode levar um ou dois minutos.'),
    on && !s.web && !s.domain && h('p', { class: 'hint' }, 'Este serviço não tem página; outros programas usam as portas dele.'),
    h(
      'p',
      { class: 'svc-acc' },
      s.expose ? 'Aberto para a rede.' : 'Só este servidor acessa.',
      can('admin') && h('button', { class: 'linkish', onclick: () => expose(s) }, s.expose ? 'Fechar acesso' : 'Liberar para a rede'),
    ),
    s.temporary &&
      h(
        'div',
        { class: 'note warn' },
        h('b', {}, 'Dados em pasta temporária'),
        h('p', {}, `Estão em ${s.data_base}, e o sistema pode apagar arquivos antigos dali sozinho.`),
        can('admin') && btn('Mudar os dados de local', () => move(s), 'sm'),
      ),
    h(
      'details',
      { class: 'more' },
      h('summary', {}, `Detalhes de ${s.name}`),
      h(
        'div',
        { class: 'kv' },
        h('div', {}, 'Imagem'),
        h('div', { class: 'mono' }, s.image),
        h('div', {}, 'Dados'),
        h('div', { class: 'mono' }, s.data_base || 'volume do Docker'),
        h('div', {}, 'Portas'),
        h(
          'div',
          { class: 'mono' },
          s.ports.length
            ? s.ports.map(p => h('span', { class: 'ln' }, `${p.host_port} → ${p.container_port}/${p.proto} do container`))
            : 'nenhuma',
        ),
      ),
    ),
    can('admin') &&
      h(
        'div',
        { class: 'svc-f' },
        on ? openLink(s, 'pri') : btn('Ligar', again(s), 'pri'),
        h('button', { class: 'btn', onclick: () => logs(s) }, 'Registro'),
        menu(
          'Mais ações de ' + s.name,
          on && h('button', { class: 'btn sm', onclick: action('restart', 'Reiniciado') }, 'Reiniciar'),
          on && h('button', { class: 'btn sm', onclick: action('stop', 'Desligado') }, 'Desligar'),
          h('button', { class: 'btn sm', onclick: () => reveal(s) }, 'Variáveis e senhas'),
          s.storage && h('button', { class: 'btn sm', onclick: () => move(s) }, 'Mudar os dados de local'),
          h('button', { class: 'btn sm dan', onclick: () => remove(s) }, 'Remover'),
        ),
      ),
  );
}

const running = i =>
  h(
    'article',
    { class: 'card svc' },
    h(
      'div',
      { class: 'svc-h' },
      h('div', { class: 'cat-av', 'aria-hidden': 'true' }, i.title.charAt(0).toUpperCase()),
      h('div', { class: 'grow' }, h('h2', {}, i.title), h('div', { class: 'muted' }, i.name)),
      h('b', {}, i.status === 'failed' ? 'falhou' : i.percent + '%'),
    ),
    bar(i),
    h('p', { class: 'hint' }, describe(i)),
    h('div', { class: 'svc-f' }, h('button', { class: 'btn', onclick: () => openInstall(i.id) }, 'Ver andamento')),
  );

export async function tabInstalled() {
  const list = await api('GET', '/api/services');
  const now = h('div', { class: 'grid g2 svc-grid' }),
    ready = h('div', { class: 'grid g2 svc-grid' }, list.map(service));
  watch(now, () => {
    const show = installs().filter(i => i.status !== 'done');
    const held = now.contains(document.activeElement);
    fill(now, show.map(running));
    now.hidden = !show.length;
    // enquanto instala ou muda de local, o serviço aparece uma vez só, no cartão do andamento
    ready.querySelectorAll('.svc').forEach(c => (c.hidden = show.some(i => i.name === c.dataset.name && i.status !== 'cancelled')));
    if (held) now.querySelector('button')?.focus();
  });
  return h(
    'div',
    { 'data-waiting': list.some(s => s.status === 'running' && s.web && !s.web.ready) },
    now,
    list.length ? ready : !installs().some(i => i.status !== 'done') && empty('Nada instalado pelo catálogo ainda.'),
    h(
      'p',
      { class: 'hint' },
      'Não achou? Bancos instalados pelo catálogo ficam em ',
      h('a', { href: '#/databases' }, 'Bancos de dados'),
      ', e aplicativos com vários serviços ficam em ',
      h('a', { href: '#/apps' }, 'Aplicações'),
      '.',
    ),
  );
}
