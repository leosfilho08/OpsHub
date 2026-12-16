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
  const toggle = h('button', { class: 'btn sm', onclick: () => { only = !only; toggle.textContent = only ? 'Mostrar log completo' : 'Só linhas de erro'; logEl.textContent = only ? errLines() : (full() || '(sem saída)'); } }, 'Só linhas de erro');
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
})();
