/* Instalações em andamento: a caixinha no canto (em qualquer tela), a janela com os detalhes e o aviso quando termina. */
import { act, api } from '../../core/api';
import { fill, h } from '../../core/dom';
import { bytes } from '../../core/format';
import { go, render } from '../../core/router';
import { EXTRA, S, can, isClient } from '../../core/state';
import { btn, copy, iconBtn, stepList, toast } from '../../core/ui';
import { openLink } from './access';

const live = i => i.status === 'queued' || i.status === 'running';

let list: any[] = [];
let timer: number | undefined;
let hidden = false; // a pessoa recolheu a caixinha; a próxima instalação traz de volta
const watchers = new Set();

export const installs = () => list;
export const activeFor = itemId => list.find(i => i.item_id === itemId && live(i));

// Fica na lista quem está na tela ou ainda vai entrar nela (nasceu no desenho atual); o resto saiu junto com a tela anterior.
const alive = w => w.el.isConnected || w.drawing === S.seq;

function eachWatcher(fn) {
  for (const w of watchers) alive(w) ? fn(w) : watchers.delete(w);
}

/** Chama `fn` a cada novidade enquanto `el` estiver na tela. */
export function watch(el, fn) {
  eachWatcher(() => {});
  watchers.add({ el, fn, drawing: S.seq });
  fn();
}

const left = p => {
  if (!p.total_known || !p.speed || p.phase !== 'download') return '';
  const s = Math.round((p.total - p.bytes) / p.speed);
  if (s < 3) return '';
  return s < 60 ? `falta cerca de ${s} s` : `faltam cerca de ${Math.round(s / 60)} min`;
};

// "Baixando: 180 MB de 420 MB · 12 MB/s · falta cerca de 20 s"
export function describe(i) {
  const p = i.progress || {};
  if (i.stopping) return 'Cancelando…';
  if (i.status === 'queued') return 'Na fila: espera outra instalação terminar';
  if (i.status === 'done') return { move: 'Dados no local novo', update: 'Na versão mais nova' }[i.kind] || 'Instalado e no ar';
  if (i.status !== 'running') return i.error;
  if (i.step !== 'image' || !p.layers) return p.message ? p.message + '…' : 'Começando…';
  const many = p.count > 1 ? ` (imagem ${p.index} de ${p.count})` : '';
  if (p.phase === 'extract') return `Descompactando${many}. Pode levar alguns minutos…`;
  const size = p.bytes ? (p.total_known ? `${bytes(p.bytes)} de ${bytes(p.total)}` : `${bytes(p.bytes)} até agora`) : 'conectando';
  return [`Baixando${many}: ${size}`, p.speed > 0 && bytes(p.speed) + '/s', left(p)].filter(Boolean).join(' · ');
}

export function bar(i) {
  const loose = i.status === 'running' && (i.progress || {}).unmeasured;
  const state =
    i.status === 'done' ? ' ok' : i.status === 'failed' ? ' bad' : i.status === 'cancelled' ? ' off' : i.status === 'running' ? ' go' : '';
  return h(
    'div',
    {
      class: 'pbar' + state + (loose ? ' loose' : ''),
      role: 'progressbar',
      'aria-label': 'Andamento de ' + i.title,
      'aria-valuemin': '0',
      'aria-valuemax': '100',
      'aria-valuenow': loose ? null : String(i.percent),
    },
    h('i', { style: `width:${loose ? 35 : Math.max(2, i.percent)}%` }),
  );
}

// Instalar, mudar os dados de disco e atualizar usam o mesmo acompanhamento; só as palavras mudam.
const KIND = {
  install: { now: 'Instalando ', done: 'instalado', stop: 'Cancelar instalação', stays: 'a instalação continua' },
  move: { now: 'Mudando os dados de ', done: 'dados no local novo', stop: 'Cancelar', stays: 'a cópia continua' },
  update: { now: 'Atualizando ', done: 'na versão mais nova', stop: 'Cancelar atualização', stays: 'a atualização continua' },
};

