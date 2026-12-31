/* Central de notificações e o contador do menu. */
import { asError } from '../core/errors';
import { act, api } from '../core/api';
import { fill, h } from '../core/dom';
import { ago, count, safeLink } from '../core/format';
import { icon } from '../core/icons';
import { linked } from '../core/places';
import { EXTRA, S, can, isClient } from '../core/state';
import { ask, btn, empty, head, iconBtn, segments, toast } from '../core/ui';

const when = ts => (ts ? new Date(ts * 1000).toLocaleString('pt-BR', { dateStyle: 'short', timeStyle: 'short' }) : '—');

const SEV = {
  critical: ['failed', 'crítico', 'bad'],
  warning: ['warning', 'atenção', 'warn'],
  success: ['success', 'sucesso', 'check'],
  info: ['info', 'informação', 'info'],
};

const NONE = { unread: 0, critical: 0, warning: 0, attention: 0 };

const IS = { filter: 'all', q: '', items: [] as any[], more: false, counts: NONE };

const dayLabel = ts => {
  const d = new Date(ts * 1000),
    t = new Date(),
    y = new Date(Date.now() - 864e5);
  const same = (x, z) => x.toDateString() === z.toDateString();
  return same(d, t) ? 'Hoje' : same(d, y) ? 'Ontem' : d.toLocaleDateString('pt-BR', { weekday: 'long', day: '2-digit', month: 'long' });
};

