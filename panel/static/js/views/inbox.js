/* Central de notificações e o contador do menu. */
import { act, api } from '../core/api.js';
import { fill, h } from '../core/dom.js';
import { ago, count, safeLink } from '../core/format.js';
import { icon } from '../core/icons.js';
import { EXTRA, S, can } from '../core/state.js';
import { ask, btn, empty, head, iconBtn, segments, toast } from '../core/ui.js';

const when = ts => (ts ? new Date(ts * 1000).toLocaleString('pt-BR', { dateStyle: 'short', timeStyle: 'short' }) : '—');

const SEV = {
  critical: ['failed', 'crítico', 'bad'],
  warning: ['warning', 'atenção', 'warn'],
  success: ['success', 'sucesso', 'check'],
  info: ['info', 'informação', 'info'],
};

const NONE = { unread: 0, critical: 0, warning: 0, attention: 0 };

const IS = { filter: 'all', q: '', items: [], more: false, counts: NONE };

const dayLabel = ts => {
  const d = new Date(ts * 1000),
    t = new Date(),
    y = new Date(Date.now() - 864e5);
  const same = (x, z) => x.toDateString() === z.toDateString();
  return same(d, t) ? 'Hoje' : same(d, y) ? 'Ontem' : d.toLocaleDateString('pt-BR', { weekday: 'long', day: '2-digit', month: 'long' });
};

/** O número do menu conta só o que pede alguém: falha, alerta e aprovação. O que deu certo fica na lista, sem número. */
const setBadge = c => {
  S.inbox = c || S.inbox || NONE;
  const n = S.inbox.attention,
    text = `${count(n, 'aviso pede', 'avisos pedem')} atenção`;
  document.querySelectorAll('a[data-h="#/inbox"]').forEach(a => {
    let b = a.querySelector('.nbadge');
    if (!b) {
      b = h('em', { class: 'nbadge' });
      a.append(b);
    }
    b.textContent = n > 99 ? '99+' : String(n);
    b.hidden = !n;
    b.classList.toggle('crit', S.inbox.critical > 0);
    b.setAttribute('aria-label', text);
    b.title = text;
  });
  document.title = (n ? `(${n}) ` : '') + document.title.replace(/^\(\d+\)\s*/, '');
};

let pollT = null;

async function pollCount() {
  if (!S.user) {
    S.inboxOn = false;
    return;
  }
  if (!document.hidden) {
    try {
      setBadge(await api('GET', '/api/inbox/count'));
    } catch {
      /* sem rede: tenta de novo depois */
    }
  }
  clearTimeout(pollT);
  pollT = setTimeout(pollCount, 45000);
}

const startBadge = () => {
  if (S.user && !S.inboxOn) {
    S.inboxOn = true;
    setTimeout(() => {
      setBadge();
      pollCount();
    }, 400);
    document.addEventListener('visibilitychange', () => {
      if (!document.hidden) pollCount();
    });
  }
};

new MutationObserver(() => {
  if (document.querySelector('#nav')) {
    startBadge();
    setBadge();
  }
}).observe(document.getElementById('app'), { childList: true });

const setRead = async (it, read) => {
  const c = await act(() => api('POST', '/api/inbox/read', { ids: [it.id], unread: !read }));
  if (c) setBadge(c);
};

