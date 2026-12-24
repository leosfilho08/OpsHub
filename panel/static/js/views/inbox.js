/* Central de notificações e o contador do menu. */
import { act, api } from '../core/api.js';
import { fill, h } from '../core/dom.js';
import { ago, safeLink } from '../core/format.js';
import { EXTRA, S, can } from '../core/state.js';
import { ask, btn, empty, head, toast } from '../core/ui.js';

const when = ts => (ts ? new Date(ts * 1000).toLocaleString('pt-BR', { dateStyle: 'short', timeStyle: 'short' }) : '—');

const SEV = {
  critical: ['failed', 'crítico', '✖'],
  warning: ['warning', 'atenção', '!'],
  success: ['success', 'sucesso', '✓'],
  info: ['info', 'info', 'i'],
};

const IS = { filter: 'all', q: '', items: [], more: false, counts: { unread: 0, critical: 0, warning: 0 } };

const dayLabel = ts => {
  const d = new Date(ts * 1000),
    t = new Date(),
    y = new Date(Date.now() - 864e5);
  const same = (x, z) => x.toDateString() === z.toDateString();
  return same(d, t) ? 'Hoje' : same(d, y) ? 'Ontem' : d.toLocaleDateString('pt-BR', { weekday: 'long', day: '2-digit', month: 'long' });
};

const setBadge = c => {
  S.inbox = c || S.inbox || { unread: 0, critical: 0, warning: 0 };
  document.querySelectorAll('a[data-h="#/inbox"]').forEach(a => {
    let b = a.querySelector('.nbadge');
    if (!b) {
      b = h('em', { class: 'nbadge' });
      a.append(b);
    }
    b.textContent = S.inbox.unread > 99 ? '99+' : String(S.inbox.unread);
    b.hidden = !S.inbox.unread;
    b.classList.toggle('crit', S.inbox.critical > 0);
    b.setAttribute('aria-label', `${S.inbox.unread} não lidas`);
  });
  document.title = (S.inbox.unread ? `(${S.inbox.unread}) ` : '') + document.title.replace(/^\(\d+\)\s*/, '');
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

function inboxItem(it, reload) {
  const [, lab, ico] = SEV[it.severity] || SEV.info,
    lk = safeLink(it.link);
  const row = h(
    'div',
    { class: 'ix ix-' + it.severity + (it.read ? ' read' : '') },
    h('span', { class: 'ixi', title: lab }, ico),
    h(
      'div',
      { class: 'ixb' },
      h(
        'div',
        { class: 'ixt' },
        h('b', {}, it.title),
        it.count > 1 && h('span', { class: 'badge b-skipped' }, it.count + '×'),
        it.app_name && h('span', { class: 'badge b-info' }, it.app_name),
        !it.read && h('span', { class: 'dot', title: 'não lida' }),
      ),
      it.body && h('pre', { class: 'ixm' }, it.body),
      h(
        'div',
        { class: 'ixf' },
        h('span', { class: 'muted' }, ago(it.ts) + ' · ' + when(it.ts)),
        lk &&
          h(
            'a',
            {
              class: 'btn sm pri',
              href: lk,
              onclick: () => {
                if (!it.read)
                  api('POST', '/api/inbox/read', { ids: [it.id] })
                    .then(c => setBadge(c))
                    .catch(() => 0);
              },
            },
            'Abrir',
          ),
        h(
          'button',
          {
            class: 'btn sm',
            onclick: async () => {
              const c = await act(() => api('POST', '/api/inbox/read', { ids: [it.id], unread: it.read }));
              if (c) {
                setBadge(c);
                reload();
              }
            },
          },
          it.read ? 'Marcar como não lida' : 'Marcar como lida',
        ),
      ),
    ),
  );
  return row;
}

EXTRA.views.inbox = async () => {
  const list = h('div', { class: 'ixlist' });
  const tabs = h('div', { class: 'seg ixtabs', role: 'tablist' });
  const paint = () => {
    fill(
      tabs,
      [
        ['all', 'Todas'],
        ['unread', 'Não lidas' + (IS.counts.unread ? ` (${IS.counts.unread})` : '')],
        ['critical', 'Falhas'],
        ['warning', 'Atenção'],
        ['success', 'Sucessos'],
        ['info', 'Informações'],
      ].map(([k, l]) =>
        h(
          'button',
          {
            class: IS.filter === k ? 'on' : '',
            role: 'tab',
            'aria-selected': String(IS.filter === k),
            onclick: () => {
              IS.filter = k;
              load();
            },
          },
          l,
        ),
      ),
    );
    let day = '';
    fill(
      list,
      IS.items.length
        ? IS.items.flatMap(it => {
            const dl = dayLabel(it.ts),
              out = [];
            if (dl !== day) {
              day = dl;
              out.push(h('div', { class: 'ixday' }, dl));
            }
            out.push(inboxItem(it, load));
            return out;
          })
        : [
            empty(
              IS.filter === 'all' && !IS.q
                ? 'Nada por aqui ainda. Quando um pipeline passar, falhar ou precisar de atenção, avisamos aqui.'
                : 'Nenhuma notificação neste filtro.',
            ),
          ],
      IS.more && h('div', { class: 'row', style: 'justify-content:center;margin-top:10px' }, btn('Carregar mais', loadMore)),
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
    style: 'max-width:260px',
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
    h(
      'div',
      { class: 'row', style: 'margin-bottom:12px;flex-wrap:wrap' },
      tabs,
      q,
      h('span', { class: 'muted' }, IS.counts.critical ? `${IS.counts.critical} falha(s) sem leitura` : ''),
    ),
    h('div', { class: 'card' }, list),
    h(
      'p',
      { class: 'muted' },
      'O texto é filtrado para não mostrar senhas ou tokens. Abrir uma notificação só leva à tela correspondente; nada é executado por isso. Webhooks, e-mail e WhatsApp continuam em Configurações → Notificações.',
    ),
  );
  return { node, poll: true, every: 30000 };
};

export { when };