/** O número do menu conta só o que pede alguém: falha, alerta e aprovação. O que deu certo fica na lista, sem número. */
const setBadge = (c?) => {
  S.inbox = c || S.inbox || NONE;
  const n = S.inbox.attention,
    text = `${count(n, 'aviso pede', 'avisos pedem')} atenção`;
  document.querySelectorAll('a[data-h="#/inbox"]').forEach(a => {
    let b = a.querySelector<HTMLElement>('.nbadge');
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

let pollT: number | undefined;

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
}).observe(document.getElementById('app')!, { childList: true });

const setRead = async (it, read) => {
  const c = await act(() => api('POST', '/api/inbox/read', { ids: it.ids, unread: !read }));
  if (c) setBadge(c);
};

const opened = new Set<string>(); // listas abertas continuam abertas quando a página se atualiza

/** Título de vários avisos juntos: publicações sem ressalva do mesmo dia, ou o mesmo problema em várias aplicações. */
const titleOf = (it, apps) =>
  it.each && it.event === 'deploy.success'
    ? `${count(it.each.length, 'publicação', 'publicações')} sem problemas`
    : it.title + (apps.length > 1 ? `, em ${apps.length} aplicações` : '');

/** Publica de novo, com a imagem base mais nova, cada aplicação que tem o problema. */
async function updateBase(rows, reload) {
  const names = rows.map(r => r.app_name).join(', ');
  const yes = await ask(
    `Atualizar a imagem base de ${names}? O painel baixa a mais nova e publica de novo. Quem tem ambiente de teste recebe primeiro lá, e fora do horário de publicar a versão espera na fila. Se o Dockerfile pede uma versão fixa e antiga, o aviso volta: troque a versão nele.`,
    { ok: 'Atualizar e publicar' },
  );
  if (!yes) return;
  const failed: string[] = [];
  let queued = 0;
  for (const r of rows) {
    try {
      if ((await api('POST', `/api/apps/${r.app_id}/base-update`)).queued) queued++;
    } catch (e) {
      failed.push(`${r.app_name}: ${asError(e).message}`);
    }
  }
  const started = rows.length - failed.length - queued;
  const done = [
    started && count(started, 'publicação iniciada', 'publicações iniciadas'),
    queued && `${queued} na fila, à espera do horário`,
    ...failed,
  ].filter(Boolean);
  toast(done.join('. '), failed.length > 0);
  reload();
}

function inboxItem(it, reload) {
  const [, lab, ico] = SEV[it.severity] || SEV.info,
    rows = it.each || [it],
    apps = [...new Set(rows.map(r => r.app_name).filter(Boolean))] as string[],
    lk = !it.each && safeLink(it.link),
    quiet = it.read || it.settled_at,
    key = it.problem + (it.settled_at ? ':ok' : '');
  return h(
    'div',
    { class: 'ix ix-' + (it.settled_at ? 'info' : it.severity) + (quiet ? ' read' : '') },
    h('span', { class: 'ixi', title: lab }, icon(ico), h('span', { class: 'sr-only' }, lab)),
    h(
      'div',
      { class: 'ixb' },
      h(
        'div',
        { class: 'ixt' },
        h('b', {}, titleOf(it, apps)),
        !it.each && it.count > 1 && h('span', { class: 'badge b-skipped' }, it.count + '×'),
        apps.length === 1 && h('span', { class: 'badge b-info' }, apps[0]),
        it.settled_at && h('span', { class: 'badge b-success', title: 'Resolvido em ' + when(it.settled_at) }, 'resolvido'),
        !quiet && h('span', { class: 'dot', title: 'não lida' }),
      ),
      apps.length > 1 && h('p', { class: 'ixm' }, apps.join(', ')),
      !it.each && it.body && h('pre', { class: 'ixm' }, it.body),
      it.each &&
        h(
          'details',
          {
            class: 'more',
            open: opened.has(key),
            ontoggle: e => (e.currentTarget.open ? opened.add(key) : opened.delete(key)),
          },
          h('summary', {}, 'Ver cada uma', h('span', { class: 'sr-only' }, ': ' + it.title)),
          h('ul', { class: 'ixeach' }, rows.map(eachRow)),
        ),
      h('div', { class: 'hint', title: when(it.ts) }, (it.each ? 'A mais recente, ' : '') + ago(it.ts)),
    ),
    h(
      'div',
      { class: 'ixf' },
      it.problem === 'imagem-base' && !it.settled_at && can('dev') && btn('Atualizar imagem base', () => updateBase(rows, reload), 'sm'),
      lk && h('a', { class: 'btn sm', href: lk, onclick: () => void (!it.read && setRead(it, true)) }, 'Abrir'),
      iconBtn(
        it.read ? 'mail' : 'check',
        it.read ? 'Marcar como não lida' : 'Marcar como lida',
        () => setRead(it, !it.read).then(reload),
        'sm',
      ),
    ),
  );
}

function eachRow(r) {
  const lk = safeLink(r.link),
    name = r.app_name || r.title;
  return h(
    'li',
    {},
    lk ? h('a', { href: lk }, name) : h('b', {}, name),
    h('span', { class: 'hint', title: when(r.ts) }, ago(r.ts)),
    r.body && h('pre', { class: 'ixm' }, r.body),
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
          // o mesmo número do menu; "Não lidas" inclui o que deu certo e por isso vai sem número
          ['attention', 'Pedem atenção' + (IS.counts.attention ? ` (${IS.counts.attention})` : '')],
          ['unread', 'Não lidas'],
          ['critical', 'Falhas'],
          ['warning', 'Avisos'],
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
        ? IS.items.flatMap(it => {
            const dl = dayLabel(it.ts),
              out: Node[] = [];
            if (dl !== day) {
              day = dl;
              out.push(h('div', { class: 'ixday' }, dl));
            }
            out.push(inboxItem(it, load));
            return out;
          })
        : [
            IS.filter === 'all' && !IS.q
              ? empty('Nada por aqui ainda', 'Quando uma publicação der certo, falhar ou precisar de atenção, avisamos aqui.')
              : empty('Nada neste filtro', 'Escolha outro filtro ou limpe a busca.'),
          ],
      IS.more && h('div', { class: 'row center mt3' }, btn('Carregar mais', loadMore)),
    );
    setBadge(IS.counts);
  };
  async function fetchPage(before?) {
    const qs = new URLSearchParams({ filter: IS.filter, limit: '40' });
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
      toast(asError(e).message, true);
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
  let t: number | undefined;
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
      'Publicações, alertas, backups e Ansible',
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
      'Senhas e tokens são retirados do texto. ',
      !isClient() &&
        linked(
          'Para receber por e-mail, WhatsApp, Telegram ou webhook, ligue um canal em Integrações, Canais de aviso e escolha o que receber em Configurações, Avisos.',
        ),
    ),
  );
  return { node, poll: true, every: 30000 };
};

export { when };