function inboxItem(it, reload) {
  const [, lab, ico] = SEV[it.severity] || SEV.info,
    lk = safeLink(it.link),
    quiet = it.read || it.settled_at;
  const row = h(
    'div',
    { class: 'ix ix-' + (it.settled_at ? 'info' : it.severity) + (quiet ? ' read' : '') },
    h('span', { class: 'ixi', title: lab }, icon(ico), h('span', { class: 'sr-only' }, lab)),
    h(
      'div',
      { class: 'ixb' },
      h(
        'div',
        { class: 'ixt' },
        h('b', {}, it.title),
        it.count > 1 && h('span', { class: 'badge b-skipped' }, it.count + '×'),
        it.app_name && h('span', { class: 'badge b-info' }, it.app_name),
        it.settled_at && h('span', { class: 'badge b-success', title: 'Resolvido em ' + when(it.settled_at) }, 'resolvido'),
        !quiet && h('span', { class: 'dot', title: 'não lida' }),
      ),
      it.body && h('pre', { class: 'ixm' }, it.body),
      h('div', { class: 'hint', title: when(it.ts) }, ago(it.ts)),
    ),
    h(
      'div',
      { class: 'ixf' },
      lk && h('a', { class: 'btn sm', href: lk, onclick: () => void (!it.read && setRead(it, true)) }, 'Abrir'),
      iconBtn(
        it.read ? 'mail' : 'check',
        it.read ? 'Marcar como não lida' : 'Marcar como lida',
        () => setRead(it, !it.read).then(reload),
        'sm',
      ),
    ),
  );
  return row;
}