/* ---------- consulta ao servidor ---------- */
async function refresh() {
  clearTimeout(timer);
  if (!S.user || !can('admin') || isClient()) {
    list = [];
    drawDock();
    return;
  }
  const before = new Map(list.map(i => [i.id, i.status]));
  try {
    list = await api('GET', '/api/catalog/installs');
  } catch {
    timer = setTimeout(refresh, 8000); // painel reiniciando ou sem rede: continua tentando
    return;
  }
  const ended = list.filter(i => !live(i) && ['queued', 'running'].includes(before.get(i.id)));
  for (const i of ended) {
    if (i.status === 'done') toast(`${i.title}: ${(KIND[i.kind] || KIND.install).done}`);
    if (i.status === 'failed') toast(`${i.title}: não deu certo`, true);
  }
  eachWatcher(w => w.fn());
  drawDock();
  if (ended.length && /^#\/(catalog\/installed|databases)/.test(location.hash) && !document.querySelector('.modal')) render();
  if (list.some(live)) timer = setTimeout(refresh, document.hidden ? 4000 : 1000);
}

EXTRA.ready.push(refresh);
window.addEventListener('hashchange', () => drawDock());
document.addEventListener('visibilitychange', () => !document.hidden && S.user && list.some(live) && refresh());

/* ---------- caixinha no canto ---------- */
let dock: HTMLElement | null = null;
function drawDock() {
  const here = location.hash === '#/catalog/installed'; // esta tela já mostra o andamento
  const show = hidden || here ? [] : list.filter(i => live(i) || i.status === 'failed').slice(0, 3);
  if (!show.length || !S.user) {
    if (dock) dock.remove();
    dock = null;
    document.documentElement.classList.remove('has-dock');
    return;
  }
  if (!dock) {
    dock = h('section', { class: 'dock', 'aria-label': 'Aplicativos em andamento' });
    document.body.append(dock);
    document.documentElement.classList.add('has-dock');
  }
  const focused = dock!.contains(document.activeElement) ? (document.activeElement as HTMLElement).dataset.k : null;
  fill(
    dock,
    h(
      'div',
      { class: 'dock-h' },
      h('b', {}, show.some(live) ? 'Em andamento' : 'Não deu certo'),
      h(
        'button',
        {
          class: 'btn sm',
          'data-k': 'hide',
          title: 'O trabalho continua; veja em Catálogo, Instalados',
          onclick: () => {
            hidden = true;
            drawDock();
          },
        },
        'Ocultar',
      ),
    ),
    show.map(i =>
      h(
        'button',
        { class: 'dock-i', 'data-k': 'i' + i.id, onclick: () => openInstall(i.id) },
        h('span', { class: 'dock-t' }, h('b', {}, i.title), h('span', {}, live(i) ? i.percent + '%' : 'falhou')),
        bar(i),
        h('span', { class: 'dock-s' }, describe(i)),
      ),
    ),
  );
  if (focused) dock!.querySelector<HTMLElement>(`[data-k="${focused}"]`)?.focus();
}

/* ---------- janela com os detalhes ---------- */
const passwords = gen =>
  h(
    'div',
    { class: 'note warn' },
    h('b', {}, 'Senhas criadas para você'),
    h('p', {}, 'Guarde agora. Depois, só um administrador consegue ver, em Instalados, Variáveis.'),
    gen.map(([k, v]) =>
      h(
        'div',
        { class: 'pw' },
        h('span', {}, k),
        h('code', {}, v),
        iconBtn('copy', 'Copiar ' + k, () => copy(v)),
      ),
    ),
  );

function finished(d) {
  const r = d.result,
    gen = Object.entries(r.generated || {});
  return [
    r.moved_to &&
      h(
        'div',
        { class: 'note' },
        h('p', {}, 'Os dados agora estão em ', h('code', {}, r.moved_to), '.'),
        h(
          'p',
          {},
          'A cópia antiga continua em ',
          h('code', {}, r.moved_from),
          '. Quando tiver conferido que está tudo certo, pode apagar essa pasta.',
        ),
      ),
    r.updated_to &&
      h(
        'p',
        {},
        r.same
          ? 'Já era a versão mais nova. Nada mudou.'
          : 'A versão nova está no ar. A cópia feita antes fica em Backups, caso precise voltar os dados.',
      ),
    gen.length > 0 && passwords(gen),
    r.hidden_passwords && h('p', { class: 'hint' }, `As senhas criadas aparecem só para ${d.created_by}, que fez a instalação.`),
    r.kind === 'database' && h('p', {}, 'É um banco integrado: a senha, a URL e o backup ficam em Bancos de dados.'),
  ];
}

export function openInstall(id) {
  document.querySelectorAll('.modal.inst').forEach(m => m.remove());
  const title = h('h2', {}, 'Instalação'),
    top = h('div', {}),
    steps = h('div', {}),
    say = h('p', { class: 'now' }),
    extra = h('div', {}),
    logBox = h('pre', { class: 'log' }),
    foot = h('div', { class: 'row modal-foot mt4 end' });
  const m = h(
    'div',
    { class: 'modal inst' },
    h(
      'div',
      { class: 'card', tabindex: '-1' },
      title,
      top,
      say,
      steps,
      extra,
      h('details', { class: 'more' }, h('summary', {}, 'Ver registro'), logBox),
      foot,
    ),
  );
  const close = () => m.remove();
  let shown = '',
    asked = 0;

  const paint = async d => {
    const words = KIND[d.kind] || KIND.install;
    fill(title, (d.status === 'done' ? 'Pronto: ' : live(d) ? words.now : 'Não terminou: ') + d.title);
    fill(
      top,
      h('div', { class: 'prow' }, bar(d), h('b', {}, d.status === 'running' && (d.progress || {}).unmeasured ? '' : d.percent + '%')),
    );
    fill(say, describe(d));
    say.className = 'now' + (d.status === 'failed' ? ' bad' : '');
    fill(steps, stepList(d.steps));
    fill(logBox, d.log || '(vazio)');
    const key = d.status + d.step + d.stopping;
    if (key === shown) return; // botões só são refeitos quando mudam, para o foco não pular
    shown = key;
    const inside = foot.contains(document.activeElement);
    fill(extra, d.status === 'done' && finished(d));
    fill(foot, await buttons(d));
    if (inside) foot.querySelector<HTMLElement>('.pri')?.focus();
  };

  const buttons = async d => {
    if (live(d))
      return [
        h('p', { class: 'hint' }, `Pode sair desta tela ou fechar o navegador: ${(KIND[d.kind] || KIND.install).stays}.`),
        d.step === 'image' &&
          !d.stopping &&
          h(
            'button',
            { class: 'btn', onclick: () => act(() => api('POST', `/api/catalog/installs/${id}/cancel`)).then(refresh) },
            (KIND[d.kind] || KIND.install).stop,
          ),
        h('button', { class: 'btn pri', 'data-esc': '', onclick: close }, 'Continuar usando o painel'),
      ];
    const dismiss = async to => {
      await act(() => api('DELETE', '/api/catalog/installs/' + id));
      close();
      await refresh();
      if (to) go(to);
    };
    if (d.status !== 'done')
      return [
        h('button', { class: 'btn', 'data-esc': '', onclick: close }, 'Fechar'),
        h(
          'button',
          { class: 'btn', onclick: () => dismiss(location.hash.startsWith('#/catalog') ? location.hash : '') },
          'Descartar aviso',
        ),
        d.ref_kind === 'app' && h('a', { class: 'btn', href: '#/apps/' + d.ref_id, onclick: close }, 'Abrir a aplicação'),
        btn('Tentar de novo', () => act(() => api('POST', `/api/catalog/installs/${id}/retry`)).then(refresh), 'pri'),
      ];
    const place =
      { app: '#/apps/' + d.ref_id, database: '#/databases', service: '#/catalog/installed' }[d.ref_kind] || '#/catalog/installed';
    const svc = d.ref_kind === 'service' && ((await act(() => api('GET', '/api/services'))) || []).find(s => s.id === d.ref_id);
    return [
      h('button', { class: 'btn', 'data-esc': '', onclick: close }, 'Fechar'),
      h(
        'button',
        { class: 'btn' + (svc && svc.web ? '' : ' pri'), onclick: () => dismiss(place) },
        { app: 'Ver a aplicação', database: 'Ver em Bancos de dados' }[d.ref_kind] || 'Ver em Instalados',
      ),
      svc && openLink(svc, 'pri'),
    ];
  };

  document.body.append(m);
  watch(m, async () => {
    const mine = ++asked;
    const d = await api('GET', '/api/catalog/installs/' + id).catch(() => null);
    if (d && mine === asked) paint(d);
  });
}

// Chamado logo depois de pedir uma instalação: mostra a janela e começa a acompanhar.
export async function follow(id) {
  hidden = false;
  openInstall(id);
  await refresh();
}
