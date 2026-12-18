/* Central de notificações, ferramentas de log do pipeline, teste de conexão do repositório e Ansible gráfico.
   Tudo que vem do servidor é inserido como TEXTO (h() cria nós de texto): nenhuma notificação, log ou valor vira HTML. */
(function () {
'use strict';
const { h, api, act, toast, badge, can, go, render, ago, dur, empty, head, field, S, EXTRA, modal } = window.TB;
const fill = (el, ...kids) => { el.replaceChildren(); kids.flat(9).forEach(c => c != null && c !== false && el.append(c.nodeType ? c : document.createTextNode(String(c)))); return el; };
const btn = (t, fn, cls, extra) => h('button', { class: 'btn ' + (cls || ''), onclick: fn, ...(extra || {}) }, t);
const when = (ts) => ts ? new Date(ts * 1000).toLocaleString('pt-BR', { dateStyle: 'short', timeStyle: 'short' }) : '—';
const safeLink = (l) => /^#\/(?!.*\.\.)[A-Za-z0-9/_.-]{0,120}$/.test(l || '') ? l : '';
const copy = async (t) => { try { await navigator.clipboard.writeText(t); toast('Copiado'); } catch { toast('Não foi possível copiar', true); } };
const save = (name, text) => { const a = document.createElement('a'); a.href = URL.createObjectURL(new Blob([text], { type: 'text/plain' })); a.download = name; a.click(); setTimeout(() => URL.revokeObjectURL(a.href), 2000); };

// ================================================================== LOG DO PIPELINE: copiar, baixar, só erros
EXTRA.logTools = (d, getStage, logEl) => {
  const full = () => { const s = getStage(); return s ? (s.log || '') : ''; };
  const errLines = () => full().split('\n').filter(l => /error|erro|fatal|failed|falh|denied|negad|timed out|✘|✖|traceback|exception/i.test(l)).join('\n') || '(nenhuma linha de erro)';
  let only = false;
  const toggle = h('button', { class: 'btn sm', 'aria-pressed': 'false', onclick: () => { only = !only; toggle.textContent = only ? 'Mostrar log completo' : 'Só linhas de erro'; toggle.setAttribute('aria-pressed', String(only)); if (only) logEl.dataset.filtered = '1'; else delete logEl.dataset.filtered; logEl.textContent = only ? errLines() : (full() || '(sem saída)'); } }, 'Só linhas de erro');
  return h('div', { class: 'row logtools' }, h('span', { class: 'muted' }, 'Log da etapa selecionada · segredos já vêm mascarados'), toggle,
    btn('Copiar', () => copy(only ? errLines() : full()), 'sm'),
    btn('Baixar .txt', () => { const s = getStage(); save(`pipeline-${d.id}-${s ? s.name : 'log'}.txt`, full()); }, 'sm'),
    btn('Baixar tudo', () => save(`pipeline-${d.id}.txt`, d.stages.map(s => `===== ${s.label || s.name} (${s.status}) =====\n${s.log || ''}`).join('\n\n')), 'sm'));
};

// ================================================================== TESTE DE CONEXÃO DO REPOSITÓRIO
EXTRA.netCheck = async (a, b) => {
  b.disabled = true; const old = b.textContent; b.textContent = 'Testando…';
  const r = await act(() => api('POST', `/api/apps/${a.id}/net-check`));
  b.disabled = false; b.textContent = old;
  if (!r) return;
  modal('Teste de conexão — ' + r.host, h('div', {},
    h('table', {}, h('thead', {}, h('tr', {}, ['Teste', 'Resultado', 'Detalhe'].map(x => h('th', {}, x)))), h('tbody', {}, r.steps.map(s => h('tr', {}, h('td', {}, s.label), h('td', {}, badge(s.ok ? 'success' : 'failed', s.ok ? 'ok' : 'falhou')), h('td', { class: 'mono muted' }, s.detail))))),
    r.proxies.length ? h('div', { style: 'margin-top:12px' }, h('b', {}, 'Proxy configurado nesta máquina'), h('table', {}, h('thead', {}, h('tr', {}, ['Onde', 'Valor (senha oculta)', 'O nome resolve?'].map(x => h('th', {}, x)))), h('tbody', {}, r.proxies.map(p => h('tr', {}, h('td', {}, p.source), h('td', { class: 'mono' }, p.value), h('td', {}, p.resolves === null ? '—' : badge(p.resolves ? 'success' : 'failed', p.resolves ? 'sim' : 'NÃO'))))))) : h('p', { class: 'muted' }, 'Nenhum proxy configurado.'),
    h('div', { class: 'card ' + (r.steps.every(s => s.ok) ? 'okbox' : 'warnbox'), style: 'margin-top:12px' }, h('b', {}, r.verdict), r.advice.length ? h('ol', {}, r.advice.map(x => h('li', {}, x))) : null)));
};

// ================================================================== NOTIFICAÇÕES
const SEV = { critical: ['failed', 'crítico', '✖'], warning: ['warning', 'atenção', '!'], success: ['success', 'sucesso', '✓'], info: ['info', 'info', 'i'] };
const IS = { filter: 'all', q: '', items: [], more: false, counts: { unread: 0, critical: 0, warning: 0 } };
const dayLabel = (ts) => { const d = new Date(ts * 1000), t = new Date(), y = new Date(Date.now() - 864e5); const same = (x, z) => x.toDateString() === z.toDateString(); return same(d, t) ? 'Hoje' : same(d, y) ? 'Ontem' : d.toLocaleDateString('pt-BR', { weekday: 'long', day: '2-digit', month: 'long' }); };
const setBadge = (c) => {
  S.inbox = c || S.inbox || { unread: 0, critical: 0, warning: 0 };
  document.querySelectorAll('a[data-h="#/inbox"]').forEach(a => {
    let b = a.querySelector('.nbadge'); if (!b) { b = h('em', { class: 'nbadge' }); a.append(b); }
    b.textContent = S.inbox.unread > 99 ? '99+' : String(S.inbox.unread); b.hidden = !S.inbox.unread; b.classList.toggle('crit', S.inbox.critical > 0);
    b.setAttribute('aria-label', `${S.inbox.unread} não lidas`);
  });
  document.title = (S.inbox.unread ? `(${S.inbox.unread}) ` : '') + document.title.replace(/^\(\d+\)\s*/, '');
};
let pollT = null;
async function pollCount() {
  if (!S.user) { S.inboxOn = false; return; }
  if (!document.hidden) { try { setBadge(await api('GET', '/api/inbox/count')); } catch { /* sem rede: tenta de novo depois */ } }
  clearTimeout(pollT); pollT = setTimeout(pollCount, 45000);
}
const startBadge = () => { if (S.user && !S.inboxOn) { S.inboxOn = true; setTimeout(() => { setBadge(); pollCount(); }, 400); document.addEventListener('visibilitychange', () => { if (!document.hidden) pollCount(); }); } };
new MutationObserver(() => { if (document.querySelector('#nav')) { startBadge(); setBadge(); } }).observe(document.getElementById('app'), { childList: true });

function inboxItem(it, reload) {
  const [cls, lab, ico] = SEV[it.severity] || SEV.info, lk = safeLink(it.link);
  const row = h('div', { class: 'ix ix-' + it.severity + (it.read ? ' read' : '') },
    h('span', { class: 'ixi', title: lab }, ico),
    h('div', { class: 'ixb' },
      h('div', { class: 'ixt' }, h('b', {}, it.title), it.count > 1 && h('span', { class: 'badge b-skipped' }, it.count + '×'), it.app_name && h('span', { class: 'badge b-info' }, it.app_name), !it.read && h('span', { class: 'dot', title: 'não lida' })),
      it.body && h('pre', { class: 'ixm' }, it.body),
      h('div', { class: 'ixf' }, h('span', { class: 'muted' }, ago(it.ts) + ' · ' + when(it.ts)),
        lk && h('a', { class: 'btn sm pri', href: lk, onclick: () => { if (!it.read) api('POST', '/api/inbox/read', { ids: [it.id] }).then(c => setBadge(c)).catch(() => 0); } }, 'Abrir'),
        h('button', { class: 'btn sm', onclick: async () => { const c = await act(() => api('POST', '/api/inbox/read', { ids: [it.id], unread: it.read })); if (c) { setBadge(c); reload(); } } }, it.read ? 'Marcar como não lida' : 'Marcar como lida'))));
  return row;
}

EXTRA.views.inbox = async () => {
  const list = h('div', { class: 'ixlist' });
  const tabs = h('div', { class: 'seg ixtabs', role: 'tablist' });
  const paint = () => {
    fill(tabs, [['all', 'Todas'], ['unread', 'Não lidas' + (IS.counts.unread ? ` (${IS.counts.unread})` : '')], ['critical', 'Falhas'], ['warning', 'Atenção'], ['success', 'Sucessos'], ['info', 'Informações']].map(([k, l]) => h('button', { class: IS.filter === k ? 'on' : '', role: 'tab', 'aria-selected': String(IS.filter === k), onclick: () => { IS.filter = k; load(); } }, l)));
    let day = '';
    fill(list, IS.items.length ? IS.items.flatMap(it => { const dl = dayLabel(it.ts), out = []; if (dl !== day) { day = dl; out.push(h('div', { class: 'ixday' }, dl)); } out.push(inboxItem(it, load)); return out; }) : [empty(IS.filter === 'all' && !IS.q ? 'Nada por aqui ainda. Quando um pipeline passar, falhar ou precisar de atenção, avisamos aqui.' : 'Nenhuma notificação neste filtro.')],
      IS.more && h('div', { class: 'row', style: 'justify-content:center;margin-top:10px' }, btn('Carregar mais', loadMore)));
    setBadge(IS.counts);
  };
  async function fetchPage(before) { const qs = new URLSearchParams({ filter: IS.filter, limit: 40 }); if (IS.q) qs.set('q', IS.q); if (before) qs.set('before', before); return api('GET', '/api/inbox?' + qs); }
  async function load() { try { const r = await fetchPage(); IS.items = r.items; IS.more = r.more; IS.counts = r.counts; paint(); } catch (e) { toast(e.message, true); } }
  async function loadMore() { const r = await act(() => fetchPage(IS.items[IS.items.length - 1].id)); if (r) { IS.items = IS.items.concat(r.items); IS.more = r.more; IS.counts = r.counts; paint(); } }
  const q = h('input', { type: 'search', placeholder: 'Buscar nas notificações', value: IS.q, 'aria-label': 'Buscar', style: 'max-width:260px' });
  let t = null; q.oninput = () => { clearTimeout(t); t = setTimeout(() => { IS.q = q.value.trim(); load(); }, 300); };
  const r = await fetchPage();
  IS.items = r.items; IS.more = r.more; IS.counts = r.counts; paint();
  const node = h('div', {}, head('Notificações', 'Pipelines que passaram, falharam ou precisam de atenção, alertas, backups e Ansible',
    btn('Marcar todas como lidas', async () => { const c = await act(() => api('POST', '/api/inbox/read', { all: true })); if (c) { setBadge(c); load(); } }),
    can('admin') && btn('Limpar tudo', async () => { if (confirm('Apagar todas as notificações de todos os usuários?') && await act(() => api('DELETE', '/api/inbox'), 'Notificações apagadas')) load(); }, 'dan')),
    h('div', { class: 'row', style: 'margin-bottom:12px;flex-wrap:wrap' }, tabs, q, h('span', { class: 'muted' }, IS.counts.critical ? `${IS.counts.critical} falha(s) sem leitura` : '')),
    h('div', { class: 'card' }, list),
    h('p', { class: 'muted' }, 'O texto é filtrado para não mostrar senhas ou tokens. Abrir uma notificação só leva à tela correspondente; nada é executado por isso. Webhooks, e-mail e WhatsApp continuam em Configurações → Notificações.'));
  return { node, poll: true, every: 30000 };
};

// ================================================================== ANSIBLE GRÁFICO
const AS = { tab: 'resumo', draft: {}, inv: null, secrets: {}, job: null, find: null, jobOffset: 0, jobLog: '', apply: { tags: [], limit: [], playbook: 'site', mode: 'check', version: '', restore_db: false, confirm: false } };
const TABS = [['resumo', 'Resumo'], ['config', 'Configuração'], ['servidores', 'Servidores'], ['segredos', 'Segredos'], ['executar', 'Executar'], ['versoes', 'Versões']];
const LV = { error: ['failed', 'erro'], warn: ['warning', 'atenção'], info: ['info', 'dica'] };
const same = (a, b) => JSON.stringify(a) === JSON.stringify(b);
const cur = (cfg, k) => (k in AS.draft ? AS.draft[k] : cfg.values[k]);
const dirty = () => Object.keys(AS.draft).length > 0 || AS.inv !== null;

function findingsBox(list) {
  if (!list) return null;
  if (!list.length) return h('div', { class: 'card okbox' }, '✓ Nenhum problema encontrado na configuração.');
  return h('div', { class: 'card finds' }, list.map(f => h('div', { class: 'check' }, badge(LV[f.level] ? LV[f.level][0] : 'info', LV[f.level] ? LV[f.level][1] : f.level), h('div', {}, f.msg))));
}
let vt = null;
function revalidate(cfg, box) {
  clearTimeout(vt);
  vt = setTimeout(async () => {
    try { const r = await api('POST', '/api/ansible/config/validate', { values: AS.draft, ...(AS.inv ? { inventory: AS.inv } : {}) }); AS.find = r.findings; fill(box, findingsBox(r.findings)); } catch (e) { fill(box, h('div', { class: 'card warnbox' }, e.message)); }
  }, 450);
}

function control(cfg, f, onchange) {
  const dis = !cfg.can_edit, v = cur(cfg, f.key), id = 'af-' + f.key;
  const set = (x) => { if (same(x, cfg.values[f.key])) delete AS.draft[f.key]; else AS.draft[f.key] = x; onchange(); };
  let el;
  if (f.type === 'bool') { const i = h('input', { type: 'checkbox', id, checked: !!v, disabled: dis, onchange: () => set(i.checked) }); el = h('label', { class: 'switch' }, i, h('span', { class: 'sw' }), h('span', {}, f.label)); return wrap(cfg, f, el, true); }
  if (f.type === 'choice') { el = h('select', { id, disabled: dis, onchange: () => set(el.value) }, f.choices.map(([k, l]) => h('option', { value: k, selected: k === v }, l))); }
  else if (f.type === 'list') { el = h('textarea', { id, rows: Math.min(6, Math.max(2, (v || []).length + 1)), disabled: dis, class: 'mono', placeholder: 'um por linha', oninput: () => set(el.value.split('\n').map(x => x.trim()).filter(Boolean)) }); el.value = (v || []).join('\n'); }
  else if (f.type === 'int') { el = h('input', { id, type: 'number', min: f.min, max: f.max, value: v, disabled: dis, oninput: () => set(el.value === '' ? '' : Number(el.value)) }); }
  else { el = h('input', { id, value: v, disabled: dis, placeholder: f.placeholder || '', class: f.type === 'cidr' ? 'mono' : '', autocomplete: 'off', spellcheck: 'false', oninput: () => set(el.value.trim()) }); }
  return wrap(cfg, f, el);
}
function wrap(cfg, f, el, isBool) {
  const mod = f.key in AS.draft, savedCustom = cfg.customized.includes(f.key);
  return h('div', { class: 'afield' + (f.danger ? ' danger' : '') + (mod ? ' mod' : ''), 'data-k': f.key },
    !isBool && h('label', { for: 'af-' + f.key }, f.label, f.required && h('b', { style: 'color:var(--bad,#d33)' }, ' *'), mod && h('span', { class: 'chip' }, 'alterado'), !mod && savedCustom && h('span', { class: 'chip c2' }, 'personalizado')),
    isBool && mod && h('span', { class: 'chip', style: 'float:right' }, 'alterado'),
    el, f.help && h('div', { class: 'hint' }, f.help),
    (mod || savedCustom) && cfg.can_edit && h('a', { href: '#', class: 'reset', onclick: (e) => { e.preventDefault(); AS.draft[f.key] = f.default; if (same(f.default, cfg.values[f.key])) delete AS.draft[f.key]; render(); } }, 'voltar ao padrão'));
}

function tabsBar(cfg) {
  return h('div', { class: 'seg atabs', role: 'tablist' }, TABS.map(([k, l]) => h('button', { class: AS.tab === k ? 'on' : '', role: 'tab', 'aria-selected': String(AS.tab === k), onclick: () => { AS.tab = k; location.hash = '#/ansible/' + k; } }, l, k === 'config' && dirty() && h('i', { class: 'dot' }))));
}
function saveBar(cfg, refresh) {
  if (!dirty() || !cfg.can_edit) return null;
  const note = h('input', { placeholder: 'Descreva a mudança (opcional)', maxlength: 120, 'aria-label': 'Descrição da mudança' });
  return h('div', { class: 'savebar' }, h('span', {}, `${Object.keys(AS.draft).length} variável(is)` + (AS.inv ? ' + servidores' : '') + ' alterada(s) e ainda não salvas'), note,
    btn('Descartar', () => { AS.draft = {}; AS.inv = null; render(); }), btn('Salvar', async () => {
      const r = await act(() => api('PUT', '/api/ansible/config', { values: AS.draft, note: note.value, ...(AS.inv ? { inventory: AS.inv } : {}) }), 'Configuração salva (versão registrada)');
      if (r) { AS.draft = {}; AS.inv = null; render(); }
    }, 'pri'));
}

// ---- Resumo
async function tabResumo() {
  const ov = await window.TB.viewAnsibleOverview([]);
  const cfg = await api('GET', '/api/ansible/config');
  const errs = cfg.findings.filter(f => f.level === 'error').length;
  const top = h('div', { class: 'card ' + (errs ? 'warnbox' : 'okbox'), style: 'margin-bottom:12px' }, h('b', {}, errs ? `${errs} pendência(s) antes de aplicar` : 'Configuração pronta para simular ou aplicar'),
    h('div', { class: 'row', style: 'margin-top:8px' }, btn('Abrir configuração', () => go('#/ansible/config')), btn('Simular agora', () => { AS.apply.mode = 'check'; go('#/ansible/executar'); }, 'pri')), cfg.findings.slice(0, 4).map(f => h('div', { class: 'check' }, badge(LV[f.level][0], LV[f.level][1]), h('div', {}, f.msg))));
  return { node: h('div', {}, top, ov.node), poll: ov.poll, every: 20000 };
}

// ---- Configuração
async function tabConfig(cfg) {
  const fb = h('div', {}); fill(fb, findingsBox(AS.find || cfg.findings));
  const bar = h('div', {});
  const refreshBar = () => { fill(bar, saveBar(cfg)); revalidate(cfg, fb); };
  const presets = cfg.can_edit && h('div', { class: 'card' }, h('h2', {}, 'Começar por um perfil'), h('p', { class: 'muted' }, 'Aplica um conjunto de valores prontos. Nada é gravado até você clicar em Salvar.'),
    h('div', { class: 'grid g3' }, Object.entries(cfg.presets).map(([k, p]) => h('div', { class: 'card preset' }, h('b', {}, p.label), h('p', { class: 'muted' }, p.desc), btn('Usar este perfil', () => { for (const [key, val] of Object.entries(p.values)) { if (same(val, cfg.values[key])) delete AS.draft[key]; else AS.draft[key] = val; } toast('Perfil aplicado — revise e salve'); render(); })))));
  const sections = cfg.sections.map(sec => {
    const on = (f) => !f.requires || cur(cfg, f.requires[0]) === f.requires[1];
    const body = h('div', { class: 'afields' });
    const draw = () => fill(body, sec.fields.map(f => on(f) ? control(cfg, f, () => { refreshBar(); if (sec.fields.some(x => x.requires && x.requires[0] === f.key)) draw(); }) : null));
    draw();
    const open = AS.open ? AS.open[sec.id] !== false : true;
    return h('details', { class: 'card asec', open, ontoggle: (e) => { AS.open = AS.open || {}; AS.open[sec.id] = e.target.open; } }, h('summary', {}, h('b', {}, sec.title), h('span', { class: 'muted' }, ' — ' + sec.desc), sec.tags && sec.tags.length ? h('span', { class: 'tagline' }, sec.tags.map(t => h('span', { class: 'chip c3' }, t))) : null), body);
  });
  refreshBar();
  return { node: h('div', {}, !cfg.can_edit && h('div', { class: 'card warnbox' }, 'Somente administradores editam a configuração. Você pode ver tudo e simular.'), fb, presets, sections, bar), poll: false };
}

// ---- Servidores
async function tabServidores(cfg) {
  const inv = AS.inv || cfg.inventory.map(x => ({ ...x }));
  const fb = h('div', {}); fill(fb, findingsBox((AS.find || cfg.findings).filter(f => f.key === 'inventory')));
  const bar = h('div', {});
  const changed = () => { AS.inv = inv; if (same(inv, cfg.inventory)) AS.inv = null; fill(bar, saveBar(cfg)); revalidate(cfg, fb); };
  const tbody = h('tbody', {});
  const row = (s, i) => {
    const dis = !cfg.can_edit, t = (k, w, type) => h('input', { value: s[k], disabled: dis, style: `width:${w}`, ...(type ? { type } : {}), 'aria-label': k, oninput: (e) => { s[k] = type === 'number' ? Number(e.target.value) : e.target.value.trim(); changed(); } });
    const g = h('select', { disabled: dis, onchange: (e) => { s.group = e.target.value; changed(); } }, cfg.groups.map(([k, l]) => h('option', { value: k, selected: k === s.group }, l)));
    return h('tr', {}, h('td', { 'data-label': 'Nome' }, t('name', '110px')), h('td', { 'data-label': 'Endereço' }, t('host', '170px')), h('td', { 'data-label': 'Função' }, g), h('td', { 'data-label': 'Usuário SSH' }, t('user', '90px')), h('td', { 'data-label': 'Porta' }, t('port', '70px', 'number')), h('td', {}, cfg.can_edit && btn('Remover', () => { inv.splice(i, 1); changed(); draw(); }, 'sm dan')));
  };
  const draw = () => fill(tbody, inv.length ? inv.map(row) : h('tr', {}, h('td', { colspan: 6 }, empty('Nenhum servidor. Adicione o servidor de controle (OpsHub) e os workers.'))));
  draw();
  const test = async (e) => { const b = e.target; b.disabled = true; const r = await act(() => api('POST', '/api/ansible/start', { mode: 'ping' })); b.disabled = false; if (r) { AS.job = r.id; AS.jobOffset = 0; AS.jobLog = ''; go('#/ansible/executar'); } };
  const node = h('div', {}, fb, h('div', { class: 'card' }, h('h2', {}, 'Servidores gerenciados'), h('p', { class: 'muted' }, 'O Ansible entra em cada servidor por SSH, com a CHAVE que já está na máquina do painel (o painel guarda só o caminho, nunca a chave). Exatamente 1 servidor de “Controle”.'),
    h('table', {}, h('thead', {}, h('tr', {}, ['Nome', 'Endereço (IP ou DNS)', 'Função', 'Usuário SSH', 'Porta', ''].map(x => h('th', {}, x)))), tbody),
    cfg.can_edit && h('div', { class: 'row', style: 'margin-top:12px' },
      btn('+ Adicionar servidor', () => { inv.push({ name: '', host: '', group: inv.some(x => x.group === 'control') ? 'workers' : 'control', user: 'ubuntu', port: 22 }); changed(); draw(); }, 'pri'),
      btn('Importar da aba Servidores', async () => { const r = await act(() => api('POST', '/api/ansible/import-servers')); if (r) { if (!r.servers.length) return toast('Todos os servidores já estão aqui'); inv.push(...r.servers); changed(); draw(); toast(r.servers.length + ' servidor(es) importado(s) — revise e salve'); } }),
      can('dev') && btn('Testar conexão (ping)', test))), bar);
  return { node, poll: false };
}

// ---- Segredos
async function tabSegredos(cfg) {
  const rows = cfg.secrets.map(s => {
    const inp = h('input', { type: 'password', placeholder: s.set ? '•••••• (definido — digite para trocar)' : 'não definido', autocomplete: 'new-password', spellcheck: 'false', disabled: !cfg.can_edit, 'aria-label': s.label });
    const shown = h('div', {});
    return h('div', { class: 'card sec' }, h('div', { class: 'row' }, h('b', {}, s.label), s.set ? badge('success', 'definido') : badge(s.required ? 'failed' : 'skipped', s.required ? 'obrigatório' : 'opcional')), h('div', { class: 'muted' }, s.help), h('div', { class: 'row', style: 'margin-top:8px;flex-wrap:wrap' }, inp,
      cfg.can_edit && btn('Guardar', async () => { if (!inp.value) return; const r = await act(() => api('PUT', '/api/ansible/secrets', { set: { [s.key]: inp.value } }), 'Segredo guardado (cifrado)'); inp.value = ''; if (r) render(); }, 'sm pri'),
      cfg.can_edit && !['panel_api_token', 'backup_s3_access_key', 'backup_s3_secret_key', 'k3s_token'].includes(s.key) && btn('Gerar forte', async () => { if (s.set && !confirm('Já existe um valor. Gerar um novo substitui o atual. Continuar?')) return; const r = await act(() => api('POST', '/api/ansible/secrets/generate', { key: s.key })); if (r) fill(shown, h('div', { class: 'card warnbox' }, h('b', {}, 'Anote agora — não será mostrado de novo automaticamente: '), h('code', { class: 'mono' }, r.value), ' ', btn('Copiar', () => copy(r.value), 'sm'))); }, 'sm'),
      cfg.can_edit && s.set && btn('Revelar (auditado)', async () => { const r = await act(() => api('GET', '/api/ansible/secrets/' + s.key)); if (r) { fill(shown, h('div', { class: 'card' }, h('code', { class: 'mono' }, r.value), ' ', btn('Copiar', () => copy(r.value), 'sm'), ' ', btn('Ocultar', () => fill(shown), 'sm'))); setTimeout(() => fill(shown), 30000); } }, 'sm'),
      cfg.can_edit && s.set && btn('Apagar', async () => { if (confirm('Apagar este segredo?') && await act(() => api('PUT', '/api/ansible/secrets', { clear: [s.key] }), 'Apagado')) render(); }, 'sm dan')), shown);
  });
  return { node: h('div', {}, h('div', { class: 'card okbox' }, h('b', {}, 'Como os segredos são protegidos'), h('ul', {}, ['Ficam cifrados no banco do painel (o mesmo cofre das variáveis) e nunca entram em histórico de versões, log, linha de comando ou variável de ambiente.', 'Na execução viram um arquivo temporário 0600, apagado ao terminar; o log tem os valores mascarados.', 'Revelar um valor exige administrador e fica na Auditoria (só o nome, nunca o valor).', 'Apenas letras, números e símbolos seguros são aceitos (sem espaço, aspas, $, crase ou barra invertida).'].map(x => h('li', {}, x)))), rows), poll: false };
}

// ---- Executar
const TAGLAB = { common: 'Base e segurança', docker: 'Docker', panel: 'OpsHub', caddy: 'HTTPS (Caddy)', monitoring: 'Monitoramento', backup: 'Backup', worker: 'Workers', k3s: 'Kubernetes', register: 'Cadastro dos workers' };
const MODES = [['syntax', 'Só validar sintaxe', 'Não toca em servidor nenhum.'], ['ping', 'Testar conexão', 'Confere SSH e Python em cada servidor.'], ['check', 'Simular (--check)', 'Mostra o que MUDARIA, sem mudar nada.'], ['apply', 'Aplicar', 'Executa de verdade. Somente administrador.']];
function logView(job) {
  const pre = h('pre', { class: 'log', style: 'max-height:460px' }); pre.textContent = job.log || '(sem saída ainda)';
  if (job.status === 'running') requestAnimationFrame(() => { pre.scrollTop = pre.scrollHeight; });
  return pre;
}
async function tabExecutar(cfg) {
  const A = AS.apply;
  const list = await api('GET', '/api/ansible/jobs');
  const sel = AS.job || (list.jobs[0] && list.jobs[0].id);
  let job = null;
  if (sel) { job = await api('GET', `/api/ansible/jobs/${sel}`); }
  const running = list.running || (job && job.status === 'running');
  const SB = { running: 'running', success: 'success', failed: 'failed', cancelled: 'skipped', timeout: 'failed', drift: 'warning' }, SL = { running: 'rodando', success: 'ok', failed: 'falhou', cancelled: 'cancelada', timeout: 'tempo esgotado', drift: 'mudanças pendentes' };
  const modeBox = h('div', { class: 'grid g2' }, MODES.filter(m => m[0] !== 'apply' || can('admin')).map(([k, l, d]) => h('label', { class: 'card opt' + (A.mode === k ? ' on' : '') }, h('input', { type: 'radio', name: 'am', checked: A.mode === k, onchange: () => { A.mode = k; A.confirm = false; render(); } }), h('div', {}, h('b', {}, l), h('div', { class: 'muted' }, d)))));
  const upd = A.playbook === 'update';
  const form = h('div', { class: 'card' }, h('h2', {}, 'Executar o Ansible'),
    h('div', { class: 'row' }, h('label', { class: 'muted' }, 'Playbook'), h('select', { onchange: (e) => { A.playbook = e.target.value; render(); } }, [['site', 'site.yml — configurar tudo'], ['update', 'update.yml — atualizar o OpsHub (com rollback)']].map(([k, l]) => h('option', { value: k, selected: A.playbook === k }, l)))), modeBox,
    upd && h('div', { class: 'form', style: 'margin-top:8px' }, field('Versão (tag, branch ou commit)', h('input', { value: A.version || cfg.values.panel_repo_version, oninput: (e) => { A.version = e.target.value.trim(); }, class: 'mono' })),
      h('label', { class: 'row', style: 'color:inherit' }, h('input', { type: 'checkbox', checked: A.restore_db, style: 'width:auto', onchange: (e) => { A.restore_db = e.target.checked; } }), 'Se falhar, restaurar também o banco do painel do backup feito antes (padrão: só o código)')),
    !upd && A.mode !== 'ping' && A.mode !== 'syntax' && h('details', {}, h('summary', { class: 'muted' }, 'Limitar a partes (opcional)'),
      h('div', { class: 'row', style: 'flex-wrap:wrap;margin:8px 0' }, cfg.tags.map(t => h('label', { class: 'chipcheck' }, h('input', { type: 'checkbox', checked: A.tags.includes(t), onchange: (e) => { A.tags = e.target.checked ? [...A.tags, t] : A.tags.filter(x => x !== t); } }), TAGLAB[t] || t))),
      cfg.inventory.length ? h('div', { class: 'row', style: 'flex-wrap:wrap' }, h('span', { class: 'muted' }, 'Só nos servidores:'), cfg.inventory.map(s => h('label', { class: 'chipcheck' }, h('input', { type: 'checkbox', checked: A.limit.includes(s.name), onchange: (e) => { A.limit = e.target.checked ? [...A.limit, s.name] : A.limit.filter(x => x !== s.name); } }), s.name))) : null),
    dirty() && h('div', { class: 'card warnbox', style: 'margin-top:10px' }, 'Há alterações NÃO salvas na configuração — a execução usa a última versão salva.'),
    A.mode === 'apply' && h('label', { class: 'row warnbox card', style: 'color:inherit;margin-top:10px' }, h('input', { type: 'checkbox', checked: A.confirm, style: 'width:auto', onchange: (e) => { A.confirm = e.target.checked; render(); } }), h('span', {}, 'Entendo que isto muda os servidores de verdade. Já simulei antes e revisei o resultado.')),
    !cfg.binary && h('div', { class: 'card badbox', style: 'margin-top:10px' }, 'O Ansible não está instalado na máquina do painel. Instale com ', h('code', {}, 'sudo apt install -y ansible'), ' e recarregue.'),
    h('div', { class: 'row', style: 'margin-top:12px' }, can('dev') && btn(running ? 'Já há uma execução em andamento' : MODES.find(m => m[0] === A.mode)[1], async (e) => {
      const b = e.target; b.disabled = true;
      const r = await act(() => api('POST', '/api/ansible/start', { mode: A.mode, playbook: A.playbook, tags: A.playbook === 'site' ? A.tags : [], limit: A.playbook === 'site' ? A.limit : [], ...(upd ? { version: A.version || cfg.values.panel_repo_version, restore_db: A.restore_db } : {}) }), 'Execução iniciada');
      b.disabled = false; if (r) { AS.job = r.id; A.confirm = false; render(); }
    }, 'pri', { disabled: running || (A.mode === 'apply' && !A.confirm) || (A.mode === 'apply' && !can('admin')) }), running && can('dev') && job && btn('Cancelar execução', async () => { if (await act(() => api('POST', `/api/ansible/jobs/${job.id}/cancel`), 'Cancelando…')) render(); }, 'dan')));
  const logCard = job && h('div', { class: 'card' }, h('div', { class: 'row' }, h('b', {}, `Execução #${job.id}`), badge(SB[job.status] || 'skipped', SL[job.status] || job.status), h('span', { class: 'muted' }, `${job.playbook}.yml · ${job.mode} · por ${job.actor} · ${dur(job.started_at, job.finished_at)}`), job.summary && job.summary.changed != null && h('span', { class: 'muted' }, `· ${job.summary.ok || 0} ok, ${job.summary.changed} alterado(s), ${job.summary.failed || 0} falha(s)`)),
    logView(job), h('div', { class: 'row logtools', style: 'margin-top:8px' }, btn('Copiar', () => copy(job.log || ''), 'sm'), btn('Baixar', () => save(`ansible-${job.id}.log`, job.log || ''), 'sm')));
  const hist = h('div', { class: 'card' }, h('h3', {}, 'Histórico'), list.jobs.length ? h('table', {}, h('thead', {}, h('tr', {}, ['#', 'Quando', 'O quê', 'Por', 'Resultado'].map(x => h('th', {}, x)))), h('tbody', {}, list.jobs.map(j => h('tr', { class: j.id === sel ? 'selrow' : '', style: 'cursor:pointer', onclick: () => { AS.job = j.id; render(); } }, h('td', {}, '#' + j.id), h('td', {}, ago(j.started_at)), h('td', {}, `${j.playbook} · ${j.mode}` + (j.tags.length ? ' · ' + j.tags.join(',') : '')), h('td', {}, j.actor), h('td', {}, badge(SB[j.status] || 'skipped', SL[j.status] || j.status)))))) : empty('Nenhuma execução ainda.'));
  return { node: h('div', {}, form, logCard, hist), poll: !!running, every: 2000 };
}

// ---- Versões
async function tabVersoes(cfg) {
  const vs = await api('GET', '/api/ansible/versions');
  const pv = await api('GET', '/api/ansible/preview');
  const fmt = (v) => Array.isArray(v) ? (v.join(', ') || '(vazio)') : typeof v === 'boolean' ? (v ? 'ligado' : 'desligado') : (v === '' ? '(vazio)' : String(v));
  return { node: h('div', {}, h('div', { class: 'card' }, h('h2', {}, 'Histórico de mudanças'), vs.length ? vs.map((v, i) => h('div', { class: 'ver' }, h('div', { class: 'row' }, h('b', {}, '#' + v.id), h('span', { class: 'muted' }, `${when(v.ts)} · ${v.user}` + (v.note ? ' · ' + v.note : '')), i === 0 && badge('success', 'atual'), i > 0 && cfg.can_edit && btn('Restaurar esta versão', async () => { if (confirm(`Voltar a configuração para a versão #${v.id}?`) && await act(() => api('POST', `/api/ansible/versions/${v.id}/restore`), 'Restaurada')) render(); }, 'sm right')),
      v.changes.length ? h('ul', { class: 'diffl' }, v.changes.map(c => h('li', {}, h('b', {}, c.label), ': ', h('span', { class: 'del' }, fmt(c.from)), ' → ', h('span', { class: 'add' }, fmt(c.to))))) : h('div', { class: 'muted' }, 'sem diferença em relação à anterior'))) : empty('Nenhuma versão salva ainda.')),
    h('div', { class: 'card' }, h('h2', {}, 'Arquivos gerados (sem segredos)'), h('p', { class: 'muted' }, 'É exatamente isto que o painel entrega ao Ansible. Você pode copiar para rodar à mão no terminal.'),
      h('h4', {}, 'Comando'), h('pre', { class: 'log' }, pv.command), h('h4', {}, 'Inventário'), h('pre', { class: 'log' }, pv.inventory), h('h4', {}, 'Variáveis'), h('pre', { class: 'log' }, pv.vars_yaml), h('h4', {}, 'Cofre (modelo — valores não são exibidos)'), h('pre', { class: 'log' }, pv.vault_example))), poll: false };
}

EXTRA.views.ansible = async (parts) => {
  const want = parts && parts[1] && TABS.some(t => t[0] === parts[1]) ? parts[1] : AS.tab;
  AS.tab = want;
  const cfg = await api('GET', '/api/ansible/config');
  const body = await ({ resumo: () => tabResumo(), config: () => tabConfig(cfg), servidores: () => tabServidores(cfg), segredos: () => tabSegredos(cfg), executar: () => tabExecutar(cfg), versoes: () => tabVersoes(cfg) }[want])();
  return { node: h('div', {}, head('Ansible', 'Configure servidores, segurança, Docker, backup e HTTPS por formulários — sem editar arquivos'), tabsBar(cfg), body.node), poll: body.poll, every: body.every };
};
// ------------------------------------------------------------------ Diagnóstico do ambiente e primeiros passos
EXTRA.views.doctor = async () => {
  const r = await api('GET', '/api/doctor');
  const groups = [...new Set(r.items.map(i => i.group))];
  const row = (i) => h('div', { class: 'check' }, badge(i.ok ? 'success' : (i.required ? 'failed' : 'skipped'), i.ok ? 'ok' : (i.required ? 'falta' : 'opcional')),
    h('div', { style: 'flex:1;min-width:0' }, h('b', {}, i.name), i.detail && h('div', { class: 'hint', style: 'overflow-wrap:anywhere' }, i.detail),
      i.fix && h('div', { class: 'row', style: 'gap:6px;margin-top:4px;flex-wrap:nowrap' }, h('code', { style: 'overflow-wrap:anywhere;font-size:12px' }, i.fix), /^sudo |^curl /.test(i.fix) && h('button', { class: 'btn sm', onclick: () => copy(i.fix) }, 'Copiar'))));
  return { node: h('div', {}, head('Diagnóstico do ambiente', 'O que o painel precisa para funcionar de verdade'),
    h('div', { class: 'card', style: 'margin-bottom:14px' }, r.ok ? [badge('success', 'pronto'), ' Tudo que é obrigatório está funcionando.'] : [badge('failed', r.required_missing + ' falta(m)'), ' Resolva os itens obrigatórios abaixo antes de publicar aplicações.'],
      r.optional_missing > 0 && h('span', { class: 'muted' }, ` ${r.optional_missing} ferramenta(s) opcional(is) ausente(s): só são necessárias para o recurso correspondente.`),
      h('p', { class: 'hint', style: 'margin:8px 0 0' }, 'No servidor também dá para rodar: ', h('code', {}, 'python -m panel doctor'))),
    h('div', { class: 'grid g2' }, groups.map(g => h('div', { class: 'card' }, h('h2', {}, g), r.items.filter(i => i.group === g).map(row)))),
    can('admin') && await EXTRA.updateCard()) };
};

// ------------------------------------------------------------------ Atualização do painel (admin): verificar, atualizar com backup, voltar
EXTRA.updateCard = async () => {
  const box = h('div', { class: 'card', style: 'margin-top:14px' });
  const paint = async () => {
    let u; try { u = await api('GET', '/api/update'); } catch (e) { return fill(box, h('h2', {}, 'Atualização do painel'), h('p', { class: 'muted' }, e.message)); }
    if (!u.supported) return fill(box, h('h2', {}, 'Atualização do painel'), h('p', { class: 'muted', style: 'margin:0' }, u.reason || 'Atualização pela interface indisponível nesta instalação.'));
    const confirmDo = (title, text, path, okLabel) => {
      const pw = h('input', { type: 'password', autocomplete: 'current-password' }), code = h('input', { inputmode: 'numeric', placeholder: 'código de 2 etapas (se ativo)', maxlength: 16 });
      modal(title, h('div', {}, h('p', { class: 'hint' }, text), field('Sua senha', pw), field('Código de 2 etapas', code)), async () => {
        const r = await act(() => api('POST', path, { password: pw.value, code: code.value }), null); if (!r) return false;
        toast(r.message || 'Pronto');
        if (r.restarting) { fill(box, h('h2', {}, 'Reiniciando…'), h('p', { class: 'muted' }, 'O painel volta em alguns segundos; esta página recarrega sozinha.')); const t = setInterval(async () => { try { const x = await fetch('/healthz'); if (x.ok) { clearInterval(t); location.reload(); } } catch { /* ainda reiniciando */ } }, 2500); }
        else paint();
      }, okLabel);
    };
    fill(box, h('div', { class: 'row' }, h('h2', { style: 'margin:0' }, 'Atualização do painel'), h('span', { class: 'right' }, btn('Verificar agora', async () => { const r = await act(() => api('POST', '/api/update/check'), null); if (r) { toast(r.behind ? `${r.behind} atualização(ões) disponível(is)` : 'Você está na versão mais recente'); paint(); } }, 'sm'))),
      h('p', { class: 'hint', style: 'margin:6px 0' }, 'Versão ', h('code', {}, (u.sha || '').slice(0, 7)), ` · branch ${u.branch || '—'} · ${u.subject || ''}`),
      u.dirty && h('p', { class: 'hint' }, badge('failed', 'alterações locais'), ' Há arquivos modificados à mão; guarde-os (git stash) antes de atualizar.'),
      u.behind > 0 && h('div', {}, badge('running', `${u.behind} nova(s)`), u.changes && u.changes.length ? h('div', { style: 'margin:6px 0' }, u.changes.map(c => h('div', { class: 'hint', style: 'overflow-wrap:anywhere' }, '• ' + c))) : null,
        btn('Atualizar o painel', () => confirmDo('Atualizar o painel', 'O painel copia o banco (backup), avança o código sem apagar nada e reinicia. Se o código novo não passar na verificação, a versão atual é mantida.', '/api/update/apply', 'Atualizar'), 'pri')),
      u.behind === 0 && u.checked_at > 0 && h('p', { class: 'hint' }, `Na versão mais recente (verificado ${when(u.checked_at)}).`),
      /^[0-9a-f]{40}$/.test(u.previous || '') && h('div', { style: 'margin-top:10px' }, h('span', { class: 'hint' }, `Versão anterior guardada: ${u.previous.slice(0, 7)} `),
        btn('Voltar à versão anterior', () => confirmDo('Voltar à versão anterior', 'O código volta ao estado de antes da última atualização e o painel reinicia. O banco não é revertido; se precisar, restaure o backup do painel.', '/api/update/rollback', 'Voltar'), 'sm dan')),
      u.running > 0 && h('p', { class: 'hint' }, `${u.running} pipeline(s) rodando: a atualização só é permitida quando terminarem.`));
  };
  await paint(); return box;
};

// ------------------------------------------------------------------ Webhook guiado (push-to-deploy) e assistente de domínio/HTTPS
EXTRA.hookCard = (a) => {
  const box = h('div', { class: 'card', style: 'margin-bottom:14px' });
  const paint = async () => {
    let w; try { w = await api('GET', `/api/apps/${a.id}/webhook`); } catch { return fill(box); }
    const run = async (path, ok) => { const r = await act(() => api('POST', `/api/apps/${a.id}/webhook${path}`), null); if (r) { toast(r.message || ok); paint(); } };
    fill(box, h('div', { class: 'row' }, h('h2', { style: 'margin:0' }, 'Deploy imediato a cada commit (webhook)'),
        h('span', { class: 'right' }, w.registered === true ? badge('success', 'ativo') : w.registered === false ? badge('queued', 'não cadastrado') : badge('skipped', 'não verificado'))),
      h('p', { class: 'hint', style: 'margin:6px 0' }, w.available && !w.local ? 'O painel cria o webhook no repositório sozinho (precisa de um token com permissão de administrar webhooks). Sem ele, o painel consulta o repositório a cada minuto.' : w.reason),
      can('admin') && w.available && !w.local && h('div', { class: 'row' },
        w.registered !== true && btn('Criar webhook no ' + (w.provider === 'gitlab' ? 'GitLab' : 'GitHub'), () => run('', 'Webhook criado'), 'pri'),
        w.registered === true && btn('Remover webhook', () => run('/remove', 'Webhook removido'), 'sm'),
        btn('Reverificar', paint, 'sm')));
  };
  paint(); return box;
};

EXTRA.domainCard = (a, domainInput) => {
  const box = h('div', { class: 'card', style: 'margin-bottom:14px' });
  const out = h('div', { style: 'margin-top:8px' });
  const dom = h('input', { value: a.domain || '', placeholder: 'app.suaempresa.com.br', disabled: !can('dev') });
  const verify = async () => {
    fill(out, h('p', { class: 'muted' }, 'Verificando DNS, portas e certificado…'));
    try {
      const r = await api('GET', `/api/apps/${a.id}/domain-check?domain=` + encodeURIComponent(dom.value.trim()));
      fill(out, h('div', { style: 'margin-bottom:6px' }, r.ok ? [badge('success', 'tudo certo'), ` https://${r.domain} está pronto.`] : [badge('queued', 'falta algo'), ' Siga as dicas abaixo e verifique de novo.']),
        r.steps.map(s => h('div', { class: 'check' }, badge(s.ok === true ? 'success' : s.ok === false ? 'failed' : 'skipped', s.ok === true ? 'ok' : s.ok === false ? 'falta' : '—'),
          h('div', { style: 'flex:1;min-width:0' }, h('b', {}, s.title), h('div', { class: 'hint', style: 'overflow-wrap:anywhere' }, s.detail), s.fix && h('div', { class: 'hint', style: 'overflow-wrap:anywhere' }, '→ ' + s.fix)))),
        can('dev') && !r.saved && h('div', { style: 'margin-top:8px' }, btn('Usar este domínio na aplicação', async () => { if (await act(() => api('PATCH', '/api/apps/' + a.id, { domain: r.domain }), 'Domínio salvo')) { if (domainInput) domainInput.value = r.domain; go('#/apps/' + a.id + '/config'); } }, 'sm')));
    } catch (e) { fill(out, h('p', { class: 'muted' }, e.message)); }
  };
  fill(box, h('h2', {}, 'Domínio e HTTPS'), h('p', { class: 'hint', style: 'margin:0 0 8px' }, 'Confere, passo a passo, se o domínio já aponta para este servidor, se as portas 80/443 estão abertas e se o certificado (Let’s Encrypt, pelo Caddy) está válido.'),
    h('div', { class: 'row' }, dom, btn('Verificar', verify, 'pri')), out);
  return box;
};

// ------------------------------------------------------------------ Consumo × limites (por aplicação) e cache de build
EXTRA.usageCard = (a) => {
  const box = h('div', { class: 'card', style: 'margin-bottom:14px' });
  const days = h('select', { style: 'width:auto', onchange: () => load() }, [1, 7, 30].map(d => h('option', { value: d, selected: d === 7 }, d === 1 ? 'último dia' : `últimos ${d} dias`)));
  const bar = (v, max, warn) => h('div', { style: 'height:8px;border-radius:4px;background:var(--neutral-bg);overflow:hidden;margin:4px 0' }, h('div', { style: `height:100%;width:${Math.min(100, max ? Math.round(100 * v / max) : 0)}%;background:${warn ? 'var(--bad, #d93025)' : 'var(--acc-c)'}` }));
  const load = async () => {
    let u; try { u = await api('GET', `/api/apps/${a.id}/usage?days=${days.value}`); } catch { return; }
    const rep = u.limits.replicas, lm = u.limits.memory_mb, lc = parseFloat(u.limits.cpus);
    fill(box, h('div', { class: 'row' }, h('h2', { style: 'margin:0' }, 'Consumo e limites'), h('span', { class: 'right' }, days)),
      u.has_data && h('div', { class: 'grid g2', style: 'margin-top:8px' },
        h('div', {}, h('b', {}, 'Memória'), h('div', { class: 'hint' }, `média ${u.memory.avg_mb} MB · pico ${u.memory.peak_mb ?? '—'} MB (soma de ${rep} réplica${rep > 1 ? 's' : ''}) · limite ${u.limits.memory} por container`),
          lm && bar(u.memory.peak_mb || 0, lm * rep, (u.memory.peak_mb || 0) >= 0.9 * lm * rep)),
        h('div', {}, h('b', {}, 'CPU'), h('div', { class: 'hint' }, `média ${u.cpu.avg_pct}% · pico ${u.cpu.peak_pct ?? '—'}% de um núcleo · limite ${u.limits.cpus} núcleo(s) por container`),
          lc && bar(u.cpu.avg_pct || 0, lc * 100 * rep, (u.cpu.avg_pct || 0) >= 0.8 * lc * 100 * rep))),
      h('div', { style: 'margin-top:8px' }, u.tips.map(t => h('div', { class: 'check' }, badge(t.level === 'warn' ? 'failed' : t.level === 'ok' ? 'success' : 'skipped', t.level === 'warn' ? 'atenção' : t.level === 'ok' ? 'ok' : 'dica'), h('div', { style: 'flex:1' }, t.text)))),
      u.cost && h('p', { class: 'hint', style: 'margin:8px 0 0' }, `Custo estimado no período (preços do cliente): CPU ${u.cost.cpu} · memória ${u.cost.memory}`),
      h('p', { class: 'hint', style: 'margin:8px 0 0' }, 'Os limites mudam na aba Configuração (campos Memória e CPUs) e valem no próximo deploy.'));
  };
  load(); return box;
};

EXTRA.buildCacheCard = async () => {
  let c; try { c = await api('GET', '/api/build-cache'); } catch { return null; }
  const ref = h('input', { value: c.ref || '', placeholder: '127.0.0.1:5000/cache', disabled: !can('admin') });
  return h('div', { class: 'card', style: 'margin-bottom:14px' }, h('h2', {}, 'Cache de build em registry'),
    h('p', { class: 'hint', style: 'margin:0 0 8px' }, 'Reaproveita as camadas do build anterior (npm install, pip install…) guardadas num registry, e builds repetidos ficam bem mais rápidos. Cadastre o registry abaixo (com usuário e senha) e informe aqui o endereço base; deixe vazio para desligar. Para ter um registry próprio, ligue o papel "Registry de imagens" na tela do Ansible.'),
    h('div', { class: 'row' }, ref, can('admin') && btn('Salvar', async () => { const r = await act(() => api('POST', '/api/build-cache', { ref: ref.value }), 'Salvo'); if (r) ref.value = r.ref; }, 'pri')));
};

// ------------------------------------------------------------------ Política de senhas (admin)
EXTRA.pwPolicyCard = async () => {
  let p; try { p = await api('GET', '/api/security/password-policy'); } catch { return null; }
  const len = h('input', { type: 'number', min: 8, max: 64, value: p.min_length, style: 'width:90px', disabled: !can('admin') });
  const sym = h('input', { type: 'checkbox', checked: p.require_symbol, disabled: !can('admin') });
  const com = h('input', { type: 'checkbox', checked: p.block_common, disabled: !can('admin') });
  const usr = h('input', { type: 'checkbox', checked: p.block_username, disabled: !can('admin') });
  const row = (cb, t) => { cb.style.cssText = 'width:auto;flex:none;margin:0'; return h('label', { class: 'row', style: 'gap:8px;margin:6px 0;cursor:pointer;flex-wrap:nowrap;align-items:flex-start' }, cb, h('span', { style: 'flex:1;min-width:0' }, t)); };
  return h('div', { class: 'card' }, h('h2', {}, 'Política de senhas'),
    h('p', { class: 'hint', style: 'margin:0 0 8px' }, 'Sempre exige maiúscula, minúscula e número. Vale para senhas novas (criação de usuário, troca e recuperação).'),
    h('div', { class: 'row' }, h('span', {}, 'Tamanho mínimo'), len, h('span', { class: 'hint' }, 'caracteres (8 a 64)')),
    row(sym, 'Exigir pelo menos um símbolo (! @ # - _)'), row(com, 'Bloquear senhas comuns (123456, senha123…) e com caracteres repetidos demais'), row(usr, 'Não aceitar senha que contenha o nome do usuário'),
    can('admin') && btn('Salvar política', async () => { const r = await act(() => api('POST', '/api/security/password-policy', { min_length: Number(len.value), require_symbol: sym.checked, block_common: com.checked, block_username: usr.checked }), 'Política salva'); if (r) len.value = r.min_length; }, 'pri'));
};

// ------------------------------------------------------------------ Lado a lado: CI do repositório × pipeline do OpsHub, ao vivo, para o mesmo commit
EXTRA.sideBySide = (a, did, sha) => {
  const box = h('div', { class: 'card', style: 'margin-bottom:14px;display:none' });
  const PT = { running: 'rodando', queued: 'na fila', success: 'passou', failed: 'falhou', cancelled: 'cancelado', skipped: 'ignorado', pending: 'pendente', warning: 'alerta', waiting: 'aguardando' };
  const KIND = { running: 'running', queued: 'queued', success: 'success', failed: 'failed', cancelled: 'skipped', skipped: 'skipped', pending: 'queued', warning: 'warning', waiting: 'warning' };
  const sb = (st) => badge(KIND[st] || 'skipped', PT[st] || st);
  const secs = (n) => n == null ? '' : n >= 60 ? Math.floor(n / 60) + ' min ' + (n % 60) + ' s' : n + ' s';
  const line = (st, name, extra, bold) => h('div', { class: 'row', style: 'gap:8px;padding:5px 0;border-bottom:1px solid var(--line);flex-wrap:nowrap;align-items:center' },
    sb(st), h(bold ? 'b' : 'span', { style: 'flex:1;min-width:0;overflow-wrap:anywhere' }, name), extra && h('span', { class: 'muted', style: 'white-space:nowrap;font-size:12px' }, extra));
  let timer = null, alive = true;
  const load = async () => {
    if (!alive || !document.body.contains(box) && box.dataset.shown) { alive = false; return; }
    let dep = null, ci = null, jobs = {};
    try { dep = await api('GET', '/api/deployments/' + did); } catch { /* segue só com o CI */ }
    try { ci = await api('GET', `/api/apps/${a.id}/ci?sha=${encodeURIComponent((sha || '').slice(0, 40))}`); } catch { /* ignore */ }
    if (!ci || !dep) return;
    box.style.display = ''; box.dataset.shown = '1';
    const hasCi = !!ci.available;
    const left = h('div', {});
    if (!hasCi) {
      fill(left, h('p', { class: 'muted', style: 'margin:0 0 8px' }, ci.reason || 'Sem CI para este repositório.'),
        h('details', {}, h('summary', { style: 'cursor:pointer' }, 'Como ligar esta aplicação ao GitHub'),
          h('ol', { class: 'hint', style: 'margin:6px 0 0 16px;padding:0' },
            h('li', {}, 'Crie um repositório vazio no GitHub e cadastre o token em Integrações.'),
            h('li', {}, 'No servidor: ', h('code', {}, 'cd ' + (a.repo_url || '<pasta do repositório>'))),
            h('li', {}, h('code', {}, `git remote add origin https://github.com/SEU-USUARIO/${a.slug || 'app'}.git`)),
            h('li', {}, h('code', {}, `git push -u origin ${a.branch || 'main'}`)),
            h('li', {}, 'Em Configuração da aplicação, troque a URL do repositório pela do GitHub. Crie um workflow em .github/workflows para ter CI.'))));
    } else if (!ci.runs.length) {
      fill(left, h('p', { class: 'muted', style: 'margin:0' }, `Nenhuma execução de CI para o commit ${(sha || '').slice(0, 7)} em ${ci.repo}. Se o repositório tem workflow, ele deve aparecer em alguns segundos depois do push.`));
    } else {
      const runs = ci.runs.slice(0, 3);
      await Promise.all(runs.map(async r => { try { jobs[r.id] = await api('GET', `/api/apps/${a.id}/ci/${r.id}`); } catch { jobs[r.id] = null; } }));
      fill(left, runs.map(r => h('div', { style: 'margin-bottom:8px' }, line(r.status, r.name || 'execução', secs(r.duration_s), true),
        (jobs[r.id] ? jobs[r.id].jobs : []).map(j => h('div', { style: 'margin-left:14px' }, line(j.status, j.name, secs(j.duration_s)))))));
    }
    const stages = dep.stages.filter(x => x.name !== 'source');
    const right = h('div', {}, stages.map(x => line(x.status, x.label, x.started_at ? dur(x.started_at, x.finished_at) : '', x.name === 'ci')));
    const ciRunning = hasCi && ci.running > 0, depRunning = ['running', 'queued', 'waiting'].includes(dep.status);
    const gate = h('label', { class: 'row', style: 'gap:8px;cursor:pointer;flex-wrap:nowrap;align-items:flex-start;margin:0' },
      h('input', { type: 'checkbox', checked: !!a.require_ci, disabled: !can('dev') || !hasCi, style: 'width:auto;flex:none;margin:3px 0 0',
        onchange: async (e) => { const on = e.target.checked; const r = await act(() => api('PATCH', '/api/apps/' + a.id, { require_ci: on }), on ? 'O deploy vai esperar o CI' : 'O deploy não espera mais o CI'); if (r) a.require_ci = on; else e.target.checked = !on; } }),
      h('span', { style: 'flex:1;min-width:0' }, h('b', {}, 'Esperar o CI antes de publicar'), h('div', { class: 'hint' }, 'Os dois rodam ao mesmo tempo (testes e build do OpsHub andam enquanto o CI roda). Ligado, a etapa "CI" do OpsHub aguarda o CI deste commit ficar verde antes de trocar a produção; se falhar, a produção não muda.')));
    fill(box, h('div', { class: 'row', style: 'margin-bottom:8px' }, h('h2', { style: 'margin:0' }, 'Lado a lado: CI × OpsHub'),
        h('span', { class: 'right muted' }, ciRunning || depRunning ? 'atualizando ao vivo…' : 'concluído')),
      h('div', { class: 'grid g2' },
        h('div', {}, h('h4', { style: 'margin:0 0 6px' }, hasCi ? (ci.provider === 'github' ? 'GitHub Actions' : 'GitLab CI') + ' · ' + ci.repo : 'CI do repositório'), left),
        h('div', {}, h('h4', { style: 'margin:0 0 6px' }, 'Pipeline do OpsHub #' + dep.id), right)),
      h('div', { style: 'margin-top:10px' }, gate));
    clearTimeout(timer);
    if (ciRunning || depRunning) timer = setTimeout(load, 4000);
  };
  load();
  return box;
};

EXTRA.onboardingCard = async () => {
  const o = await api('GET', '/api/onboarding');
  if (o.dismissed || o.complete) return null;
  // compacto: mostra só o que falta; os passos já feitos ficam recolhidos
  const todo = o.steps.filter(s => !s.done), done = o.steps.filter(s => s.done), pct = Math.round(100 * o.done / o.total);
  const step = (s) => h('li', { class: 'check' }, badge(s.done ? 'success' : 'skipped', s.done ? '✓' : '•'),
    h('div', { style: 'flex:1;min-width:0' }, s.done ? h('span', {}, s.title) : h('a', { href: safeLink(s.link) || '#/' }, h('b', {}, s.title)), !s.done && s.hint && h('div', { class: 'hint' }, s.hint)));
  return h('section', { class: 'card onb', 'aria-labelledby': 'onb-t', style: 'margin-bottom:16px' },
    h('div', { class: 'row' }, h('h2', { id: 'onb-t', style: 'margin:0' }, 'Primeiros passos'),
      h('div', { class: 'onb-bar', role: 'progressbar', 'aria-valuemin': '0', 'aria-valuemax': String(o.total), 'aria-valuenow': String(o.done), 'aria-label': `${o.done} de ${o.total} passos concluídos` }, h('i', { style: `width:${pct}%` })),
      h('span', { class: 'muted' }, `${o.done} de ${o.total}`),
      can('admin') && h('button', { class: 'btn sm right', onclick: async () => { if (await act(() => api('POST', '/api/onboarding/dismiss'), 'Guia ocultado')) go('#/'); } }, 'Ocultar guia')),
    h('ul', { class: 'onb-list' }, todo.map(step)),
    done.length ? h('details', { class: 'onb-done' }, h('summary', {}, `Ver ${done.length === 1 ? 'o passo concluído' : 'os ' + done.length + ' passos concluídos'}`), h('ul', { class: 'onb-list' }, done.map(step))) : null);
};

// ------------------------------------------------------------------ CI da própria aplicação (GitHub Actions / GitLab CI), somente leitura
EXTRA.ciCard = (appId, sha) => {
  const box = h('div', { class: 'card', style: 'margin-bottom:14px;display:none' });
  const KEY = 'tb_ci_' + appId + (sha ? '_' + sha.slice(0, 7) : '');
  const getOpen = () => { try { return sessionStorage.getItem(KEY) || ''; } catch { return ''; } };
  const setOpen = (v) => { try { v ? sessionStorage.setItem(KEY, v) : sessionStorage.removeItem(KEY); } catch { /* ignore */ } };
  const PT = { running: 'rodando', queued: 'na fila', success: 'passou', failed: 'falhou', cancelled: 'cancelado', skipped: 'ignorado' };
  const KIND = { running: 'running', queued: 'queued', success: 'success', failed: 'failed', cancelled: 'skipped', skipped: 'skipped' };
  const sb = (st) => badge(KIND[st] || 'skipped', PT[st] || st);
  const secs = (n) => n == null ? '' : n >= 60 ? Math.floor(n / 60) + ' min ' + (n % 60) + ' s' : n + ' s';
  const link = (u, t) => u ? h('a', { href: u, target: '_blank', rel: 'noopener noreferrer' }, t) : null;

  const jobsView = async (runId, holder) => {
    try {
      const d = await api('GET', `/api/apps/${appId}/ci/${runId}`);
      fill(holder,
        d.summary && h('div', { class: 'diag-sum', style: 'margin:6px 0' }, d.summary),
        d.hint && h('p', { class: 'hint', style: 'margin:0 0 8px' }, 'Dica: ' + d.hint),
        d.jobs.map(j => h('details', { class: 'check', open: j.status === 'failed' && !j.allow_failure, style: 'display:block;padding:6px 0' },
          h('summary', { style: 'cursor:pointer;list-style:none;display:flex;gap:8px;align-items:center;flex-wrap:wrap' }, sb(j.status), h('b', {}, j.name), j.group && h('span', { class: 'muted' }, j.group), j.allow_failure && h('span', { class: 'chip' }, 'pode falhar'),
            h('span', { class: 'muted' }, secs(j.duration_s)), link(j.url, 'log no provedor ↗')),
          j.steps && j.steps.length ? h('div', { style: 'margin:6px 0 2px 14px' }, j.steps.map(x => h('div', { class: 'row', style: 'gap:8px;font-size:13px;' + (x.status === 'failed' ? 'color:var(--red)' : '') }, h('span', { style: 'width:16px' }, x.status === 'success' ? '✓' : x.status === 'failed' ? '✕' : x.status === 'running' ? '…' : '–'), x.name))) : null)),
        d.log_url && h('div', { style: 'margin-top:6px' }, link(d.log_url, 'Abrir o log do job que falhou ↗')));
    } catch (e) { fill(holder, h('p', { class: 'muted' }, e.message || 'Não foi possível carregar os jobs.')); }
  };

  const load = async () => {
    let r;
    try { r = await api('GET', `/api/apps/${appId}/ci` + (sha ? '?sha=' + encodeURIComponent(sha.slice(0, 40)) : '')); } catch { return; }
    if (!r.available) {
      if (sha || /nem do GitLab/.test(r.reason || '')) return;           // repositório local ou sem CI: não polui a tela
      box.style.display = ''; return fill(box, h('h2', {}, 'CI do repositório'), h('p', { class: 'muted', style: 'margin:0' }, r.reason));
    }
    if (!r.runs.length) { if (sha) return; box.style.display = ''; return fill(box, h('h2', {}, 'CI do repositório'), h('p', { class: 'muted', style: 'margin:0' }, `Nenhuma execução recente em ${r.repo} (branch ${r.branch}). Crie um workflow (GitHub Actions) ou um .gitlab-ci.yml para ver aqui.`)); }
    box.style.display = '';
    let openId = getOpen() || (sha ? r.runs[0].id : '');
    const rows = r.runs.slice(0, sha ? 5 : 8).map(x => {
      const holder = h('div', { style: 'margin:6px 0 4px 6px' });
      const wrap = h('div', { class: 'check', style: 'display:block;padding:8px 0' });
      const head = h('div', { class: 'row', style: 'gap:10px;cursor:pointer', tabindex: 0, role: 'button', 'aria-expanded': String(openId === x.id) },
        sb(x.status), h('b', {}, x.name || 'execução'), h('span', { class: 'mono' }, x.sha), x.event && h('span', { class: 'chip' }, x.event), x.title && h('span', { class: 'muted' }, x.title.slice(0, 50)),
        h('span', { class: 'right muted' }, [secs(x.duration_s), x.started_at ? ago(x.started_at) : ''].filter(Boolean).join(' · ')));
      const toggle = () => { if (holder.childNodes.length) { holder.replaceChildren(); setOpen(''); head.setAttribute('aria-expanded', 'false'); } else { setOpen(x.id); head.setAttribute('aria-expanded', 'true'); fill(holder, h('p', { class: 'muted' }, 'Carregando jobs…')); jobsView(x.id, holder); } };
      head.onclick = toggle; head.onkeydown = (e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); toggle(); } };
      if (openId === x.id) { fill(holder, h('p', { class: 'muted' }, 'Carregando jobs…')); jobsView(x.id, holder); }
      wrap.append(head, holder); return wrap;
    });
    fill(box, h('div', { class: 'row' }, h('h2', { style: 'margin:0' }, sha ? 'CI deste commit' : 'CI do repositório'), h('span', { class: 'muted' }, `${r.provider === 'github' ? 'GitHub Actions' : 'GitLab CI'} · ${r.repo} · ${r.branch}`),
      r.running > 0 && badge('running', r.running + ' rodando')), rows,
      h('p', { class: 'hint', style: 'margin:8px 0 0' }, 'Somente leitura: é o CI da própria aplicação. O deploy continua sendo feito pela pipeline do OpsHub.'));
    if (r.running > 0) setTimeout(() => { if (document.body.contains(box)) load(); }, 7000);
  };
  load();
  return box;
};

})();