// ── avisos iguais do mesmo dia viram um só ──
const reasonOf = it =>
  it.event === 'deploy.attention' ? ((it.body || '').match(/^Precisa de atenção: (.+?)(?: \(passou.*)?$/m) || [])[1] : '';

/** Junta as publicações do mesmo dia com a mesma ressalva. Falha nunca entra: cada uma continua na sua linha. */
function grouped(items) {
  const out = [],
    open = new Map();
  for (const it of items) {
    const why = reasonOf(it),
      key = why && `${dayLabel(it.ts)}|${why}`;
    if (!key) out.push([it]);
    else if (open.has(key)) open.get(key).push(it);
    else {
      open.set(key, [it]);
      out.push(open.get(key));
    }
  }
  return out;
}

const opened = new Set(); // grupos abertos continuam abertos quando a lista se atualiza

function inboxGroup(list, reload) {
  const why = reasonOf(list[0]),
    fresh = list.filter(it => !it.read && !it.settled_at),
    key = `${dayLabel(list[0].ts)}|${why}`,
    apps = [...new Set(list.map(it => it.app_name).filter(Boolean))];
  return h(
    'div',
    { class: 'ix ix-warning' + (fresh.length ? '' : ' read') },
    h('span', { class: 'ixi', title: 'atenção' }, icon('warn'), h('span', { class: 'sr-only' }, 'atenção')),
    h(
      'div',
      { class: 'ixb' },
      h(
        'div',
        { class: 'ixt' },
        h('b', {}, `${count(list.length, 'publicação', 'publicações')} com a mesma ressalva: ${why}`),
        fresh.length > 0 && h('span', { class: 'dot', title: 'não lida' }),
      ),
      h('p', { class: 'ixm' }, 'Tudo foi publicado, mas esta etapa terminou com avisos. ' + (apps.length ? `Em ${apps.join(', ')}.` : '')),
      h(
        'details',
        {
          class: 'more',
          open: opened.has(key),
          ontoggle: e => (e.currentTarget.open ? opened.add(key) : opened.delete(key)),
        },
        h('summary', {}, `Ver as ${list.length} publicações`, h('span', { class: 'sr-only' }, ' com a ressalva ' + why)),
        list.map(it => inboxItem(it, reload)),
      ),
      h('div', { class: 'hint', title: when(list[0].ts) }, 'A mais recente, ' + ago(list[0].ts)),
    ),
    h(
      'div',
      { class: 'ixf' },
      fresh.length > 0 &&
        iconBtn(
          'check',
          'Marcar todas do grupo como lidas',
          async () => {
            const c = await act(() => api('POST', '/api/inbox/read', { ids: fresh.map(it => it.id), unread: false }));
            if (c) reload();
          },
          'sm',
        ),
    ),
  );
}

EXTRA.views.inbox = async () => {
  const list = h('div', { class: 'ixlist' });
  const tabs = h('div', {});
  const paint = () => {
    fill(
      tabs,
      segments(
        'Mostrar',
        [
          ['all', 'Todas'],
          ['unread', 'Não lidas' + (IS.counts.unread ? ` (${IS.counts.unread})` : '')],
          ['critical', 'Falhas'],
          ['warning', 'Atenção'],
          ['success', 'Sucessos'],
          ['info', 'Informações'],
        ],
        IS.filter,
        k => {
          IS.filter = k;
          load();
        },
      ),
    );
    let day = '';
    fill(
      list,
      IS.items.length
        ? grouped(IS.items).flatMap(list => {
            const it = list[0];
            const dl = dayLabel(it.ts),
              out = [];
            if (dl !== day) {
              day = dl;
              out.push(h('div', { class: 'ixday' }, dl));
            }
            out.push(list.length > 1 ? inboxGroup(list, load) : inboxItem(it, load));
            return out;
          })
        : [
            IS.filter === 'all' && !IS.q
              ? empty('Nada por aqui ainda', 'Quando um pipeline passar, falhar ou precisar de atenção, avisamos aqui.')
              : empty('Nada neste filtro', 'Escolha outro filtro ou limpe a busca.'),
          ],
      IS.more && h('div', { class: 'row center mt3' }, btn('Carregar mais', loadMore)),
    );
    setBadge(IS.counts);
  };
  async function fetchPage(before) {
    const qs = new URLSearchParams({ filter: IS.filter, limit: 40 });
    if (IS.q) qs.set('q', IS.q);
    if (before) qs.set('before', before);
    return api('GET', '/api/inbox?' + qs);
  }
  async function load() {
    try {
      const r = await fetchPage();
      IS.items = r.items;
      IS.more = r.more;
      IS.counts = r.counts;
      paint();
    } catch (e) {
      toast(e.message, true);
    }
  }
  async function loadMore() {
    const r = await act(() => fetchPage(IS.items[IS.items.length - 1].id));
    if (r) {
      IS.items = IS.items.concat(r.items);
      IS.more = r.more;
      IS.counts = r.counts;
      paint();
    }
  }
  const q = h('input', {
    type: 'search',
    placeholder: 'Buscar nas notificações',
    value: IS.q,
    'aria-label': 'Buscar',
  });
  let t = null;
  q.oninput = () => {
    clearTimeout(t);
    t = setTimeout(() => {
      IS.q = q.value.trim();
      load();
    }, 300);
  };
  const r = await fetchPage();
  IS.items = r.items;
  IS.more = r.more;
  IS.counts = r.counts;
  paint();
  const node = h(
    'div',
    {},
    head(
      'Notificações',
      'Pipelines que passaram, falharam ou precisam de atenção, alertas, backups e Ansible',
      btn('Marcar todas como lidas', async () => {
        const c = await act(() => api('POST', '/api/inbox/read', { all: true }));
        if (c) {
          setBadge(c);
          load();
        }
      }),
      can('admin') &&
        btn(
          'Limpar tudo',
          async () => {
            if (
              (await ask('Apagar todas as notificações de todos os usuários?')) &&
              (await act(() => api('DELETE', '/api/inbox'), 'Notificações apagadas'))
            )
              load();
          },
          'dan',
        ),
    ),
    h('div', { class: 'dt-bar' }, tabs, h('div', { class: 'search' }, icon('search'), q)),
    list,
    h(
      'p',
      { class: 'hint mt5' },
      'Senhas e tokens são retirados do texto. Para receber por e-mail, WhatsApp, Telegram ou webhook, ligue um canal em ',
      h('a', { href: '#/integrations/canais' }, 'Integrações, Canais de aviso'),
      ' e escolha o que receber em ',
      h('a', { href: '#/settings/avisos' }, 'Configurações, Avisos'),
      '.',
    ),
  );
  return { node, poll: true, every: 30000 };
};

export { when };
