/* Catálogo: serviços instalados, com o que está sendo instalado agora no topo. */
import { act, api } from '../../core/api';
import { appLogo } from '../../core/app-logo';
import { fill, h } from '../../core/dom';
import { APP_STATE, bytes, count, ENGINES } from '../../core/format';
import { render } from '../../core/router';
import { can } from '../../core/state';
import { alertBox, ask, badge, btn, divider, empty, field, item, menu, modal, toast } from '../../core/ui';
import { STATE as DB_STATE } from '../databases/page';
import { browseFiles } from '../files';
import { addPlace } from '../storage';
import { address, atServer, openAt, openLink, setExpose } from './access';
import { bar, describe, follow, installs, openInstall, watch } from './live';

const STATE = {
  running: ['success', 'no ar'],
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
        Object.entries(r.env).flatMap(([k, v]: [string, any]) => [h('div', {}, k), h('div', { class: 'mono' }, v)]),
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
      h('div', {}, h('p', {}, 'Ainda não há outro disco ou pasta cadastrado para receber os dados.')),
      () => void addPlace(() => move(s)),
      'Escolher a pasta',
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

async function update(s) {
  const why = !s.update
    ? 'O painel baixa de novo a versão instalada e troca se ela tiver mudado.'
    : s.update === s.image
      ? 'Esta versão recebeu correções desde que você instalou.'
      : `Hoje está em ${s.image} e vai para ${s.update}.`;
  const ok = await ask(
    `Atualizar ${s.title || s.name}? ${why} Os dados são copiados antes, e o serviço fica fora do ar durante a troca. Se a versão nova não ligar, a anterior volta sozinha.`,
    { ok: 'Atualizar' },
  );
  const r = ok && (await act(() => api('POST', `/api/services/${s.id}/update`)));
  if (r) follow(r.id);
}

async function lookForUpdates() {
  const r = await act(() => api('POST', '/api/services/updates'));
  if (!r) return;
  const failed = r.unknown ? ` Não deu para conferir ${r.unknown}.` : '';
  toast((r.found ? (r.found === 1 ? 'Há 1 atualização.' : `Há ${r.found} atualizações.`) : 'Nenhuma versão nova.') + failed);
  render();
}

function service(s) {
  const [cls, label] = STATE[s.status] || (s.wanted ? ['failed', 'fora do ar'] : ['skipped', 'desligado']);
  const on = s.status === 'running',
    url = on && address(s),
    title = s.title || s.name,
    admin = can('admin');
  const action = (a, msg) => () => act(() => api('POST', `/api/services/${s.id}/action`, { action: a }), msg).then(r => r && render());
  const about = url
    ? h('a', { class: 'svc-url', href: url, target: '_blank', rel: 'noopener noreferrer' }, url)
    : h('span', { class: 'hint' }, on && !s.web && !s.domain ? 'Sem página própria; outros programas usam as portas dele' : s.name);
  return h(
    'article',
    { class: 'it svc', 'data-name': s.name },
    h(
      'div',
      { class: 'it-h' },
      appLogo(title, s.logo),
      h('div', { class: 'grow' }, h('h2', { class: 'm0' }, title), about),
      h(
        'div',
        { class: 'row' },
        badge(cls, label),
        s.update && on && badge('info', 'versão nova'),
        s.expose && badge('warning', 'aberto na rede'),
        admin && (on ? openLink(s) : btn('Ligar', again(s))),
        admin &&
          menu(
            'Mais ações de ' + s.name,
            item('logs', 'Ver registro', () => logs(s)),
            item('eye', 'Variáveis e senhas', () => reveal(s)),
            item('globe', s.expose ? 'Fechar acesso pela rede' : 'Liberar para a rede', () => expose(s)),
            on && item('upload', s.update ? 'Atualizar para a versão nova' : 'Atualizar', () => update(s)),
            s.has_files && item('logs', 'Arquivos', () => browseFiles('service', s.id)),
            s.storage && item('download', 'Mudar os dados de local', () => move(s)),
            divider(),
            on && item('refresh', 'Reiniciar', action('restart', 'Reiniciado')),
            on && item('stop', 'Desligar', action('stop', 'Desligado'), { danger: true }),
            item('trash', 'Remover', () => remove(s), { danger: true }),
          ),
      ),
    ),
    h(
      'div',
      { class: 'it-b' },
      on &&
        s.web &&
        !s.web.ready &&
        h('p', { class: 'hint' }, 'A página ainda não respondeu. Logo depois de instalar, isso pode levar um ou dois minutos.'),
      s.temporary &&
        h(
          'div',
          { class: 'mb3' },
          alertBox(
            'warn',
            'Dados em pasta temporária',
            `Estão em ${s.data_base}, e o sistema pode apagar arquivos antigos dali sozinho.`,
            admin && btn('Mudar os dados de local', () => move(s), 'sm'),
          ),
        ),
      h(
        'details',
        { class: 'more' },
        h('summary', {}, 'Detalhes'),
        h(
          'div',
          { class: 'kv' },
          h('div', {}, 'Acesso'),
          h('div', {}, s.expose ? 'aberto para a rede' : 'só este servidor'),
          h('div', {}, 'Imagem'),
          h('div', { class: 'mono wrap' }, s.image),
          h('div', {}, 'Dados'),
          h('div', { class: 'mono wrap' }, s.data_base || 'volume do Docker'),
          h('div', {}, 'Portas'),
          h(
            'div',
            { class: 'mono' },
            s.ports.length
              ? s.ports.map(p => h('span', { class: 'ln' }, `${p.host_port} para ${p.container_port}/${p.proto} do container`))
              : 'nenhuma',
          ),
        ),
      ),
    ),
  );
}

// Aplicativo com vários serviços ou banco integrado: aparece aqui e é cuidado na página dele.
function elsewhere(x) {
  const app = x.kind === 'app';
  const [cls, label] = app ? APP_STATE[x.state] : [x.state === 'running' ? 'success' : 'failed', DB_STATE[x.state] || x.state];
  const url = app && x.state !== 'stopped' && (atServer() || !/^https?:\/\/127\./.test(x.url)) ? x.url : '';
  const what = app ? count(x.services, 'serviço', 'serviços') : ENGINES[x.engine] || x.engine;
  return h(
    'article',
    { class: 'it svc', 'data-name': x.name },
    h(
      'div',
      { class: 'it-h' },
      appLogo(x.title, x.logo),
      h(
        'div',
        { class: 'grow' },
        h('h2', { class: 'm0' }, x.title),
        url
          ? h('a', { class: 'svc-url', href: url, target: '_blank', rel: 'noopener noreferrer' }, url)
          : h('span', { class: 'hint' }, `${x.name} · ${what}`),
      ),
      h(
        'div',
        { class: 'row' },
        badge(cls, label),
        url && openAt(url, x.title),
        h('a', { class: 'btn', href: (app ? '#/apps/' : '#/databases/') + x.id }, app ? 'Ver a aplicação' : 'Ver o banco'),
      ),
    ),
  );
}

// O andamento é redesenhado a cada segundo; o logo fica o mesmo para não piscar.
const logos = new Map();
const logoOf = i => logos.get(i.id) || logos.set(i.id, appLogo(i.title, i.logo)).get(i.id);

const running = i =>
  h(
    'article',
    { class: 'it svc' },
    h(
      'div',
      { class: 'it-h' },
      logoOf(i),
      h('div', { class: 'grow' }, h('h2', { class: 'm0' }, i.title), h('div', { class: 'hint mb2' }, describe(i)), bar(i)),
      h(
        'div',
        { class: 'row' },
        i.status === 'failed' ? badge('failed', 'falhou') : h('b', {}, i.percent + '%'),
        h('button', { type: 'button', class: 'btn', onclick: () => openInstall(i.id) }, 'Ver andamento'),
      ),
    ),
  );

export async function tabInstalled() {
  const [list, others] = await Promise.all([api('GET', '/api/services'), api('GET', '/api/catalog/installed')]);
  const now = h('div', { class: 'items mb4' }),
    ready = h('div', { class: 'items' }, [list.map(service), others.map(elsewhere)]);
  watch(now, () => {
    const show = installs().filter(i => i.status !== 'done');
    const held = now.contains(document.activeElement);
    fill(now, show.map(running));
    now.hidden = !show.length;
    // enquanto instala ou muda de local, o serviço aparece uma vez só, no cartão do andamento
    ready
      .querySelectorAll<HTMLElement>('.svc')
      .forEach(c => (c.hidden = show.some(i => i.name === c.dataset.name && i.status !== 'cancelled')));
    if (held) now.querySelector('button')?.focus();
  });
  return h(
    'div',
    {
      'data-waiting':
        list.some(s => s.status === 'running' && s.web && !s.web.ready) ||
        others.some(x => ['running', 'checking'].includes(x.state) && x.kind === 'app'),
    },
    can('admin') && list.length > 0 && h('div', { class: 'row end mb3' }, btn('Procurar atualizações', lookForUpdates, 'sm')),
    now,
    list.length || others.length
      ? ready
      : !installs().some(i => i.status !== 'done') &&
          empty(
            'Nada instalado pelo catálogo ainda',
            'Escolha um aplicativo ou banco.',
            h('a', { class: 'btn pri', href: '#/catalog' }, 'Abrir catálogo'),
          ),
  );
}
