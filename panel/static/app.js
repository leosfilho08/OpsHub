(() => {
'use strict';
const S = { token: null, web: false, csrf: '', user: null, settings: {}, timer: null, seq: 0 };
const ICON = { success: '✓', failed: '✕', running: '●', warning: '!', skipped: '–', pending: '○', queued: '○', waiting: '⏸' };
const LABEL = { success: 'sucesso', failed: 'falhou', running: 'executando', warning: 'alerta', skipped: 'ignorado', pending: 'pendente', queued: 'na fila', waiting: 'aguardando aprovação', checked: 'validado', check_failed: 'validação falhou' };
const ROLE = { viewer: 1, dev: 2, admin: 3 };
const can = (r) => S.user && ROLE[S.user.role] >= ROLE[r];
// ganchos preenchidos por app2.js (telas novas: infraestrutura, clientes, diagrama, previews, cron, IA...)
const EXTRA = { logTools: () => null, netCheck: () => null, views: {}, handlers: {}, tabs: () => [], pipelineExtras: () => null, starters: () => null, notifyCard: () => null, aiCard: () => null };

// ------------------------------------------------------------------ utilidades
function h(tag, attrs, ...kids) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v === false || v == null) continue;
    if (k === 'class') el.className = v;
    else if (k.startsWith('on')) el[k] = v;
    else if (k in el && k !== 'list') el[k] = v;
    else el.setAttribute(k, v === true ? '' : v);
  }
  for (const c of kids.flat(9)) if (c != null && c !== false) el.append(c.nodeType ? c : document.createTextNode(String(c)));
  return el;
}
const svg = (tag, attrs, ...kids) => { const e = document.createElementNS('http://www.w3.org/2000/svg', tag); for (const [k, v] of Object.entries(attrs || {})) e.setAttribute(k, v); kids.forEach(k => e.append(k)); return e; };
function toast(msg, err) { const t = h('div', { class: 'toast' + (err ? ' err' : '') }, msg); document.getElementById('toasts').append(t); setTimeout(() => t.remove(), err ? 7000 : 3500); }
// A sessão do navegador fica num cookie HttpOnly (o JavaScript não consegue lê-lo, então um XSS não leva o token embora); aqui só circula o token anti-CSRF.
const authHeaders = () => ({ ...(S.token ? { Authorization: 'Bearer ' + S.token } : {}), ...(S.csrf ? { 'X-TB-CSRF': S.csrf } : {}) });
const startSession = (r) => { S.web = true; S.csrf = r.csrf || ''; S.user = r.user; try { sessionStorage.removeItem('tb_token'); } catch { /* ignore */ } };
async function api(method, path, body) {
  const r = await fetch(path, { method, credentials: 'same-origin', headers: { 'Content-Type': 'application/json', 'X-TB-Client': 'web', ...authHeaders() }, body: body === undefined ? undefined : JSON.stringify(body) });
  const ct = r.headers.get('content-type') || '';
  const data = ct.includes('json') ? await r.json() : await r.text();
  if (r.status === 401 && (S.token || S.web) && !path.startsWith('/api/login') && !path.startsWith('/api/auth/')) { logout(true); throw new Error('sessão expirada'); }
  if (!r.ok) { const e = new Error((data && data.error) || ('erro ' + r.status)); e.data = data; throw e; }
  return data;
}
const act = async (fn, okMsg) => { try { const r = await fn(); if (okMsg) toast(okMsg); return r; } catch (e) { toast(e.message, true); } };
const ago = (ts) => { if (!ts) return '—'; const s = Math.max(0, Date.now() / 1000 - ts); if (s < 60) return 'agora há pouco'; if (s < 3600) return Math.floor(s / 60) + ' min atrás'; if (s < 86400) return Math.floor(s / 3600) + ' h atrás'; return Math.floor(s / 86400) + ' d atrás'; };
const dur = (a, b) => { if (!a) return '—'; const s = Math.round((b || Date.now() / 1000) - a); return s < 60 ? s + ' s' : Math.floor(s / 60) + ' min ' + (s % 60) + ' s'; };
const when = (ts) => ts ? new Date(ts * 1000).toLocaleString('pt-BR') : '—';
const badge = (st, txt) => h('span', { class: 'badge b-' + st }, txt || LABEL[st] || st);
const sha7 = (s) => (s || '').slice(0, 7) || '—';
const chain = (stages) => h('span', { class: 'chain' }, (stages || []).flatMap((s, i) => [i ? h('u', { class: s.status === 'pending' || s.status === 'skipped' ? '' : 'on' }) : null, h('i', { class: s.status, title: (s.label || s.name) + ': ' + (LABEL[s.status] || s.status) })]));
const mini = (stages) => h('span', { class: 'mini' }, (stages || []).map(s => h('i', { class: s.status, title: s.name + ': ' + (LABEL[s.status] || s.status) })));
const field = (label, input, cls) => h('div', { class: cls || '' }, h('label', {}, label), input);
const empty = (t) => h('div', { class: 'empty' }, t);
// menu "⋯" para ações secundárias (details/summary: abre com Enter/Espaço; Esc ou clique fora fecha)
const menu = (label, ...items) => h('details', { class: 'menu' }, h('summary', { class: 'btn sm', 'aria-label': label, title: label }, '⋯'), h('div', { class: 'menu-list' }, items));
function modal(title, body, onOk, okLabel) {
  const close = () => m.remove();
  const m = h('div', { class: 'modal', onclick: (e) => { if (e.target === m) close(); } },
    h('div', { class: 'card' }, h('h2', {}, title), body, h('div', { class: 'row', style: 'margin-top:16px;justify-content:flex-end' },
      h('button', { class: 'btn', onclick: close }, 'Cancelar'),
      onOk && h('button', { class: 'btn pri', onclick: async () => { if ((await onOk()) !== false) close(); } }, okLabel || 'Salvar'))));
  document.body.append(m);
  const first = m.querySelector('input,select'); if (first) first.focus();
  return close;
}

// ------------------------------------------------------------------ gráficos
const bytes = (n) => n >= 2 ** 30 ? (n / 2 ** 30).toFixed(1) + ' GB' : n >= 2 ** 20 ? (n / 2 ** 20).toFixed(1) + ' MB' : n >= 1024 ? Math.round(n / 1024) + ' KB' : (n || 0) + ' B';
async function download(path, name) {
  try { const r = await fetch(path, { credentials: 'same-origin', headers: authHeaders() }); if (!r.ok) throw new Error((await r.json()).error || 'falha'); const b = await r.blob(); const a = document.createElement('a'); a.href = URL.createObjectURL(b); a.download = name; a.click(); setTimeout(() => URL.revokeObjectURL(a.href), 5000); }
  catch (e) { toast(e.message, true); }
}
function saveJson(obj, name) { const a = document.createElement('a'); a.href = URL.createObjectURL(new Blob([JSON.stringify(obj, null, 2)], { type: 'application/json' })); a.download = name; a.click(); setTimeout(() => URL.revokeObjectURL(a.href), 5000); }
function bars(days) {
  const W = 600, H = 120, max = Math.max(1, ...days.map(d => d.ok + d.failed)), bw = (W - 30) / days.length;
  const el = svg('svg', { class: 'chart', viewBox: `0 0 ${W} ${H}`, preserveAspectRatio: 'none' });
  days.forEach((d, i) => { const x = 26 + i * bw, hh = (H - 22) * d.ok / max, hf = (H - 22) * d.failed / max;
    el.append(svg('rect', { x: x + 2, y: H - 14 - hh, width: bw - 4, height: hh, fill: '#1FBFA8', rx: 2 }), svg('rect', { x: x + 2, y: H - 14 - hh - hf, width: bw - 4, height: hf, fill: '#E5484D', rx: 2 }));
    if (i % 2 === 0) el.append(svg('text', { x: x + 2, y: H - 2 }, d.day.slice(8))); });
  el.append(svg('text', { x: 2, y: 12 }, String(max)));
  return el;
}
function chart(points, key, o = {}) {
  const W = 600, H = 120, pl = 34, pb = 16, pt = 8;
  const el = svg('svg', { class: 'chart', viewBox: `0 0 ${W} ${H}`, preserveAspectRatio: 'none' });
  if (!points.length) { el.append(svg('text', { x: 40, y: 60 }, 'sem dados ainda (coletamos a cada ~15 s)')); return el; }
  const vals = points.map(p => p[key] || 0), max = o.max || Math.max(1, ...vals) * 1.15;
  const t0 = points[0].ts, t1 = points[points.length - 1].ts || t0 + 1, span = Math.max(1, t1 - t0);
  const X = (t) => pl + (t - t0) / span * (W - pl - 6), Y = (v) => pt + (1 - v / max) * (H - pt - pb);
  for (const f of [0, .5, 1]) { el.append(svg('line', { x1: pl, x2: W - 6, y1: Y(max * f), y2: Y(max * f), stroke: '#E8ECF0' }), svg('text', { x: 2, y: Y(max * f) + 3 }, (max * f).toFixed(max < 10 ? 1 : 0) + (o.unit || ''))); }
  const d = points.map((p, i) => (i ? 'L' : 'M') + X(p.ts).toFixed(1) + ' ' + Y(p[key] || 0).toFixed(1)).join(' ');
  el.append(svg('path', { d: d + ` L${X(t1)} ${H - pb} L${X(t0)} ${H - pb} Z`, fill: (o.color || '#1FBFA8') + '22' }), svg('path', { d, fill: 'none', stroke: o.color || '#1FBFA8', 'stroke-width': 2 }));
  return el;
}
function spark(points, key, color) { const c = chart(points.slice(-40), key, { color }); c.setAttribute('class', 'spark'); c.querySelectorAll('text,line').forEach(n => n.remove()); const area = c.querySelector('path'); if (area) area.remove(); return c; }

// ------------------------------------------------------------------ autenticação e layout
function logout(silent) { if (!silent && (S.token || S.web)) api('POST', '/api/logout').catch(() => {}); S.token = null; S.web = false; S.csrf = ''; S.user = null; try { sessionStorage.removeItem('tb_token'); } catch { /* ignore */ } renderLogin(); }
function renderLogin() {
  if (EXTRA.login) return EXTRA.login();
  const app = document.getElementById('app'); app.replaceChildren();
  const u = h('input', { placeholder: 'usuário', autocomplete: 'username' }), p = h('input', { type: 'password', placeholder: 'senha', autocomplete: 'current-password' });
  const code = h('input', { placeholder: '000000 ou código de recuperação', autocomplete: 'one-time-code', inputmode: 'numeric', maxlength: 16 }), codeBox = h('div', { style: 'display:none' }, field('Código de verificação', code));
  const go = async () => { try { const r = await api('POST', '/api/login', { username: u.value, password: p.value, code: code.value }); startSession(r); boot(); }
    catch (e) { if (e.data && e.data.need_2fa) { codeBox.style.display = ''; code.focus(); if (code.value) toast(e.message, true); } else toast(e.message, true); } };
  p.onkeydown = code.onkeydown = (e) => { if (e.key === 'Enter') go(); };
  app.append(h('div', { class: 'login' }, h('div', { class: 'card' },
    brandEl(true),
    S.brand.tagline && h('p', { class: 'muted', style: 'margin:0 0 6px' }, S.brand.tagline), field('Usuário', u), field('Senha', p), codeBox,
    h('button', { class: 'btn pri', style: 'width:100%;margin-top:18px', onclick: go }, 'Entrar'),
    S.brand.footer && h('div', { class: 'foot' }, S.brand.footer))));
  u.focus();
}
const IC = { '#/infra': 'M12 2l9 5v10l-9 5-9-5V7z M12 12l9-5 M12 12v10 M12 12L3 7', '#/clients': 'M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2 M9 11a4 4 0 1 0 0-8 4 4 0 0 0 0 8z M22 21v-2a4 4 0 0 0-3-3.9 M16 3.1a4 4 0 0 1 0 7.8', '#/': 'M3 3h7v9H3z M14 3h7v5h-7z M14 12h7v9h-7z M3 16h7v5H3z', '#/apps': 'M21 8l-9-5-9 5v8l9 5 9-5z M3 8l9 5 9-5 M12 13v8', '#/diagram': 'M6 3h5v5H6z M13 16h5v5h-5z M3 16h5v5H3z M8.5 8v4h7v4 M8.5 12v4',  '#/docker': 'M12 3l9 5-9 5-9-5z M3 13l9 5 9-5',
  '#/databases': 'M4 6c0-1.7 3.6-3 8-3s8 1.3 8 3-3.6 3-8 3-8-1.3-8-3z M4 6v12c0 1.7 3.6 3 8 3s8-1.3 8-3V6 M4 12c0 1.7 3.6 3 8 3s8-1.3 8-3', '#/backups': 'M3 4h18v4H3z M5 8v12h14V8 M10 12h4',
  '#/groups': 'M21 2l-9.6 9.6 M15.5 7.5l3 3 M7.5 21a5.5 5.5 0 1 1 3.9-9.4', '#/servers': 'M3 4h18v6H3z M3 14h18v6H3z M7 7h.01 M7 17h.01', '#/monitoring': 'M22 12h-4l-3 9L9 3l-3 9H2',
  '#/checks': 'M12 3l8 3v6c0 5-3.5 8-8 9-4.5-1-8-4-8-9V6z M8.5 12l2.5 2.5L16 9.5', '#/security': 'M5 11h14v10H5z M8 11V7a4 4 0 0 1 8 0v4', '#/github': 'M6 3v12 M18 9a3 3 0 1 0 0-6 3 3 0 0 0 0 6z M6 21a3 3 0 1 0 0-6 3 3 0 0 0 0 6z M18 9a9 9 0 0 1-9 9',
  '#/doctor': 'M22 11.1V12a10 10 0 1 1-5.9-9.1 M22 4L12 14l-3-3',
  '#/inbox': 'M18 8a6 6 0 0 0-12 0c0 7-3 9-3 9h18s-3-2-3-9 M13.7 21a2 2 0 0 1-3.4 0', '#/ansible': 'M14.7 6.3a4 4 0 0 0-5.4 5.4L3 18v3h3l6.3-6.3a4 4 0 0 0 5.4-5.4l-2.6 2.6-2.4-.6-.6-2.4z', '#/audit': 'M8 6h13 M8 12h13 M8 18h13 M3 6h.01 M3 12h.01 M3 18h.01',
  '#/users': 'M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2 M9 11a4 4 0 1 0 0-8 4 4 0 0 0 0 8z M22 21v-2a4 4 0 0 0-3-3.9 M16 3.1a4 4 0 0 1 0 7.8', '#/settings': 'M4 21v-7 M4 10V3 M12 21v-9 M12 8V3 M20 21v-5 M20 12V3 M1 14h6 M9 8h6 M17 16h6', more: 'M4 6h16 M4 12h16 M4 18h16' };
const icon = (k) => { const s = svg('svg', { viewBox: '0 0 24 24', width: 22, height: 22, fill: 'none', stroke: 'currentColor', 'stroke-width': 1.8, 'stroke-linecap': 'round', 'stroke-linejoin': 'round', 'aria-hidden': 'true' }); s.append(svg('path', { d: IC[k] || IC.more })); return s; };
const NAV = [['#/', 'Visão geral', '◧'], ['#/inbox', 'Notificações', '🔔'], ['#/diagram', 'Diagrama', ''], ['#/apps', 'Aplicações', '▣'], ['#/docker', 'Containers', '▦'], ['#/databases', 'Bancos de dados', '▤'], ['#/backups', 'Backups', '⛁'], ['#/groups', 'Variáveis comuns', '⚿'], ['#/servers', 'Servidores', '▥'], ['#/monitoring', 'Monitoramento', '◎'], ['#/checks', 'Verificações', '✓'], ['#/security', 'Segurança', '◈'], ['#/github', 'GitHub e GitLab', '⌥'], ['#/ansible', 'Ansible', '⚒'], ['#/infra', 'Infraestrutura', '⛭', 'dev'], ['#/clients', 'Clientes', '☷', 'dev'], ['#/migration', 'Migração AWS', '☁', 'admin'], ['#/catalog', 'Catálogo', '❖', 'admin'], ['#/devsecops', 'DevSecOps', '⛨', 'admin'], ['#/access', 'Acesso e login', '⚷', 'admin'], ['#/doctor', 'Diagnóstico', '✚', 'dev'],
  ['#/audit', 'Auditoria', '☰', 'admin'], ['#/users', 'Usuários', '☺', 'admin'], ['#/settings', 'Configurações', '⚙']];
const PRIMARY = ['#/', '#/apps', '#/docker', '#/inbox'];
function applyTheme(t) { try { localStorage.setItem('tb_theme', t); } catch { /* ignore */ } if (t === 'auto') delete document.documentElement.dataset.theme; else document.documentElement.dataset.theme = t; }
try { const t = localStorage.getItem('tb_theme'); if (t && t !== 'auto') document.documentElement.dataset.theme = t; if (localStorage.getItem('tb_lite') === '1') document.documentElement.classList.add('lite'); } catch { /* ignore */ }
const liteSwitch = () => { const i = h('input', { type: 'checkbox', checked: document.documentElement.classList.contains('lite'), onchange: () => { document.documentElement.classList.toggle('lite', i.checked); try { localStorage.setItem('tb_lite', i.checked ? '1' : '0'); } catch { /* ignore */ } } }); return h('label', { class: 'switch', style: 'margin-top:12px' }, i, h('span', { class: 'sw' }), h('span', {}, h('b', {}, 'Modo leve'), h('span', { class: 'hint', style: 'display:block' }, 'Sem desfoque nem brilho no fundo: usa menos placa de vídeo e bateria (vale só para este navegador).'))); };
const themeSeg = () => { const cur = document.documentElement.dataset.theme || 'auto'; const seg = h('div', { class: 'seg', role: 'group', 'aria-label': 'Tema' }, [['auto', 'Auto'], ['light', 'Claro'], ['dark', 'Escuro']].map(([k, l]) => h('button', { class: k === cur ? 'on' : '', onclick: () => { applyTheme(k); seg.querySelectorAll('button').forEach(b => b.classList.toggle('on', b.textContent === l)); } }, l))); return seg; };
// Menu em grupos recolhíveis (o estado de cada grupo fica salvo neste navegador)
const NAV_GROUPS = [['Operação', ['#/', '#/inbox', '#/apps', '#/docker', '#/databases', '#/backups', '#/catalog']], ['Infraestrutura', ['#/servers', '#/diagram', '#/infra', '#/groups', '#/ansible', '#/migration']],
  ['Qualidade e segurança', ['#/monitoring', '#/checks', '#/security', '#/devsecops']], ['Integrações', ['#/github', '#/clients']], ['Administração', ['#/audit', '#/users', '#/access', '#/settings']]];
const groupOfNav = (href) => (NAV_GROUPS.find(g => g[1].includes(href)) || ['Outros'])[0];
const navOpen = () => { try { return JSON.parse(localStorage.getItem('tb_nav') || '{}'); } catch { return {}; } };
const navSave = (o) => { try { localStorage.setItem('tb_nav', JSON.stringify(o)); } catch { /* ignore */ } };
const initials = (n) => (n || '?').split(/[\s._-]+/).filter(Boolean).slice(0, 2).map(x => x[0]).join('').toUpperCase() || '?';
function groupedNav(items, onPick) {
  const open = navOpen(), here = '#/' + (location.hash.replace(/^#\/?/, '').split('/')[0] || '');
  const names = [...NAV_GROUPS.map(g => g[0]), 'Outros'];
  return names.map(name => {
    const list = items.filter(n => groupOfNav(n[0]) === name).sort((x, y) => { const g = NAV_GROUPS.find(q => q[0] === name); return g ? g[1].indexOf(x[0]) - g[1].indexOf(y[0]) : 0; });
    if (!list.length) return null;
    const isOpen = open[name] !== false || list.some(n => n[0] === here);
    const box = h('div', { class: 'ng' + (isOpen ? ' open' : ''), 'data-g': name });
    const btn = h('button', { class: 'ng-h', 'aria-expanded': String(isOpen), onclick: () => { const o = navOpen(), now = !box.classList.contains('open'); box.classList.toggle('open', now); btn.setAttribute('aria-expanded', String(now)); o[name] = now; navSave(o); } }, h('span', {}, name), h('i', { class: 'chev' }));
    box.append(btn, h('div', { class: 'ng-b' }, list.map(n => h('a', { href: n[0], 'data-h': n[0], 'data-t': n[1].toLowerCase(), class: PRIMARY.includes(n[0]) ? '' : 'hide-m', onclick: onPick }, h('span', {}, icon(n[0])), n[1]))));
    return box;
  });
}
function openMore() {
  const close = () => { scrim.remove(); sheet.remove(); };
  const here = '#/' + (location.hash.replace(/^#\/?/, '').split('/')[0] || '');
  const items = NAV.filter(n => !n[3] || can(n[3]));
  const scrim = h('div', { class: 'scrim', onclick: close });
  const sections = [...NAV_GROUPS.map(g => g[0]), 'Outros'].map(name => { const l = items.filter(n => groupOfNav(n[0]) === name); return l.length ? [h('div', { class: 'sh-t' }, name), h('div', { class: 'tiles' }, l.map(n => h('a', { class: 'tile' + (n[0] === here ? ' on' : ''), href: n[0], onclick: close }, h('span', {}, icon(n[0])), n[1])))] : null; });
  const sheet = h('div', { class: 'sheet', role: 'dialog', 'aria-label': 'Menu' }, h('div', { class: 'grab' }), sections,
    h('div', { class: 'foot' }, h('div', {}, h('b', {}, S.user.username), ' ', badge(S.user.role, S.user.role)), h('button', { class: 'btn sm right', onclick: () => { close(); logout(); } }, 'Sair')));
  document.body.append(scrim, sheet);
}
function shell() {
  const app = document.getElementById('app'); app.replaceChildren();
  const items = NAV.filter(n => !n[3] || can(n[3]));
  const q = h('input', { class: 'nav-q', type: 'search', placeholder: 'Buscar no menu  ( / )', 'aria-label': 'Buscar no menu', autocomplete: 'off' });
  const nav = h('nav', { class: 'nav', id: 'nav' }, groupedNav(items), h('button', { class: 'nav-more', onclick: openMore, 'aria-label': 'Mais opções' }, h('span', {}, icon('more')), 'Mais'), h('div', { class: 'nav-none', style: 'display:none' }, 'Nada encontrado'));
  q.oninput = () => { const t = q.value.trim().toLowerCase(); let any = false; nav.querySelectorAll('.ng').forEach(g => { let n = 0; g.querySelectorAll('a').forEach(a => { const ok = !t || a.dataset.t.includes(t); a.style.display = ok ? '' : 'none'; if (ok) n++; }); g.style.display = n ? '' : 'none'; if (t && n) g.classList.add('open'); any = any || !!n; }); nav.querySelector('.nav-none').style.display = any ? 'none' : ''; };
  q.onkeydown = (e) => { if (e.key === 'Enter') { const a = [...nav.querySelectorAll('.ng a')].find(x => x.style.display !== 'none'); if (a) { location.hash = a.getAttribute('href'); q.value = ''; q.oninput(); q.blur(); } } if (e.key === 'Escape') { q.value = ''; q.oninput(); q.blur(); } };
  document.addEventListener('keydown', (e) => { if (e.key === '/' && !/INPUT|TEXTAREA|SELECT/.test(document.activeElement.tagName) && !e.ctrlKey && !e.metaKey) { e.preventDefault(); q.focus(); } });
  app.append(h('div', { class: 'shell' },
    h('aside', { class: 'side' }, brandEl(), h('div', { class: 'nav-s' }, q), nav,
      h('div', { class: 'sp' }), h('div', { class: 'who' }, h('span', { class: 'av' }, initials(S.user.username)), h('div', { class: 'wm' }, h('b', {}, S.user.username), badge(S.user.role, S.user.role)), h('a', { href: '#', class: 'out', title: 'Sair', onclick: (e) => { e.preventDefault(); logout(); } }, 'Sair'))),
    h('main', { class: 'main', id: 'main' })));
}
S.brand = { name: 'OpsHub', tagline: '', logo: '', logo_url: '/img/opshub-96.png', hero_url: '/img/opshub-320.png', logo_mode: 'mark', color: '#2563EB', footer: '' };
function brandEl(hero) {
  const b = S.brand, el = h('div', { class: 'brand' + (hero ? ' hero' : '') });
  if (b.logo && b.logo_mode === 'wordmark') el.append(h('img', { class: 'logo', src: b.logo, alt: b.name }));
  else { el.append(h('img', { class: 'mark', src: hero ? (b.hero_url || b.logo_url) : b.logo_url, alt: '', width: hero ? 112 : 30, height: hero ? 112 : 30 }), h('span', { class: 'bn' }, b.name)); }
  return el;
}
async function loadBrand() { try { S.brand = await api('GET', '/api/brand'); } catch { /* usa o padrão */ } }
async function boot() {
  await loadBrand();
  if (EXTRA.publicRoute && EXTRA.publicRoute()) return;
  try { sessionStorage.removeItem('tb_token'); } catch { /* ignore */ }      // resto de versões antigas, que guardavam o token no JavaScript
  try { S.user = await api('GET', '/api/me'); if (S.user.csrf) { S.csrf = S.user.csrf; S.web = true; } else if (!S.token) return renderLogin(); S.settings = await api('GET', '/api/settings'); } catch { return renderLogin(); }
  if (S.user.must_2fa) return EXTRA.force2fa();
  shell(); render();
}

// ------------------------------------------------------------------ roteador
window.addEventListener('hashchange', () => S.user && render());
// Cartões que se atualizam sozinhos (CI, lado a lado, commits) sobrevivem às atualizações automáticas da mesma tela:
// recriá-los a cada 3 s fazia a tela piscar ("Carregando…" → conteúdo) e refazia as mesmas consultas.
const KEEP = new Map(); let KEEP_HASH = '';
const keep = (key, make) => { if (!KEEP.has(key)) { const n = make(); if (!n) return n; KEEP.set(key, n); } return KEEP.get(key); };
async function render() {
  clearTimeout(S.timer); const my = ++S.seq;
  if (location.hash !== KEEP_HASH) { KEEP.clear(); KEEP_HASH = location.hash; }
  const parts = (location.hash.replace(/^#\/?/, '') || '').split('/');
  const hash = '#/' + (parts[0] || '');
  document.querySelectorAll('#nav a').forEach(a => a.classList.toggle('on', a.dataset.h === hash)); const mb = document.querySelector('.nav-more'); if (mb) mb.classList.toggle('on', !PRIMARY.includes(hash));
  const main = document.getElementById('main'); if (!main) return;
  let view;
  try {
    const R = { '': viewOverview, apps: parts[1] === 'new' ? viewNewApp : parts[1] ? viewApp : viewApps, databases: viewDatabases, docker: viewDocker, backups: viewBackups, groups: viewGroups, servers: viewServers, monitoring: viewMonitoring, security: viewSecurity, checks: viewChecks, github: viewGithub, ansible: viewAnsible, audit: viewAudit, users: viewUsers, settings: viewSettings, ...EXTRA.views };
    view = await (R[parts[0]] || viewOverview)(parts);
  } catch (e) { view = { node: h('div', { class: 'card' }, h('h2', {}, 'Não foi possível carregar'), h('p', {}, e.message)) }; }
  if (my !== S.seq) return;
  const focused = main.contains(document.activeElement) && /INPUT|TEXTAREA|SELECT/.test(document.activeElement.tagName);
  const again = main.dataset.keep === location.hash;
  decorateTables(view.node);
  // Atualização automática que não mudou nada: mantém a tela como está (trocar por uma cópia idêntica fazia a página piscar e perder a rolagem).
  const same = again && main.childElementCount === 1 && ![...KEEP.values()].some(n => view.node.contains(n)) && main.firstElementChild.outerHTML === view.node.outerHTML;
  if (!same && !(view.poll && focused && again)) { main.replaceChildren(view.node); }
  main.dataset.keep = location.hash; decorateTables(main);
  S.polling = !!view.poll; if (view.poll) armPoll(view.every || 3000);
}
// Atualização automática econômica: não consulta com a aba escondida nem com um modal aberto; ao voltar para a aba, atualiza na hora.
function armPoll(ms) { S.timer = setTimeout(function tick() { if (document.hidden || document.querySelector('.modal')) { S.timer = setTimeout(tick, 5000); return; } render(); }, ms); }
document.addEventListener('visibilitychange', () => { if (!document.hidden && S.user && S.polling) { clearTimeout(S.timer); render(); } });
function decorateTables(root) { root.querySelectorAll('table').forEach(t => { const hs = [...t.querySelectorAll('thead th')].map(x => x.textContent); if (!hs.length) return; t.classList.add('rt'); t.querySelectorAll('tbody tr').forEach(tr => [...tr.children].forEach((td, i) => td.setAttribute('data-label', hs[i] || ''))); }); }
const go = (hash) => { if (location.hash === hash) render(); else location.hash = hash; };
const head = (title, sub, ...actions) => h('div', { class: 'bar' }, h('div', { class: 'grow' }, h('h1', {}, title), sub && h('div', { class: 'muted' }, sub)), actions);

// ------------------------------------------------------------------ visão geral
// "Grade de Bits": cada pipeline vira um quadrado (verde = sucesso, vermelho = falhou, azul = rodando); o mais recente fica à direita.
const bitGrid = (recent, appId, n = 8) => {
  const r = (recent || []).slice(-n), pad = n - r.length, cnt = {};
  r.forEach(d => { cnt[d.status] = (cnt[d.status] || 0) + 1; });
  const resumo = r.length ? Object.entries(cnt).map(([k, v]) => v + ' ' + (LABEL[k] || k)).join(', ') : 'nenhum ainda';
  return h('span', { class: 'bits', role: 'img', 'aria-label': `Últimos ${n} pipelines: ${resumo}` },
    Array.from({ length: pad }, () => h('i', { 'aria-hidden': 'true' })),
    r.map(d => h('a', { href: `#/apps/${appId}/pipelines/${d.id}`, title: `#${d.id}: ${LABEL[d.status] || d.status}`, tabindex: '-1', 'aria-hidden': 'true' }, h('i', { class: d.status }))));
};
async function viewOverview() {
  const ov = await api('GET', '/api/overview');
  const d = ov.dora;
  const state = (a) => a.running_pipeline ? 'busy' : a.current && a.sample && a.sample.healthy ? 'live' : (a.current || (a.last_deployment && a.last_deployment.status === 'failed')) ? 'attn' : 'new';
  const order = { attn: 0, busy: 1, live: 2, new: 3 };
  const apps = [...ov.apps].sort((x, y) => order[state(x)] - order[state(y)] || x.name.localeCompare(y.name));
  const cards = await Promise.all(apps.map(async a => {
    const m = a.current ? await api('GET', `/api/apps/${a.id}/metrics?hours=1`).catch(() => []) : [];
    const s = a.sample, st = state(a), run = a.running_pipeline, ld = a.last_deployment;
    const status = run ? badge('running', 'pipeline rodando') : a.current ? badge(s && s.healthy ? 'success' : 'failed', s && s.healthy ? 'no ar' : 'fora do ar') : badge('skipped', 'não publicada');
    return h('article', { class: 'card appc ' + st, 'aria-labelledby': 'app-' + a.id },
      h('div', { class: 'ah' }, h('b', {}, h('a', { href: '#/apps/' + a.id, id: 'app-' + a.id }, a.name)), status),
      h('div', { class: 'sub' }, a.current ? [h('span', { class: 'mono' }, sha7(a.current.commit_sha)), ' · ', (a.current.commit_msg || 'sem mensagem').slice(0, 70)] : 'Ainda não publicada'),
      h('div', { class: 'hist' }, bitGrid(a.recent, a.id),
        ld ? h('span', {}, h('span', { class: 'sr-only' }, 'Último pipeline: '), LABEL[ld.status] || ld.status, ' · ', ago(ld.finished_at || ld.started_at)) : h('span', {}, 'nenhum pipeline ainda')),
      a.current && s ? h('div', { class: 'met' }, h('span', {}, 'CPU ', h('b', {}, s.cpu.toFixed(1) + '%')), h('span', {}, 'Mem ', h('b', {}, Math.round(s.mem_mb) + ' MB')), h('span', {}, 'Resposta ', h('b', {}, Math.round(s.latency_ms) + ' ms')),
        m.length ? h('span', { class: 'right', 'aria-hidden': 'true' }, spark(m, 'cpu', 'currentColor')) : '') : '',
      h('div', { class: 'acts' },
        can('dev') && h('button', { class: 'btn sm' + (a.current ? '' : ' pri'), disabled: run, onclick: () => act(() => api('POST', `/api/apps/${a.id}/deploy`), 'Pipeline iniciado').then(r => r && go(`#/apps/${a.id}/pipelines/${r.deployment}`)) }, run ? 'Rodando…' : 'Deploy agora'),
        st === 'attn' && ld && ld.status === 'failed' && h('a', { class: 'btn sm', href: `#/apps/${a.id}/pipelines/${ld.id}` }, 'Ver o erro'),
        a.current && h('a', { class: 'btn sm', href: a.url, target: '_blank', rel: 'noopener' }, 'Abrir', h('span', { class: 'sr-only' }, ' (nova aba)'))));
  }));
  const failing = apps.filter(a => state(a) === 'attn'), live = apps.filter(a => state(a) === 'live').length;
  const k = (v, l, cls, sub) => h('div', { class: 'k' + (cls ? ' ' + cls : '') }, h('b', {}, v ?? '—'), h('span', {}, l), sub && h('small', {}, sub));
  const onb = EXTRA.onboardingCard ? await EXTRA.onboardingCard().catch(() => null) : null;
  const node = h('div', {}, head('Visão geral', 'O que está no ar, o que falhou e o que fazer agora', can('dev') && h('a', { class: 'btn pri', href: '#/apps/new' }, '+ Nova aplicação')),
    onb,
    h('section', { class: 'card kpis', 'aria-label': 'Indicadores da plataforma' },
      k(live + ' / ' + ov.apps.length, 'aplicações no ar', live && live === ov.apps.length ? 'ok' : ''),
      k(ov.running_pipelines, 'pipelines rodando'),
      k(d.deploys_30d, 'deploys em 30 dias', '', d.rollbacks_30d ? d.rollbacks_30d + ' rollback(s)' : 'nenhum rollback'),
      k(d.success_rate == null ? '—' : d.success_rate + '%', 'taxa de sucesso', d.success_rate != null && d.success_rate < 50 ? 'bad' : ''),
      k(d.avg_pipeline_s == null ? '—' : d.avg_pipeline_s + ' s', 'duração média do pipeline'),
      h('a', { class: 'k', href: '#/databases', style: 'text-decoration:none' }, h('b', {}, ov.databases), h('span', {}, 'bancos de dados'))),
    failing.length ? h('div', { class: 'attnbar', role: 'note' }, h('b', {}, failing.length === 1 ? '1 aplicação precisa de atenção' : failing.length + ' aplicações precisam de atenção'),
      h('span', { class: 'muted' }, 'o último pipeline falhou ou a app está fora do ar. Abra "Ver o erro" no cartão para o diagnóstico.')) : null,
    h('div', { class: 'sech' }, h('h2', {}, 'Aplicações'), h('span', { class: 'n' }, ov.apps.length + ' no total'),
      h('span', { class: 'r muted', style: 'font-size:12.5px' }, h('span', { class: 'bits', 'aria-hidden': 'true' }, h('i', { class: 'success' })), ' sucesso ', h('span', { class: 'bits', 'aria-hidden': 'true' }, h('i', { class: 'failed' })), ' falhou ', h('span', { class: 'bits', 'aria-hidden': 'true' }, h('i', { class: 'running' })), ' rodando · últimos 8 pipelines')),
    cards.length ? h('div', { class: 'grid g3' }, cards) : h('div', { class: 'card' }, empty('Nenhuma aplicação ainda. Clique em "+ Nova aplicação" para publicar a primeira a partir de um repositório Git.')));
  return { node, poll: true, every: ov.running_pipelines > 0 ? 3000 : 20000 };
}

// ------------------------------------------------------------------ aplicações
function importApp() {
  const file = h('input', { type: 'file', accept: '.json' }), url = h('input', { placeholder: 'https://github.com/org/repo.git (vazio = usar o do arquivo)' }), name = h('input', { placeholder: 'novo nome (opcional)' });
  modal('Importar configuração de aplicação', h('div', {}, h('p', { class: 'muted' }, 'Cria uma aplicação a partir de um arquivo exportado. Segredos nunca vão no arquivo: o painel avisa quais precisam ser preenchidos.'), field('Arquivo .json', file), field('Repositório', url), field('Nome', name)),
    async () => { if (!file.files[0]) { toast('escolha o arquivo', true); return false; } let data; try { data = JSON.parse(await file.files[0].text()); } catch { toast('arquivo inválido', true); return false; }
      const r = await act(() => api('POST', '/api/apps/import', { data, repo_url: url.value || undefined, name: name.value || undefined }), 'Aplicação importada'); if (!r) return false;
      if (r.missing_secrets.length || r.notes.length) alert('Atenção:\n' + [...r.missing_secrets.map(k => 'preencher o segredo ' + k), ...r.notes].join('\n')); go('#/apps/' + r.id + '/env'); }, 'Importar');
}
async function viewApps() {
  const apps = await api('GET', '/api/apps');
  const node = h('div', {}, head('Aplicações', null, can('dev') && h('button', { class: 'btn', onclick: importApp }, 'Importar configuração'), can('admin') && h('button', { class: 'btn', onclick: async () => { const x = await act(() => api('GET', '/api/export')); if (x) saveJson(x, 'terabits-painel.json'); } }, 'Exportar tudo'), can('dev') && h('a', { class: 'btn pri', href: '#/apps/new' }, '+ Nova aplicação')),
    h('div', { class: 'card' }, apps.length ? h('table', {}, h('thead', {}, h('tr', {}, ['Nome', 'Repositório', 'Branch', 'Versão atual', 'Último pipeline', 'Endereço'].map(x => h('th', {}, x)))),
      h('tbody', {}, apps.map(a => h('tr', {}, h('td', {}, h('a', { href: '#/apps/' + a.id }, a.name)), h('td', { class: 'muted' }, a.repo_url), h('td', {}, a.branch),
        h('td', { class: 'mono' }, a.current ? sha7(a.current.commit_sha) : '—'), h('td', {}, a.last_deployment ? [badge(a.last_deployment.status), ' ', ago(a.last_deployment.started_at)] : '—'),
        h('td', {}, a.current ? h('a', { href: a.url, target: '_blank', rel: 'noopener' }, a.url) : '—'))))) : empty('Nenhuma aplicação cadastrada.')));
  return { node, poll: true };
}
async function viewNewApp() {
  const tpls = await api('GET', '/api/templates'), f = {}; let tplSel = null; const inp = (k, ph, v, type) => (f[k] = h('input', { placeholder: ph || '', value: v || '', type: type || 'text' }));
  const preset = () => { f.name.value = 'hello-api'; f.context_dir.value = 'apps/hello-api'; f.container_port.value = '3000'; f.health_path.value = '/health'; f.test_image.value = 'node:22-alpine'; f.test_command.value = 'npm test'; };
  const dock = h('pre', { class: 'log', style: 'display:none;margin-top:10px' }), tomlBox = h('pre', { class: 'log', style: 'display:none;margin-top:10px' });
  const useTpl = (t) => { tplSel = t; f.container_port.value = t.container_port; f.health_path.value = t.health_path; f.test_image.value = t.test_image; f.test_command.value = t.test_command;
    dock.style.display = tomlBox.style.display = 'block'; dock.textContent = '# Dockerfile sugerido\n' + t.dockerfile; tomlBox.textContent = '# terabits.toml sugerido (na raiz do repositório)\n' + t.terabits_toml; };
  const node = h('div', {}, head('Nova aplicação', 'Cadastre o repositório; o pipeline faz o resto'), await EXTRA.starters(),
    h('div', { class: 'card', style: 'margin-bottom:14px' }, h('h2', {}, 'Comece por um modelo'), h('div', { class: 'row', style: 'flex-wrap:wrap' }, tpls.map(t => h('button', { class: 'btn', onclick: () => useTpl(t) }, t.name))),
      h('p', { class: 'muted' }, 'O modelo preenche porta, health check e testes, e mostra um Dockerfile e um terabits.toml de exemplo com boas práticas (usuário não-root, HEALTHCHECK, versão da imagem fixa).'), dock, tomlBox),
    h('div', { class: 'card' }, h('div', { class: 'row', style: 'margin-bottom:6px' }, h('button', { class: 'btn sm', onclick: preset }, 'Preencher com o exemplo hello-api'), h('span', { class: 'muted' }, 'depois informe o endereço do repositório do projeto')),
      h('div', { class: 'form' },
        field('Nome (minúsculas, números e hífen)', inp('name', 'minha-api')), field('Endereço do repositório Git', inp('repo_url', 'https://github.com/org/repo.git')),
        field('Token de acesso (só para repositório privado)', inp('git_token', 'opcional', '', 'password')), field('Branch', inp('branch', 'main', 'main')),
        field('Pasta do código dentro do repositório', inp('context_dir', '.', '.')), field('Dockerfile', inp('dockerfile', 'Dockerfile', 'Dockerfile')),
        field('Porta do container', inp('container_port', '3000', '3000', 'number')), field('Caminho do health check', inp('health_path', '/health', '/health')),
        field('Imagem para rodar os testes (opcional)', inp('test_image', 'node:22-alpine')), field('Comando de testes (opcional)', inp('test_command', 'npm test'))),
      h('div', { class: 'row', style: 'margin-top:14px' }, h('label', { class: 'row', style: 'display:flex;align-items:center;font-size:inherit;color:inherit;margin:0;color:inherit' }, f.auto = h('input', { type: 'checkbox', checked: true, style: 'width:auto' }), 'Publicar automaticamente a cada novo commit'),
        h('label', { class: 'row', style: 'display:flex;align-items:center;font-size:inherit;color:inherit;margin:0;color:inherit' }, f.trivy = h('input', { type: 'checkbox', style: 'width:auto' }), 'Varredura de vulnerabilidades (Trivy; mais lenta)')),
      h('div', { class: 'row', style: 'margin-top:16px' }, h('button', { class: 'btn pri', onclick: async () => {
        const body = Object.fromEntries(Object.entries(f).filter(([k]) => !['auto', 'trivy'].includes(k)).map(([k, e]) => [k, e.value]));
        body.auto_deploy = f.auto.checked; body.trivy = f.trivy.checked; body.container_port = Number(body.container_port);
        const r = await act(() => api('POST', '/api/apps', body), 'Aplicação criada'); if (!r) return;
        const d = await act(() => api('POST', `/api/apps/${r.id}/deploy`), 'Primeiro pipeline iniciado'); go(d ? `#/apps/${r.id}/pipelines/${d.deployment}` : '#/apps/' + r.id);
      } }, 'Criar e publicar'), h('a', { class: 'btn', href: '#/apps' }, 'Cancelar'))));
  return { node };
}

async function viewApp(parts) {
  const id = parts[1], tab = parts[2] || 'pipelines';
  const a = await api('GET', '/api/apps/' + id);
  // abas em dois grupos: acompanhar (pipelines, versões, logs, métricas, histórico) e configurar (variáveis, bancos, pipeline, configuração...)
  const tabs = [['pipelines', 'Pipelines'], ['versions', 'Versões e rollback'], ['logs', 'Logs'], ['metrics', 'Métricas'], ['commits', 'Histórico'], ['env', 'Variáveis'], ['dbs', 'Bancos'], ['flow', 'Configurar pipeline'], ['config', 'Configuração'], ...EXTRA.tabs(a)];
  const up = a.current && a.sample && a.sample.healthy;
  const header = head(a.name, [a.repo_url, ' · branch ', a.branch, a.preview_of && [' · ', h('a', { href: '#/apps/' + a.preview_of }, 'preview do PR #' + a.pr_number)]], a.current && h('a', { class: 'btn', href: a.domain_url || a.url, target: '_blank', rel: 'noopener' }, 'Abrir aplicação'),
    can('dev') && h('button', { class: 'btn', disabled: a.running_pipeline || !a.current, onclick: () => act(() => api('POST', `/api/apps/${id}/restart`), 'Container reiniciado') }, 'Reiniciar'),
    can('dev') && h('button', { class: 'btn pri', disabled: a.running_pipeline, onclick: () => act(() => api('POST', `/api/apps/${id}/deploy`), 'Pipeline iniciado').then(r => r && go(`#/apps/${id}/pipelines/${r.deployment}`)) }, 'Deploy agora'));
  const status = h('div', { class: 'row', style: 'margin:-8px 0 8px' }, h('span', { class: 'dot ' + (a.running_pipeline ? 'run' : up ? 'ok' : a.current ? 'bad' : '') }),
    a.running_pipeline ? 'pipeline em execução' : a.current ? (up ? 'no ar e saudável' : 'sem resposta no health check') : 'ainda não publicada', a.current && [' · versão ', h('b', { class: 'mono' }, sha7(a.current.commit_sha))],
    a.replicas > 1 && [' · ', h('b', {}, (a.sample && a.sample.total ? a.sample.up : '?') + '/' + a.replicas), ' réplicas saudáveis'],
    a.domain_url && [' · ', h('a', { href: a.domain_url, target: '_blank', rel: 'noopener' }, a.domain)]);
  const waiting = a.awaiting_approval && a.awaiting_approval.length ? h('div', { class: 'card', style: 'margin-bottom:12px' }, h('b', {}, '⏸ Deploy aguardando aprovação'), ' — ',
    h('a', { href: `#/apps/${id}/pipelines/${a.awaiting_approval[0]}` }, 'abrir pipeline #' + a.awaiting_approval[0]), can('admin') ? ' para aprovar ou rejeitar.' : ' (somente um administrador pode aprovar).') : null;
  const nav = h('div', { class: 'tabs' }, tabs.map(([k, l]) => h('a', { href: `#/apps/${id}/${k}`, class: k === tab ? 'on' : '' }, l)));
  const T = { pipelines: tabPipelines, versions: tabVersions, flow: tabFlow, commits: tabCommits, metrics: tabMetrics, env: tabEnv, dbs: tabDbs, logs: tabLogs, config: tabConfig, ...EXTRA.handlers }[tab] || tabPipelines;
  const body = await T(a, parts);
  return { node: h('div', {}, header, status, waiting, nav, body.node), poll: body.live ? false : (body.poll || a.running_pipeline || !!waiting), every: body.every };
}
function doRollback(appId, depId, label) {
  if (!confirm(depId ? `Voltar a aplicação para a versão ${label}?` : 'Voltar para a versão anterior que funcionou?')) return;
  act(() => api('POST', `/api/apps/${appId}/rollback`, depId ? { deployment_id: depId } : {}), 'Rollback iniciado').then(r => r && go(`#/apps/${appId}/pipelines/${r.deployment}`));
}

async function tabPipelines(a, parts) {
  if (parts[3]) return pipelineDetail(a, parts[3]);
  const deps = await api('GET', `/api/apps/${a.id}/deployments`);
  const node = h('div', { class: 'card' }, deps.length ? h('table', {}, h('thead', {}, h('tr', {}, ['#', 'Status', 'Commit', 'Origem', 'Estágios', 'Duração', 'Quando', ''].map(x => h('th', {}, x)))),
    h('tbody', {}, deps.map(d => h('tr', {}, h('td', {}, h('a', { href: `#/apps/${a.id}/pipelines/${d.id}` }, '#' + d.id)),
      h('td', {}, badge(d.status), d.current ? [' ', badge('success', 'em produção')] : ''),
      h('td', {}, h('span', { class: 'mono' }, sha7(d.commit_sha)), ' ', h('span', { class: 'muted' }, (d.commit_msg || '').slice(0, 48), d.commit_author ? ' · ' + d.commit_author : ''), d.commit_count ? [' ', h('a', { class: 'badge b-info', href: `#/apps/${a.id}/pipelines/${d.id}`, title: 'commits incluídos neste deploy' }, d.commit_count + (d.commit_count === 1 ? ' commit' : ' commits'))] : ''),
      h('td', {}, d.trigger === 'rollback' ? badge('warning', 'rollback' + (d.rollback_of ? ' → #' + d.rollback_of : '')) : d.trigger === 'scale' ? badge('warning', 'escala') : d.trigger === 'check' ? badge('info', '✓ validação (sem deploy)') : badge('skipped', { manual: 'manual', webhook: 'commit (webhook)', poll: 'commit (auto)' }[d.trigger] || d.trigger)),
      h('td', {}, h('a', { href: `#/apps/${a.id}/pipelines/${d.id}`, class: 'plain' }, chain(d.stages))), h('td', {}, dur(d.started_at, d.finished_at)), h('td', { class: 'muted' }, ago(d.started_at)),
      h('td', {}, d.rollbackable && can('dev') && h('button', { class: 'btn sm', onclick: () => doRollback(a.id, d.id, sha7(d.commit_sha)) }, 'Voltar para esta'))))))
    : empty('Nenhum pipeline ainda. Clique em "Deploy agora".'));
  const busy = deps.some(d => ['running', 'queued', 'waiting'].includes(d.status));
  return { node: h('div', {}, EXTRA.ciCard ? keep('ci:' + a.id, () => EXTRA.ciCard(a.id)) : null, node), poll: true, every: busy ? 3000 : 15000 };
}
const GROUPS = [['Fonte', ['source']], ['Qualidade', ['test', 'lint', 'custom']], ['Build', ['build']], ['Segurança', ['security']], ['Liberação', ['ci', 'approval', 'backup', 'release']], ['Publicação', ['candidate', 'deploy', 'smoke']]];
const groupOf = (n) => { const g = GROUPS.find(g => g[1].includes(n)); return g ? g[0] : 'Qualidade'; };
function stageNode(s, sel, onsel) {
  return h('div', { class: `node s-${s.status} ${sel ? 'sel' : ''}`, 'data-stage': s.name, onclick: onsel, title: LABEL[s.status] }, h('div', { class: 'ic' }, ICON[s.status] || '○'), h('div', {}, h('div', { class: 'nm' }, s.label), h('div', { class: 'du' }, s.started_at ? dur(s.started_at, s.finished_at) : LABEL[s.status])));
}
function flow(stages, cur, onsel) {
  const cols = GROUPS.map(([name]) => [name, stages.filter(x => groupOf(x.name) === name)]).filter(c => c[1].length);
  return h('div', { class: 'flow' }, cols.map(([name, list]) => h('div', { class: 'col' }, h('h4', {}, name), list.map(x => stageNode(x, x === cur, () => onsel(x))))));
}
function trail(d, a) {
  const ci = d.stages.find(x => x.name === 'ci'), prod = d.status === 'success';
  const step = (t, st) => h('span', { class: 'step' }, h('span', { class: 'badge b-' + st }, ICON[st] || '○'), t);
  const arrow = h('span', { class: 'arrow' }, '→');
  return h('div', { class: 'trail' }, step('commit ' + sha7(d.commit_sha), 'success'), arrow, step('CI (GitHub/GitLab)', ci ? ci.status : 'skipped'), arrow,
    step('pipeline #' + d.id, d.status === 'waiting' ? 'warning' : d.status), arrow, step(d.trigger === 'rollback' ? 'rollback em produção' : 'produção', prod ? 'success' : d.status === 'failed' ? 'failed' : 'pending'));
}
async function pipelineDetail(a, did) {
  const d = await api('GET', '/api/deployments/' + did);
  const pick = d.stages.find(s => s.status === 'failed') || d.stages.find(s => s.status === 'running') || [...d.stages].reverse().find(s => !['skipped', 'pending'].includes(s.status)) || d.stages[0];
  const chosen = sessionStorage.getItem('tb_stage_' + did);
  let cur = d.stages.find(s => s.name === chosen) || pick;
  const logEl = h('pre', { class: 'log' }), title = h('h3', {});
  const show = (s) => { cur = s; sessionStorage.setItem('tb_stage_' + did, s.name); title.textContent = `${s.label} — ${LABEL[s.status]}`; logEl.textContent = s.log || '(sem saída)'; row.querySelectorAll('.node').forEach(n => n.classList.toggle('sel', n.dataset.stage === s.name)); };
  let row = flow(d.stages, cur, show);
  const running = ['running', 'queued', 'waiting'].includes(d.status);
  const durEl = h('span', {}, dur(d.started_at, d.finished_at));
  const gate = d.approval === 'pending' ? h('div', { class: 'card warnbox', style: 'margin-bottom:12px' }, h('b', {}, '⏸ Aguardando aprovação'),
      h('p', { class: 'muted' }, 'Testes e segurança passaram. Nada foi alterado em produção ainda. Um administrador precisa aprovar para publicar este commit.'),
      can('admin') ? h('div', { class: 'row' }, h('button', { class: 'btn pri', onclick: async () => { if (await act(() => api('POST', `/api/deployments/${did}/approve`), 'Deploy aprovado')) render(); } }, 'Aprovar e publicar'),
        h('button', { class: 'btn dan', onclick: async () => { if (await act(() => api('POST', `/api/deployments/${did}/reject`), 'Deploy rejeitado')) render(); } }, 'Rejeitar')) : h('span', { class: 'muted' }, 'Você não tem permissão de administrador.')) : null;
  const node = h('div', {}, h('div', { class: 'row', style: 'margin-bottom:12px' }, h('a', { href: `#/apps/${a.id}/pipelines` }, '← pipelines'), h('b', {}, 'Pipeline #' + d.id), badge(d.status),
      d.trigger === 'rollback' && badge('warning', 'rollback → #' + d.rollback_of), d.trigger === 'scale' && badge('warning', 'escala'), h('span', { class: 'muted' }, 'commit ', h('span', { class: 'mono' }, sha7(d.commit_sha)), ' · ', d.commit_msg || '', ' · ', d.commit_author || d.created_by || '', ' · ', durEl),
      d.rollbackable !== false && d.status === 'success' && d.id !== a.current_deployment_id && can('dev') && h('button', { class: 'btn sm right', onclick: () => doRollback(a.id, d.id, sha7(d.commit_sha)) }, 'Voltar para esta versão')),
    gate, d.approved_by && d.approval !== 'pending' && h('div', { class: 'muted', style: 'margin-bottom:8px' }, (d.approval === 'approved' ? 'Aprovado por ' : 'Rejeitado por ') + d.approved_by),
    d.note && h('div', { class: 'card badbox', style: 'margin-bottom:12px' }, d.note),
    EXTRA.pipelineExtras(d, a),
    EXTRA.sideBySide && d.commit_sha && d.trigger !== 'rollback' ? keep('sbs:' + d.id, () => EXTRA.sideBySide(a, d.id, d.commit_sha)) : (EXTRA.ciCard && d.commit_sha ? keep('ci:' + a.id + ':' + d.commit_sha, () => EXTRA.ciCard(a.id, d.commit_sha)) : null),
    trail(d, a), h('div', { class: 'card' }, row, title, logEl, EXTRA.logTools(d, () => cur, logEl)));
  show(cur);
  if (running) liveDeployment(d, did, node, {
    stages: (nd) => {      // troca só a fileira de etapas e o log da etapa aberta, preservando a rolagem
      const keepName = cur.name, stuck = logEl.scrollHeight - logEl.scrollTop - logEl.clientHeight < 24;
      d.stages = nd.stages; d.finished_at = nd.finished_at;
      const next = nd.stages.find(s => s.name === keepName) || cur;
      const nodes = [...row.querySelectorAll('.node')];
      if (nodes.length === nd.stages.length && nodes.every((n, i) => n.dataset.stage === nd.stages[i].name)) {
        nodes.forEach((n, i) => {      // mesmas etapas: só troca classe, ícone e duração (sem recriar elementos)
          const st = nd.stages[i], cls = `node s-${st.status} ${st.name === next.name ? 'sel' : ''}`;
          if (n.className !== cls) n.className = cls;
          n.title = LABEL[st.status];
          const ic = n.querySelector('.ic'), du = n.querySelector('.du'), dt = st.started_at ? dur(st.started_at, st.finished_at) : LABEL[st.status];
          if (ic.textContent !== (ICON[st.status] || '○')) ic.textContent = ICON[st.status] || '○';
          if (du.textContent !== dt) du.textContent = dt;
          n.onclick = () => show(st);
        });
      } else { const nr = flow(nd.stages, next, show); row.replaceWith(nr); row = nr; }
      cur = next; title.textContent = `${next.label} — ${LABEL[next.status]}`;
      const txt = next.log || '(sem saída)';
      if (!logEl.dataset.filtered && logEl.textContent !== txt) { const top = logEl.scrollTop; logEl.textContent = txt; logEl.scrollTop = stuck ? logEl.scrollHeight : top; }
      durEl.textContent = dur(nd.started_at, nd.finished_at);
    },
  });
  return { node, live: running };
}
// Acompanha um pipeline em execução sem redesenhar a tela: busca só o pipeline, atualiza no lugar e, quando o estado
// muda (terminou, aguardando aprovação), redesenha uma única vez para mostrar diagnóstico, botões etc.
function liveDeployment(d, did, node, ui) {
  const sig = (x) => x.status + '|' + (x.approval || '');
  const was = sig(d), hash = location.hash;
  let busy = false;
  const tick = async () => {
    if (!document.body.contains(node) || location.hash !== hash) return;           // saiu da tela: para
    if (document.hidden || busy) { setTimeout(tick, 4000); return; }
    busy = true;
    try {
      const nd = await api('GET', '/api/deployments/' + did);
      if (!document.body.contains(node)) return;
      if (sig(nd) !== was) return render();
      ui.stages(nd);
    } catch { /* rede instável: tenta de novo no próximo ciclo */ } finally { busy = false; }
    setTimeout(tick, 2500);
  };
  setTimeout(tick, 2500);
}

// ------------------------------------------------------------------ editor visual da pipeline

// ------------------------------------------------------------------ versões e rollback
const LV = { ok: ['success', '✓'], warn: ['warning', '!'], fail: ['failed', '✕'] };
function checksList(checks) {
  return h('div', {}, checks.map(c => h('div', { class: 'check' }, badge(LV[c.level][0], LV[c.level][1]), h('div', { style: 'flex:1;min-width:0' }, h('b', {}, c.title), c.detail && h('div', { class: 'hint' }, c.detail)))));
}
async function openRollback(a, v) {
  const plan = await act(() => api('GET', `/api/apps/${a.id}/rollback-plan?deployment=${v.id}`));
  if (!plan) return;
  const bk = h('input', { type: 'checkbox', checked: plan.checks.some(c => c.level === 'warn' && /backup|migra/.test(c.title)) });
  const hasDb = plan.checks.some(c => /^Banco /.test(c.title));
  const body = h('div', {}, h('p', { class: 'muted' }, `Voltar para o pipeline #${v.id} · commit ${sha7(v.commit_sha)} · ${v.commit_msg || ''}`), checksList(plan.checks),
    hasDb && h('label', { class: 'row', style: 'display:flex;align-items:center;font-size:inherit;color:inherit;margin:12px 0 0;color:inherit' }, bk, 'Fazer backup dos bancos vinculados antes de voltar'),
    plan.safe ? (plan.warnings ? h('div', { class: 'warnbox', style: 'margin-top:12px' }, `${plan.warnings} aviso(s): você pode voltar, mas leia antes.`) : null) : h('div', { class: 'badbox', style: 'margin-top:12px' }, 'Rollback bloqueado até resolver os itens com ✘.'));
  if (!plan.safe || !can('dev')) { modal('Verificações do rollback', body); return; }
  modal('Voltar para esta versão?', body, async () => {
    const r = await act(() => api('POST', `/api/apps/${a.id}/rollback`, { deployment_id: v.id, backup_first: bk.checked }), 'Rollback iniciado');
    if (!r) return false; go(`#/apps/${a.id}/pipelines/${r.deployment}`);
  }, 'Voltar para esta versão');
}
async function tabVersions(a) {
  const o = await api('GET', `/api/apps/${a.id}/versions`);
  const q = (st) => st === 'success' ? badge('success', 'passou') : st === 'warning' ? badge('warning', 'com avisos') : st === 'failed' ? badge('failed', 'falhou') : badge('skipped', 'não rodou');
  const verTable = o.versions.length ? h('table', {}, h('thead', {}, h('tr', {}, ['Versão', 'Commit', 'Testes', 'Segurança', 'Imagem', 'Rollback', ''].map(x => h('th', {}, x)))),
    h('tbody', {}, o.versions.map(v => h('tr', {}, h('td', {}, h('a', { href: `#/apps/${a.id}/pipelines/${v.id}` }, '#' + v.id), ' ', v.current && badge('success', 'em produção'), h('div', { class: 'muted' }, ago(v.finished_at))),
      h('td', {}, h('span', { class: 'mono' }, sha7(v.commit_sha)), h('div', { class: 'muted' }, (v.commit_msg || '').slice(0, 52), v.commit_author ? ' · ' + v.commit_author : '')),
      h('td', {}, q(v.tests)), h('td', {}, q(v.security)), h('td', {}, v.image_present ? badge('success', 'disponível') : badge('failed', 'removida')),
      h('td', {}, v.current ? h('span', { class: 'muted' }, '—') : v.safe ? (v.warnings ? badge('warning', v.warnings + ' aviso(s)') : badge('success', 'seguro')) : badge('failed', 'bloqueado'), v.blocked && v.blocked.length ? h('div', { class: 'hint' }, v.blocked[0]) : ''),
      h('td', {}, !v.current && h('div', { class: 'row', style: 'gap:6px;justify-content:flex-end' }, h('button', { class: 'btn sm', onclick: () => openRollback(a, v) }, 'Ver verificações'), can('dev') && v.safe && h('button', { class: 'btn sm pri', onclick: () => openRollback(a, v) }, 'Voltar'))))))) : empty('Ainda não há versões publicadas com sucesso.');
  const ST = { current: ['success', 'em produção'], deployed: ['success', 'já publicado'], validated: ['info', 'validado, não publicado'], failed: ['failed', 'deploy falhou'], never: ['skipped', 'nunca publicado'] };
  const cmTable = o.commits.length ? h('table', {}, h('thead', {}, h('tr', {}, ['Commit', 'Quem / quando', 'Situação', 'Ações'].map(x => h('th', {}, x)))),
    h('tbody', {}, o.commits.map(c => h('tr', {}, h('td', {}, h('span', { class: 'mono' }, sha7(c.sha)), h('div', {}, c.message.slice(0, 70))), h('td', { class: 'muted' }, c.author, h('div', {}, new Date(c.date).toLocaleString('pt-BR'))),
      h('td', {}, badge(ST[c.state][0], ST[c.state][1]), c.last_check === 'check_failed' && h('div', { class: 'hint' }, 'última validação falhou')),
      h('td', {}, c.state !== 'current' && h('div', { class: 'row', style: 'gap:6px;justify-content:flex-end' },
        c.state === 'deployed' && c.image_present && c.deployment && h('button', { class: 'btn sm', onclick: () => openRollback(a, { id: c.deployment, commit_sha: c.sha, commit_msg: c.message }) }, 'Voltar (imagem pronta)'),
        can('dev') && h('button', { class: 'btn sm', title: 'Roda testes, build e segurança deste commit sem publicar', disabled: a.running_pipeline, onclick: async () => { const r = await act(() => api('POST', `/api/apps/${a.id}/commit-deploy`, { sha: c.sha, validate_only: true }), 'Validação iniciada'); if (r) go(`#/apps/${a.id}/pipelines/${r.deployment}`); } }, 'Validar'),
        can('dev') && h('button', { class: 'btn sm pri', title: 'Pipeline completo (testes, segurança, health check) e publica este commit', disabled: a.running_pipeline, onclick: async () => { if (!confirm(`Publicar o commit ${sha7(c.sha)} em produção, passando por todo o pipeline?`)) return; const r = await act(() => api('POST', `/api/apps/${a.id}/commit-deploy`, { sha: c.sha }), 'Pipeline iniciado'); if (r) go(`#/apps/${a.id}/pipelines/${r.deployment}`); } }, 'Deploy deste commit'))))))) : empty('Sem commits: rode um pipeline para o painel clonar o repositório.');
  const node = h('div', {},
    h('div', { class: 'card', style: 'margin-bottom:16px' }, h('h2', {}, 'Como o rollback protege você'), h('div', { class: 'trail' }, ['checagens antes', 'container candidato', 'health check', 'troca réplica a réplica', 'smoke test', 'volta sozinho se falhar'].map((t, i, arr) => [h('span', { class: 'step' }, t), i < arr.length - 1 && h('span', { class: 'arrow' }, '→')])),
      h('p', { class: 'muted' }, 'Só aparecem versões que já rodaram em produção. Antes de voltar, o painel confere se a imagem existe, se porta e health check continuam compatíveis, se variáveis foram removidas, se houve migração de banco depois daquela versão e se há backup recente.')),
    h('div', { class: 'card', style: 'margin-bottom:16px' }, h('h2', {}, 'Versões disponíveis para rollback'), verTable),
    h('div', { class: 'card' }, h('h2', {}, 'Commits'), h('p', { class: 'muted' }, 'Voltar para um commit que nunca foi publicado (ou cuja imagem foi removida) roda o pipeline inteiro: testes, build, segurança e portões. "Validar" faz tudo isso sem tocar na produção.'), cmTable));
  return { node, poll: a.running_pipeline };
}

async function tabFlow(a) {
  const gh = await api('GET', '/api/github').catch(() => null), ghApp = gh && gh.apps.find(x => x.app_id === a.id), ghOn = !!(ghApp && ghApp.has_token), isGh = !!(ghApp && ghApp.is_git), provName = ghApp && ghApp.provider === 'gitlab' ? 'GitLab' : 'GitHub';
  const dis = !can('dev'), f = {};
  const txt = (k, ph, mono) => (f[k] = h('input', { value: a[k] ?? '', placeholder: ph || '', disabled: dis, class: mono ? 'mono' : '' }));
  const chk = (k) => (f[k] = h('input', { type: 'checkbox', checked: !!a[k], disabled: dis, onchange: () => draw() }));
  const sw = (k, label, hint) => h('label', { class: 'switch' }, f[k] || chk(k), h('span', { class: 'sw' }), h('span', {}, h('b', {}, label), hint && h('span', { class: 'hint', style: 'display:block' }, hint)));
  const custom = (a.custom_stages || []).map(x => ({ ...x }));
  const crow = h('div', {});
  const drawCustom = () => { crow.replaceChildren(...custom.map((c, i) => h('div', { class: 'card', style: 'margin-top:10px;padding:12px' }, h('div', { class: 'form' },
      field('Nome', h('input', { value: c.name, disabled: dis, oninput: (e) => { c.name = e.target.value; draw(); } })), field('Imagem Docker', h('input', { value: c.image, class: 'mono', disabled: dis, oninput: (e) => { c.image = e.target.value; } })),
      field('Comando (roda dentro do código)', h('input', { value: c.command, class: 'mono', disabled: dis, oninput: (e) => { c.command = e.target.value; } }), 'full')),
    h('div', { class: 'row', style: 'margin-top:8px' }, h('label', { class: 'row', style: 'display:flex;align-items:center;font-size:inherit;color:inherit;margin:0;color:inherit' }, h('input', { type: 'checkbox', checked: !!c.allow_failure, disabled: dis, onchange: (e) => { c.allow_failure = e.target.checked; } }), 'Pode falhar sem barrar o deploy'),
      !dis && h('button', { class: 'btn sm dan right', onclick: () => { custom.splice(i, 1); drawCustom(); draw(); } }, 'Remover etapa'))))); };
  const preview = h('div', {});
  function draw() {
    const names = ['source', 'test', ...custom.map(c => c.name || 'etapa'), 'build', 'security', ...(f.require_ci.checked ? ['ci'] : []), ...(f.require_approval.checked ? ['approval'] : []), ...(f.backup_before_deploy.checked ? ['backup'] : []), ...(f.release_command.value ? ['release'] : []), 'candidate', 'deploy', 'smoke'];
    const labels = { source: 'Código', test: 'Testes', build: 'Build', security: 'Segurança', ci: 'CI (GitHub/GitLab)', approval: 'Aprovação', backup: 'Backup', release: 'Release', candidate: 'Candidato', deploy: 'Deploy', smoke: 'Smoke test' };
    preview.replaceChildren(flow(names.map(n => ({ name: n, label: labels[n] || n, status: 'pending' })), null, () => {}));
  }
  ['branch', 'context_dir', 'dockerfile', 'health_path', 'test_image', 'test_command', 'memory', 'cpus', 'container_port'].forEach(k => txt(k, '', k.includes('command')));
  f.release_command = txt('release_command', 'ex.: npm run migrate', true); f.release_command.oninput = draw;
  ['trivy', 'auto_deploy', 'require_approval', 'backup_before_deploy', 'require_ci'].forEach(chk);
  const group = (title, sub, ...kids) => h('div', { class: 'card' }, h('h3', { style: 'font-size:16px' }, title), sub && h('p', { class: 'muted', style: 'margin-top:-4px' }, sub), ...kids);
  const save = async () => {
    const b = { custom_stages: custom }; for (const k of ['branch', 'context_dir', 'dockerfile', 'health_path', 'test_image', 'test_command', 'memory', 'cpus', 'release_command']) b[k] = f[k].value; b.container_port = Number(f.container_port.value);
    for (const k of ['trivy', 'auto_deploy', 'require_approval', 'backup_before_deploy', 'require_ci']) b[k] = f[k].checked;
    if (await act(() => api('PATCH', '/api/apps/' + a.id, b), 'Pipeline salva — vale a partir do próximo deploy')) render(); };
  const toml = () => { const L = ['[app]', `port = ${f.container_port.value}`, `health_path = "${f.health_path.value}"`, '']; if (f.release_command.value) L.push('[release]', `command = "${f.release_command.value}"`, '');
    if (f.test_command.value) L.push('[test]', `image = "${f.test_image.value}"`, `command = "${f.test_command.value}"`, ''); L.push('[security]', `trivy = ${f.trivy.checked}`, '', '[deploy]', `approval = ${f.require_approval.checked}`, `backup = ${f.backup_before_deploy.checked}`, `require_ci = ${f.require_ci.checked}`, '');
    custom.forEach(c => L.push('[[stage]]', `name = "${c.name}"`, `image = "${c.image}"`, `command = "${c.command}"`, ...(c.allow_failure ? ['allow_failure = true'] : []), '')); return L.join('\n'); };
  const workflow = () => `name: CI\non:\n  push:\n    branches: [${f.branch.value || 'main'}]\n  pull_request:\njobs:\n  test:\n    runs-on: ubuntu-latest\n    steps:\n      - uses: actions/checkout@v4\n      - run: ${f.test_command.value || 'echo "sem testes"'}\n# O Terabits espera este CI terminar antes de publicar (opção "Exigir CI") e\n# marca o commit com o status "terabits/deploy" depois do deploy.`;
  const show = (title, text) => modal(title, h('div', {}, h('pre', { class: 'log' }, text), h('div', { class: 'row', style: 'margin-top:10px' }, h('button', { class: 'btn sm', onclick: () => navigator.clipboard.writeText(text).then(() => toast('Copiado')) }, 'Copiar'))));
  const pc = await api('GET', `/api/apps/${a.id}/pipeline-code`).catch(() => ({ code: '', repo_overrides: false }));
  const ed = h('textarea', { class: 'mono', rows: 16, spellcheck: 'false', disabled: dis, style: 'font-size:12.5px;line-height:1.5;white-space:pre;tab-size:2', placeholder: '# Escreva o código da pipeline (TOML) ou clique em "Gerar a partir do formulário".' }, pc.code);
  const res = h('div', { class: 'hint', style: 'margin-top:8px' });
  let tmr; const lint = async () => { const code = ed.value; if (!code.trim()) { res.replaceChildren('Vazio: vale a configuração do formulário.'); return null; }
    try { const r = await api('POST', '/api/pipeline-code/check', { code });
      res.replaceChildren(r.ok ? h('div', {}, badge('success', 'válido'), ' etapas: ', r.stages.join(' → '), r.applies.length ? h('div', { class: 'muted' }, 'sobrescreve: ' + r.applies.join(', ')) : '') : h('div', {}, badge('failed', '✘ ' + r.errors.length + ' erro(s)'), r.errors.map(e => h('div', { class: 'mono', style: 'color:var(--red)' }, e)))); return r.ok; } catch (e) { res.replaceChildren(e.message); return null; } };
  ed.oninput = () => { clearTimeout(tmr); tmr = setTimeout(lint, 350); };
  ed.onkeydown = (e) => { if (e.key === 'Tab') { e.preventDefault(); const p = ed.selectionStart; ed.setRangeText('  ', p, ed.selectionEnd, 'end'); } };
  const codeCard = h('div', { class: 'card', style: 'margin-top:16px' }, h('div', { class: 'row' }, h('div', {}, h('h2', { style: 'margin:0' }, 'Código da pipeline e dos testes (terabits.toml)'),
      h('div', { class: 'muted' }, 'Edite como código: porta, testes, etapas extras, segurança e liberação. Validado enquanto você digita.')),
      !dis && h('div', { class: 'row right' }, h('button', { class: 'btn sm', onclick: () => { ed.value = toml(); lint(); } }, 'Gerar a partir do formulário'),
        h('button', { class: 'btn sm', onclick: async () => { if (!(await lint())) return toast('Corrija os erros antes de aplicar', true);
          const r = await api('POST', '/api/pipeline-code/check', { code: ed.value }).catch(() => null); toast('Código válido: salve para guardar'); } }, 'Validar'))),
    pc.repo_overrides && h('div', { class: 'warnbox', style: 'margin:10px 0' }, 'O repositório já tem um terabits.toml — ele tem prioridade sobre este código a cada deploy.'),
    h('div', { style: 'margin-top:10px' }, ed), res,
    !dis && h('div', { class: 'row', style: 'margin-top:10px' }, h('button', { class: 'btn pri', onclick: async () => { if (ed.value.trim() && !(await lint())) return toast('Corrija os erros antes de salvar', true);
        if (await act(() => api('PUT', `/api/apps/${a.id}/pipeline-code`, { code: ed.value }), 'Código salvo — vale no próximo deploy')) render(); } }, 'Salvar código'),
      h('span', { class: 'muted' }, 'Usado quando o repositório não tem terabits.toml. Para versionar no Git, copie o texto para a raiz do repositório.')));
  const node = h('div', {},
    h('div', { class: 'card', style: 'margin-bottom:16px' }, h('div', { class: 'row' }, h('div', {}, h('h2', { style: 'margin:0' }, 'Desenho da pipeline'), h('div', { class: 'muted' }, 'Muda na hora conforme você liga ou desliga as opções abaixo.')),
        h('div', { class: 'row right' }, h('button', { class: 'btn sm', onclick: () => show('terabits.toml (coloque na raiz do repositório)', toml()) }, 'Gerar terabits.toml'), h('button', { class: 'btn sm', onclick: () => show('.github/workflows/ci.yml', workflow()) }, 'Gerar workflow do GitHub'))), preview),
    h('div', { class: 'grid g2' },
      group('1 · Fonte', 'De onde vem o código e quando o pipeline começa.', h('div', { class: 'form' }, field('Branch', f.branch), field('Pasta do código', f.context_dir)), sw('auto_deploy', 'Deploy automático a cada commit', 'Consulta o repositório a cada minuto ou na hora, se o webhook estiver ligado.'),
        h('div', { class: 'kv', style: 'margin-top:10px' }, h('div', {}, 'Webhook'), h('div', { class: 'mono' }, `${location.origin}/api/webhooks/${a.git_provider === 'gitlab' ? 'gitlab' : 'github'}/${a.id}`), h('div', {}, 'Segredo'), h('div', { class: 'mono' }, a.webhook_secret || '(visível para dev/admin)'))),
      group('2 · Qualidade', 'Testes e etapas extras antes do build.', h('div', { class: 'form' }, field('Imagem de testes', f.test_image), field('Comando de testes', f.test_command)), h('h3', { style: 'margin-top:14px' }, 'Etapas personalizadas (até 5)'), crow,
        !dis && h('button', { class: 'btn sm', style: 'margin-top:10px', onclick: () => { if (custom.length >= 5) return toast('No máximo 5 etapas', true); custom.push({ name: 'lint', image: 'node:22-alpine', command: 'npm run lint', allow_failure: false }); drawCustom(); draw(); } }, '+ Etapa')),
      group('3 · Build e segurança', 'Imagem Docker e verificações antes de publicar.', h('div', { class: 'form' }, field('Dockerfile', f.dockerfile)), sw('trivy', 'Varredura de vulnerabilidades (Trivy)', 'CVE crítica bloqueia o deploy. Segredos no código sempre bloqueiam.')),
      group('4 · Liberação', 'Portões antes de tocar na produção.',
        sw('require_ci', 'Exigir CI verde do GitHub/GitLab', !isGh ? 'Disponível para repositórios do GitHub e do GitLab.' : !ghOn ? 'Configure o token na página GitHub e GitLab.' : 'Espera os checks do commit; falhou, produção não é alterada.'),
        h('div', { style: 'margin-top:10px' }), sw('require_approval', 'Aprovação de um administrador', 'O pipeline pausa e só segue após aprovar.'), h('div', { style: 'margin-top:10px' }), sw('backup_before_deploy', 'Backup antes do deploy', 'Bancos vinculados e volumes.'),
        h('div', { class: 'form', style: 'margin-top:6px' }, field('Comando de release (migração do banco)', f.release_command)), !ghOn && h('a', { href: '#/github', class: 'btn sm', style: 'margin-top:8px' }, 'Configurar GitHub')),
      group('5 · Publicação', 'Como a nova versão entra no ar.', h('div', { class: 'form' }, field('Porta do container', f.container_port), field('Health check', f.health_path), field('Memória', f.memory), field('CPUs', f.cpus)),
        h('p', { class: 'muted' }, 'Entrada em produção: container candidato → health check → troca (uma réplica por vez) → smoke test. Se falhar, volta sozinho para a versão anterior. Réplicas e domínio: aba Configuração.')),
      group('Resultado', 'O que o próximo pipeline vai executar e em que ordem.', h('div', { class: 'trail' }, ['commit', ...(f.require_ci.checked ? ['CI'] : []), 'pipeline', 'produção'].map((t, i, arr) => [h('span', { class: 'step' }, t), i < arr.length - 1 && h('span', { class: 'arrow' }, '→')])),
        h('p', { class: 'muted' }, 'Se o repositório tiver um terabits.toml, ele tem prioridade sobre esta tela a cada deploy. Use "Gerar terabits.toml" para guardar estas escolhas no Git.'))),
    codeCard,
    can('dev') && h('div', { class: 'row', style: 'margin-top:16px' }, h('button', { class: 'btn pri', onclick: save }, 'Salvar pipeline'), h('button', { class: 'btn', title: 'Roda código, testes, etapas extras, build e segurança sem publicar', onclick: async () => { await save(); const r = await act(() => api('POST', `/api/apps/${a.id}/check`), 'Validação iniciada'); if (r) go(`#/apps/${a.id}/pipelines/${r.deployment}`); } }, 'Testar agora (sem deploy)'), h('button', { class: 'btn', onclick: async () => { await save(); const r = await act(() => api('POST', `/api/apps/${a.id}/deploy`), 'Pipeline iniciado'); if (r) go(`#/apps/${a.id}/pipelines/${r.deployment}`); } }, 'Salvar e executar')));
  drawCustom(); draw(); if (pc.code) lint();
  return { node };
}

async function tabCommits(a) {
  const c = await api('GET', `/api/apps/${a.id}/commits`);
  const days = []; for (let i = 29; i >= 0; i--) { const dt = new Date(Date.now() - i * 864e5).toISOString().slice(0, 10); days.push([dt, c.per_day[dt] || 0]); }
  const mx = Math.max(1, ...days.map(d => d[1]));
  const node = h('div', { class: 'grid g2' },
    h('div', { class: 'card' }, h('h2', {}, 'Commits por dia (30 dias)'), h('div', { class: 'bars' }, days.map(([d, n]) => h('i', { title: `${d}: ${n}`, style: `height:${Math.round(n / mx * 100)}%` }))), h('div', { class: 'muted', style: 'margin-top:8px' }, c.total, ' commits no período')),
    h('div', { class: 'card' }, h('h2', {}, 'Autores'), Object.entries(c.authors).sort((x, y) => y[1] - x[1]).map(([n, v]) => h('div', { class: 'row' }, h('span', {}, n), h('b', { class: 'right' }, v))) , !c.total && empty('Os commits aparecem depois do primeiro pipeline (o painel clona o repositório).')),
    h('div', { class: 'card', style: 'grid-column:1/-1' }, h('h2', {}, 'Últimos commits e seus deploys'), c.commits.length ? h('table', {}, h('tbody', {}, c.commits.map(x => h('tr', {}, h('td', { class: 'mono' }, sha7(x.sha)), h('td', {}, x.message), h('td', { class: 'muted' }, x.author), h('td', { class: 'muted' }, new Date(x.date).toLocaleString('pt-BR')),
      h('td', {}, x.deploy ? h('a', { href: `#/apps/${a.id}/pipelines/${x.deploy.id}` }, badge(x.deploy.status, 'pipeline #' + x.deploy.id + ' ' + LABEL[x.deploy.status])) : h('span', { class: 'muted' }, 'sem deploy')))))) : empty('Sem commits para mostrar.')));
  return { node };
}
async function tabMetrics(a) {
  const hrs = Number(sessionStorage.getItem('tb_hours') || 6), m = await api('GET', `/api/apps/${a.id}/metrics?hours=${hrs}`);
  const sel = h('select', { style: 'width:auto', onchange: (e) => { sessionStorage.setItem('tb_hours', e.target.value); render(); } }, [1, 6, 24].map(v => h('option', { value: v, selected: v === hrs }, 'últimas ' + v + ' h')));
  const up = m.length ? Math.round(m.filter(x => x.healthy).length / m.length * 1000) / 10 : null;
  const node = h('div', {}, h('div', { class: 'row', style: 'margin-bottom:12px' }, sel, h('span', { class: 'muted' }, 'Disponibilidade no período: ', h('b', {}, up == null ? '—' : up + '%'), ' (coleta a cada ~15 s)')),
    EXTRA.usageCard && keep('usage:' + a.id, () => EXTRA.usageCard(a)),
    h('div', { class: 'grid g2' }, h('div', { class: 'card' }, h('h3', {}, 'CPU (%)'), chart(m, 'cpu', { color: '#3B82F6', unit: '%' })), h('div', { class: 'card' }, h('h3', {}, 'Memória (MB)'), chart(m, 'mem_mb', { color: '#8B5CF6', unit: '' })),
      h('div', { class: 'card' }, h('h3', {}, 'Latência do health check (ms)'), chart(m, 'latency_ms', { color: '#F59E0B', unit: '' })), h('div', { class: 'card' }, h('h3', {}, 'Saudável (1 = sim)'), chart(m, 'healthy', { color: '#1FBFA8', max: 1.2 }))),
    h('p', { class: 'muted' }, 'Para painéis completos do Grafana e alertas, veja a aba Monitoramento no menu.'));
  return { node, poll: true, every: 15000 };      // as métricas são coletadas a cada ~15 s: atualizar a cada 3 s só redesenhava
}
async function tabEnv(a) {
  const rows = await api('GET', `/api/apps/${a.id}/env`), body = h('tbody'), dels = [];
  const addRow = (k, v, secret) => { const kk = h('input', { value: k || '', placeholder: 'NOME', readOnly: !!k, class: 'mono' }), vv = h('input', { value: v || '', placeholder: 'valor', class: 'mono' }), sc = h('input', { type: 'checkbox', checked: secret !== false, style: 'width:auto', title: 'segredo (mascarado)' });
    const tr = h('tr', {}, h('td', {}, kk), h('td', {}, vv), h('td', {}, sc), h('td', {}, can('dev') && h('button', { class: 'btn sm dan', onclick: () => { if (k) dels.push(k); tr.remove(); } }, 'remover'))); tr._g = () => ({ key: kk.value.trim(), value: vv.value, secret: sc.checked }); body.append(tr); };
  rows.forEach(r => addRow(r.key, r.value, r.secret));
  const node = h('div', { class: 'card' }, h('p', { class: 'muted' }, 'As variáveis chegam ao container como variáveis de ambiente. Valores secretos aparecem mascarados. Depois de salvar, clique em Reiniciar para aplicar sem novo build.'),
    h('table', {}, h('thead', {}, h('tr', {}, ['Nome', 'Valor', 'Secreto', ''].map(x => h('th', {}, x)))), body),
    can('dev') && h('div', { class: 'row', style: 'margin-top:12px' }, h('button', { class: 'btn', onclick: () => addRow('', '', true) }, '+ Variável'),
      h('button', { class: 'btn pri', onclick: async () => { const set = [...body.children].map(t => t._g()).filter(x => x.key); const ok = await act(() => api('PUT', `/api/apps/${a.id}/env`, { set, delete: dels }), 'Variáveis salvas'); if (ok) { dels.length = 0; if (a.current && confirm('Reiniciar agora para aplicar?')) act(() => api('POST', `/api/apps/${a.id}/restart`), 'Reiniciado'); } } }, 'Salvar'),
      can('admin') && h('button', { class: 'btn right', onclick: async () => { if (!confirm('Mostrar os valores secretos? Isso fica registrado na auditoria.')) return; const r = await act(() => api('GET', `/api/apps/${a.id}/env?reveal=1`)); if (r) { body.replaceChildren(); r.forEach(x => addRow(x.key, x.value, x.secret)); } } }, 'Revelar segredos')));
  return { node };
}
async function tabDbs(a) {
  const [linked, all] = await Promise.all([api('GET', `/api/apps/${a.id}/databases`), api('GET', '/api/databases')]);
  const free = all.filter(d => !linked.find(l => l.id === d.id)), sel = h('select', {}, free.map(d => h('option', { value: d.id }, `${d.name} (${d.engine})`)));
  const node = h('div', { class: 'card' }, h('p', { class: 'muted' }, 'Ao vincular, a URL de conexão é injetada na aplicação (DATABASE_URL ou REDIS_URL) usando a rede interna; a senha nunca aparece na tela. Reinicie a aplicação para aplicar.'),
    linked.length ? h('table', {}, h('tbody', {}, linked.map(l => h('tr', {}, h('td', {}, h('b', {}, l.name)), h('td', {}, badge('skipped', l.engine)), h('td', { class: 'mono' }, l.env_name), h('td', {}, can('dev') && h('button', { class: 'btn sm dan', onclick: () => act(() => api('DELETE', `/api/apps/${a.id}/databases/${l.id}`), 'Desvinculado').then(render) }, 'desvincular')))))) : empty('Nenhum banco vinculado.'),
    can('dev') && h('div', { class: 'row', style: 'margin-top:12px' }, free.length ? [h('div', { style: 'min-width:260px' }, sel), h('button', { class: 'btn pri', onclick: () => act(() => api('POST', `/api/apps/${a.id}/databases`, { database_id: Number(sel.value) }), 'Banco vinculado').then(render) }, 'Vincular')] : h('span', { class: 'muted' }, 'Crie um banco em "Bancos de dados" para vincular.')));
  return { node };
}
async function tabLogs(a) {
  if (!can('dev')) return { node: h('div', { class: 'card' }, empty('Logs são visíveis para os perfis dev e admin.')) };
  const r = await api('GET', `/api/apps/${a.id}/logs`);
  const pre = h('pre', { class: 'log' }, r.logs || '(vazio)'), node = h('div', { class: 'card' }, pre), hash = location.hash;
  // Atualiza só o texto, sem redesenhar a aba: mantém a rolagem (e acompanha o fim quando você já está no fim).
  const tick = async () => {
    if (!document.body.contains(node) || location.hash !== hash) return;
    if (!document.hidden && !window.getSelection().toString()) {
      try {
        const x = await api('GET', `/api/apps/${a.id}/logs`), txt = x.logs || '(vazio)';
        if (pre.textContent !== txt) { const end = pre.scrollHeight - pre.scrollTop - pre.clientHeight < 24, top = pre.scrollTop; pre.textContent = txt; pre.scrollTop = end ? pre.scrollHeight : top; }
      } catch { /* tenta de novo no próximo ciclo */ }
    }
    setTimeout(tick, 3000);
  };
  setTimeout(tick, 3000);
  return { node, live: true };
}
async function tabConfig(a) {
  const f = {}; const I = (k, type) => (f[k] = h('input', { value: a[k] ?? '', type: type || 'text', disabled: !can('dev') }));
  const origin = location.origin, gl = a.git_provider === 'gitlab', hook = `${origin}/api/webhooks/${gl ? 'gitlab' : 'github'}/${a.id}`;
  const servers = await api('GET', '/api/servers'), groups = await api('GET', '/api/env-groups');
  const vrows = h('tbody'); const addVol = (n, p) => { const nn = h('input', { value: n || '', placeholder: 'dados', disabled: !can('dev') }), pp = h('input', { value: p || '', placeholder: '/app/uploads', class: 'mono', disabled: !can('dev') });
    const tr = h('tr', {}, h('td', {}, nn), h('td', {}, pp), h('td', {}, can('dev') && h('button', { class: 'btn sm dan', onclick: () => tr.remove() }, 'x'))); tr._g = () => ({ name: nn.value.trim(), path: pp.value.trim() }); vrows.append(tr); };
  a.volumes.forEach(v => addVol(v.name, v.path));
  const gbox = groups.map(g => { const c = h('input', { type: 'checkbox', checked: a.env_group_ids.includes(g.id), style: 'width:auto', disabled: !can('dev'), onchange: (e) => act(() => api(e.target.checked ? 'POST' : 'DELETE', `/api/apps/${a.id}/env-groups/${g.id}`), e.target.checked ? 'Grupo vinculado' : 'Grupo desvinculado') });
    return h('label', { class: 'row', style: 'display:flex;align-items:center;font-size:inherit;color:inherit;margin:0;color:inherit' }, c, g.name, h('span', { class: 'muted' }, g.vars.length + ' variáveis')); });
  const srvBox = servers.map(sv => { const c = h('input', { type: 'checkbox', checked: a.server_ids.includes(sv.id), style: 'width:auto', disabled: !can('dev') }); c.dataset.id = sv.id;
    return h('label', { class: 'row', style: 'display:flex;align-items:center;font-size:inherit;color:inherit;margin:0;color:inherit' }, c, sv.name, ' ', badge(sv.status === 'online' ? 'success' : 'failed', sv.status), h('span', { class: 'muted' }, sv.host)); });
  const rep = f.replicas = h('input', { type: 'number', min: 1, max: 10, value: a.replicas, disabled: !can('dev') });
  const ids = () => srvBox.map(l => l.querySelector('input')).filter(c => c.checked).map(c => Number(c.dataset.id));
  const apply = async () => { const r = await act(() => api('POST', `/api/apps/${a.id}/scale`, { replicas: Number(rep.value), server_ids: ids() }), 'Aplicando réplicas'); if (r) go(r.deployment ? `#/apps/${a.id}/pipelines/${r.deployment}` : `#/apps/${a.id}/config`); };
  const node = h('div', { class: 'grid g2' }, h('div', { class: 'card' }, h('h2', {}, 'Configuração'),
      h('fieldset', { class: 'fgrp' }, h('legend', {}, 'Código'), h('div', { class: 'form' },
        field('Branch', I('branch')), field('Pasta do código', I('context_dir')), field('Dockerfile', I('dockerfile')),
        field('Novo token do Git (deixe vazio para manter)', f.git_token = h('input', { type: 'password', placeholder: a.has_git_token ? '•••••• (definido)' : 'não definido', disabled: !can('dev') })))),
      h('fieldset', { class: 'fgrp' }, h('legend', {}, 'Execução'), h('div', { class: 'form' },
        field('Porta do container', I('container_port', 'number')), field('Health check', I('health_path')), field('Memória (ex. 512m)', I('memory')), field('CPUs (ex. 1)', I('cpus')),
        field('Domínio (ex. app.empresa.com.br)', I('domain')))),
      h('fieldset', { class: 'fgrp' }, h('legend', {}, 'Testes e publicação'), h('div', { class: 'form' },
        field('Imagem de testes', I('test_image')), field('Comando de testes', I('test_command')),
        field('Comando de release (ex.: migração do banco; roda antes de publicar)', I('release_command')))),
    h('fieldset', { class: 'fgrp' }, h('legend', {}, 'Automação e proteção'), h('div', { class: 'row', style: 'flex-wrap:wrap' }, h('label', { class: 'row', style: 'display:flex;align-items:center;font-size:inherit;color:inherit;margin:0;color:inherit' }, f.auto_deploy = h('input', { type: 'checkbox', checked: !!a.auto_deploy, style: 'width:auto', disabled: !can('dev') }), 'Deploy automático a cada commit'),
      h('label', { class: 'row', style: 'display:flex;align-items:center;font-size:inherit;color:inherit;margin:0;color:inherit' }, f.require_approval = h('input', { type: 'checkbox', checked: !!a.require_approval, style: 'width:auto', disabled: !can('dev') }), 'Exigir aprovação de um administrador'),
      h('label', { class: 'row', style: 'display:flex;align-items:center;font-size:inherit;color:inherit;margin:0;color:inherit' }, f.backup_before_deploy = h('input', { type: 'checkbox', checked: !!a.backup_before_deploy, style: 'width:auto', disabled: !can('dev') }), 'Backup dos bancos e volumes antes de cada deploy'),
      h('label', { class: 'row', style: 'display:flex;align-items:center;font-size:inherit;color:inherit;margin:0;color:inherit' }, f.trivy = h('input', { type: 'checkbox', checked: !!a.trivy, style: 'width:auto', disabled: !can('dev') }), 'Trivy'))),
    can('dev') && h('div', { class: 'row', style: 'margin-top:14px' }, h('button', { class: 'btn pri', onclick: async () => { const b = {}; for (const k of ['branch', 'context_dir', 'dockerfile', 'health_path', 'test_image', 'test_command', 'memory', 'cpus', 'domain', 'release_command']) b[k] = f[k].value; b.container_port = Number(f.container_port.value); b.auto_deploy = f.auto_deploy.checked; b.require_approval = f.require_approval.checked; b.backup_before_deploy = f.backup_before_deploy.checked; b.trivy = f.trivy.checked; if (f.git_token.value) b.git_token = f.git_token.value; await act(() => api('PATCH', `/api/apps/${a.id}`, b), 'Configuração salva'); } }, 'Salvar'),
      can('admin') && h('button', { class: 'btn dan right', onclick: async () => { if (prompt(`Digite o nome "${a.name}" para remover a aplicação e o container:`) === a.name) { await act(() => api('DELETE', '/api/apps/' + a.id), 'Aplicação removida'); go('#/apps'); } } }, 'Remover aplicação'))),
    h('div', {}, h('div', { class: 'card', style: 'margin-bottom:16px' }, h('h2', {}, 'Réplicas e servidores'),
      h('p', { class: 'muted' }, 'As réplicas são distribuídas em rodízio entre os servidores marcados (nenhum marcado = este computador). A atualização é uma réplica por vez; se uma falhar, todas voltam para a versão anterior.'),
      field('Número de réplicas (1 a 10)', rep), h('div', { style: 'margin-top:10px' }, servers.length ? srvBox : h('span', { class: 'muted' }, 'Nenhum servidor cadastrado — veja a aba Servidores.')),
      a.replica_list.length ? h('table', { style: 'margin-top:12px' }, h('thead', {}, h('tr', {}, ['Réplica', 'Servidor', 'Porta'].map(x => h('th', {}, x)))), h('tbody', {}, a.replica_list.map(r => h('tr', {}, h('td', {}, '#' + r.idx), h('td', {}, r.server), h('td', { class: 'mono' }, r.port))))) : null,
      can('dev') && h('button', { class: 'btn pri', style: 'margin-top:12px', onclick: apply }, 'Aplicar agora (sem rebuild)')),
    h('div', { class: 'card', style: 'margin-bottom:16px' }, h('h2', {}, 'Volumes persistentes'), h('p', { class: 'muted' }, 'Pastas que sobrevivem a novos deploys (uploads, arquivos). Entram nos backups. Em vários servidores, cada servidor tem o seu volume.'),
      h('table', {}, h('thead', {}, h('tr', {}, ['Nome', 'Caminho no container', ''].map(x => h('th', {}, x)))), vrows),
      can('dev') && h('div', { class: 'row', style: 'margin-top:10px' }, h('button', { class: 'btn sm', onclick: () => addVol('', '') }, '+ Volume'), h('button', { class: 'btn pri sm', onclick: () => act(() => api('PUT', `/api/apps/${a.id}/volumes`, { volumes: [...vrows.children].map(t => t._g()).filter(x => x.name || x.path) }), 'Volumes salvos (valem no próximo deploy)') }, 'Salvar volumes'))),
    h('div', { class: 'card', style: 'margin-bottom:16px' }, h('h2', {}, 'Variáveis comuns'), groups.length ? [h('p', { class: 'muted' }, 'Grupos compartilhados entre aplicações. Reinicie ou faça deploy para aplicar.'), ...gbox] : h('span', { class: 'muted' }, 'Nenhum grupo criado — veja o menu Variáveis comuns.')),
    EXTRA.domainCard && EXTRA.domainCard(a, f.domain),
    h('details', { class: 'adv' }, h('summary', {}, 'Avançado', h('span', { class: 'hint' }, 'deploy a cada commit (webhook), configuração e pipeline como código')), h('div', { class: 'in' },
    h('div', { class: 'card', style: 'margin-bottom:16px' }, h('h2', {}, 'Configuração como código'), h('p', { class: 'muted' }, 'Exporta esta aplicação em JSON (sem segredos) para versionar no Git ou criar um ambiente idêntico em outro painel.'),
      can('dev') && h('button', { class: 'btn', onclick: async () => { const x = await act(() => api('GET', `/api/apps/${a.id}/export`)); if (x) saveJson(x, `${a.name}.terabits.json`); } }, 'Exportar configuração')),
    h('div', { class: 'card', style: 'margin-bottom:16px' }, h('h2', {}, 'Pipeline como código'), h('p', { class: 'muted' }, 'Coloque um arquivo terabits.toml na raiz do repositório. Ele sobrescreve esta tela a cada deploy:'),
      h('pre', { class: 'log' }, '[app]\nport = 3000\nhealth_path = "/health"\n\n[release]\ncommand = "npm run migrate"\n\n[env]\nLOG_LEVEL = "info"\n\n[test]\nimage = "node:22-alpine"\ncommand = "npm ci && npm test"\n\n[security]\ntrivy = true\n\n[deploy]\napproval = true\nbackup = true\n\n[[stage]]\nname = "lint"\nimage = "node:22-alpine"\ncommand = "npm ci && npm run lint"\nallow_failure = true')),
    EXTRA.hookCard && EXTRA.hookCard(a),
    h('div', { class: 'card' }, h('h2', {}, 'Deploy a cada commit'), h('p', { class: 'muted' }, 'Sem fazer nada, o painel consulta o repositório a cada minuto e publica commits novos. Para resposta instantânea use o webhook do ' + (gl ? 'GitLab' : 'GitHub') + ' (exige o painel acessível pela internet, por exemplo com um túnel):'),
      h('div', { class: 'kv' }, h('div', {}, 'URL'), h('div', { class: 'mono' }, hook), ...(gl ? [h('div', {}, 'Eventos'), h('div', {}, 'Push events, Merge request events (previews) e Pipeline events (CI)'), h('div', {}, 'Secret token'), h('div', { class: 'mono' }, a.webhook_secret || '(visível para dev/admin)')] : [h('div', {}, 'Content type'), h('div', {}, 'application/json'), h('div', {}, 'Eventos'), h('div', {}, 'Pushes, Pull requests (para previews) e Workflow runs (para o CI)'), h('div', {}, 'Segredo'), h('div', { class: 'mono' }, a.webhook_secret || '(visível para dev/admin)')])))))));
  return { node };
}

// ------------------------------------------------------------------ servidores
function clusterCard() {
  const f = { name: h('input', { placeholder: 'k8s-lab' }), context: h('input', { placeholder: 'kind-terabits' }), namespace: h('input', { value: 'terabits' }), registry: h('input', { placeholder: 'ghcr.io/empresa (vazio = kind/minikube local)' }),
    ingress_class: h('input', { placeholder: 'nginx' }), issuer: h('input', { placeholder: 'letsencrypt (cert-manager, opcional)' }),
    load_mode: h('select', {}, ...[['', 'automático'], ['registry', 'registry (docker push)'], ['kind', 'kind load'], ['minikube', 'minikube image load'], ['none', 'nenhum (imagem já acessível)']].map(([v, t]) => h('option', { value: v }, t))) };
  const add = async () => { const r = await act(() => api('POST', '/api/clusters', { name: f.name.value, context: f.context.value, namespace: f.namespace.value, registry: f.registry.value, ingress_class: f.ingress_class.value, issuer: f.issuer.value, load_mode: f.load_mode.value }), 'Cluster adicionado'); if (r) render(); };
  return h('details', { class: 'adv' }, h('summary', {}, '+ Adicionar cluster Kubernetes', h('span', { class: 'hint' }, 'usa o kubectl e um contexto do kubeconfig desta máquina')), h('div', { class: 'in' },
    h('div', { class: 'form' }, field('Nome no painel', f.name), field('Contexto do kubeconfig', f.context), field('Namespace', f.namespace), field('Registry de imagens', f.registry), field('Como enviar a imagem', f.load_mode), field('Classe do Ingress', f.ingress_class), field('ClusterIssuer (HTTPS)', f.issuer)),
    h('p', { class: 'muted', style: 'margin-top:10px' }, 'O painel usa o kubectl da própria máquina e o contexto escolhido (veja ', h('span', { class: 'mono' }, 'kubectl config get-contexts'), '). Nenhuma credencial do cluster é guardada pelo painel. Ao criar uma aplicação, escolha só este cluster em Servidores: ela vira um Deployment com as réplicas, Service e, se houver domínio, Ingress.'),
    h('button', { class: 'btn pri', style: 'margin-top:8px', onclick: add }, 'Adicionar e testar')));
}

async function viewServers() {
  const list = await api('GET', '/api/servers');
  const f = { name: h('input', { placeholder: 'servidor-2' }), host: h('input', { placeholder: '192.168.0.20 ou srv.empresa.com' }), ssh_user: h('input', { placeholder: 'deploy' }), ssh_port: h('input', { type: 'number', value: 22 }) };
  const add = async () => { const r = await act(() => api('POST', '/api/servers', { name: f.name.value, host: f.host.value, ssh_user: f.ssh_user.value, ssh_port: Number(f.ssh_port.value) }), 'Servidor adicionado'); if (r) render(); };
  const node = h('div', {}, head('Servidores', 'Máquinas (Docker via SSH) e clusters Kubernetes onde as aplicações podem rodar'),
    h('div', { class: 'card', style: 'margin-bottom:16px' }, list.length ? h('table', {}, h('thead', {}, h('tr', {}, ['Nome', 'Endereço', 'Status', 'Aplicações', 'Verificado', ''].map(x => h('th', {}, x)))),
      h('tbody', {}, list.map(sv => h('tr', {}, h('td', {}, h('b', {}, sv.name)), h('td', { class: 'mono' }, sv.kind === 'kubernetes' ? h('span', {}, badge('running', 'Kubernetes'), ` ${sv.kube_context} · ns ${sv.kube_namespace}`) : `${sv.ssh_user}@${sv.host}:${sv.ssh_port}`), h('td', {}, badge(sv.status === 'online' ? 'success' : 'failed', sv.status), sv.status !== 'online' && sv.detail ? h('div', { class: 'muted' }, sv.detail.slice(0, 90)) : ''),
        h('td', {}, sv.apps.join(', ') || '—'), h('td', { class: 'muted' }, ago(sv.checked_at)),
        h('td', {}, can('dev') && h('button', { class: 'btn sm', onclick: async () => { await act(() => api('POST', `/api/servers/${sv.id}/check`), 'Verificado'); render(); } }, 'Testar'), ' ',
          can('admin') && h('button', { class: 'btn sm dan', onclick: async () => { if (confirm(`Remover o servidor ${sv.name}?`)) { await act(() => api('DELETE', '/api/servers/' + sv.id), 'Removido'); render(); } } }, 'Remover')))))) : empty('Nenhum servidor extra. As aplicações rodam neste computador.')),
    can('admin') && h('details', { class: 'adv', open: !list.length }, h('summary', {}, '+ Adicionar servidor', h('span', { class: 'hint' }, 'máquina com Docker, acessada por SSH')), h('div', { class: 'in' }, h('div', { class: 'form' }, field('Nome', f.name), field('Endereço', f.host), field('Usuário SSH', f.ssh_user), field('Porta SSH', f.ssh_port)),
      h('p', { class: 'muted', style: 'margin-top:10px' }, 'Pré-requisitos no servidor: Docker instalado e o usuário no grupo docker. No computador do painel: acesso por chave SSH (sem senha) e o servidor já conhecido em ~/.ssh/known_hosts (rode ', h('span', { class: 'mono' }, 'ssh usuario@servidor'), ' uma vez). O painel não guarda chaves nem senhas SSH.'),
      h('button', { class: 'btn pri', style: 'margin-top:8px', onclick: add }, 'Adicionar e testar'))),
    can('admin') && clusterCard());
  return { node };
}

// ------------------------------------------------------------------ bancos de dados
async function viewDatabases() {
  const [dbs, apps] = await Promise.all([api('GET', '/api/databases'), api('GET', '/api/apps')]);
  const create = async () => { const locs = can('admin') ? (await act(() => api('GET', '/api/storage'))) || [] : [];
    const n = h('input', { placeholder: 'loja-db' }), e = h('select', {}, ['postgres', 'mysql', 'redis'].map(x => h('option', {}, x)));
    const st = h('select', {}, h('option', { value: '' }, 'Volume do Docker (disco do sistema)'), locs.map(l => h('option', { value: l.id, disabled: !l.ok }, `${l.name} — ${l.path} (${bytes(l.free)} livres${l.ok ? '' : ' · indisponível'})`)));
    modal('Novo banco de dados', h('div', {}, field('Nome', n), field('Motor', e), can('admin') && field('Onde guardar os dados', st), can('admin') && !locs.length && h('p', { class: 'hint' }, 'Para guardar em outro disco, cadastre antes um local em ', h('a', { href: '#/catalog/storage' }, 'Catálogo → Armazenamento'), '.'),
      h('p', { class: 'muted' }, 'O banco roda em um container com senha gerada. Só é acessível pela rede interna do painel e por 127.0.0.1. Quer outro banco (MariaDB, MongoDB…)? Veja o ', h('a', { href: '#/catalog' }, 'Catálogo'), '.')),
      async () => { const r = await act(() => api('POST', '/api/databases', { name: n.value, engine: e.value, storage_id: st.value ? +st.value : null }), 'Banco criado'); if (!r) return false; render(); }, 'Criar'); };
  const removeDb = (d) => { const del = h('input', { type: 'checkbox' });
    modal('Remover ' + d.name, h('div', {}, h('p', {}, 'O container é removido. Por padrão, os dados continuam guardados.'), d.data_path && h('label', { class: 'row', style: 'display:flex;align-items:center;font-size:inherit;color:inherit;gap:8px;margin-top:10px' }, del, h('span', {}, `Apagar também os dados em ${d.data_path} (não tem volta)`))),
      async () => { const r = await act(() => api('DELETE', `/api/databases/${d.id}${del.checked ? '?delete_data=1' : ''}`), 'Banco removido'); if (!r) return false; render(); }, 'Remover'); };
  const logs = async (d) => { const r = await act(() => api('GET', `/api/databases/${d.id}/logs`)); if (r) modal('Logs de ' + d.name, h('pre', { class: 'log' }, r.logs || '(vazio)')); };
  const reveal = async (d) => { if (!confirm('Mostrar a senha? Fica registrado na auditoria.')) return; const r = await act(() => api('POST', `/api/databases/${d.id}/reveal`)); if (r) modal('Conexão de ' + d.name, h('div', {},
      h('label', {}, 'Dentro do Docker (aplicações do painel)'), h('pre', { class: 'log' }, r.url_internal), h('label', {}, 'Da sua máquina (DBeaver, psql…)'), h('pre', { class: 'log' }, r.url_local), h('div', { class: 'kv', style: 'margin-top:10px' }, h('div', {}, 'Usuário'), h('div', { class: 'mono' }, r.user), h('div', {}, 'Senha'), h('div', { class: 'mono' }, r.password), h('div', {}, 'Banco'), h('div', { class: 'mono' }, r.database)))); };
  const edit = async (d) => { const det = await act(() => api('GET', '/api/databases/' + d.id)); if (!det) return;
    const mem = h('input', { type: 'number', min: 32, value: det.limits.memory_mb || '', placeholder: 'sem limite' }), cpu = h('input', { type: 'number', step: '0.1', min: 0.1, value: det.limits.cpus || '', placeholder: 'sem limite' }),
      rst = h('select', {}, ['no', 'on-failure', 'unless-stopped', 'always'].map(x => h('option', { selected: x === det.limits.restart }, x)));
    modal('Editar ' + d.name, h('div', {}, h('p', { class: 'muted' }, 'Ajusta o container sem tocar nos dados. Para trocar nome ou motor, crie outro banco e restaure um backup nele.'), field('Memória máxima (MB)', mem), field('CPUs máximas', cpu), field('Reiniciar automaticamente', rst)),
      async () => { const r = await act(() => api('PUT', '/api/databases/' + d.id, { memory_mb: mem.value, cpus: cpu.value, restart: rst.value }), 'Banco atualizado'); if (!r) return false; render(); }); };
  const linkTo = (d) => { const free = apps.filter(a => !d.links.find(l => l.id === a.id)); const sel = h('select', {}, free.map(a => h('option', { value: a.id }, a.name))), env = h('input', { value: d.engine === 'redis' ? 'REDIS_URL' : 'DATABASE_URL' });
    modal('Vincular ' + d.name + ' a uma aplicação', h('div', {}, h('div', { class: 'card', style: 'margin-bottom:8px' }, h('b', {}, 'Como funciona'), h('ol', { style: 'margin:6px 0 0;padding-left:18px' }, h('li', {}, 'O painel guarda a senha do banco (nunca aparece na tela).'), h('li', {}, 'Ao vincular, a aplicação recebe a variável abaixo com a URL interna de conexão.'), h('li', {}, 'Reinicie a aplicação para ela enxergar a variável.'))), field('Aplicação', sel), field('Nome da variável', env)),
      async () => { if (!sel.value) { toast('Nenhuma aplicação disponível', true); return false; } const r = await act(() => api('POST', `/api/apps/${sel.value}/databases`, { database_id: d.id, env_name: env.value }), 'Vinculado. Reinicie a aplicação para aplicar.'); if (!r) return false; render(); }, 'Vincular'); };
  const node = h('div', {}, head('Bancos de dados', 'Instâncias gerenciadas, vínculos e backups', can('dev') && h('button', { class: 'btn pri', onclick: create }, '+ Novo banco')),
    dbs.length ? h('div', { class: 'grid g3' }, dbs.map(d => { const up = d.status === 'running'; return h('div', { class: 'card' }, h('div', { class: 'row' }, h('span', { class: 'dot ' + (up ? 'ok' : 'bad') }), h('b', {}, d.name), badge(up ? 'success' : 'failed', up ? 'rodando' : d.status === 'exited' ? 'parado' : d.status === 'absent' || d.status === 'error' ? 'sem container' : d.status), h('span', { class: 'badge right' }, d.engine)),
      h('div', { class: 'kv', style: 'margin:10px 0' }, h('div', {}, 'Host interno'), h('div', { class: 'mono' }, d.host + ':' + ({ postgres: 5432, mysql: 3306, redis: 6379 }[d.engine])), h('div', {}, 'Porta local'), h('div', { class: 'mono' }, '127.0.0.1:' + d.port),
        h('div', {}, 'Conexão'), h('div', { class: 'mono' }, d.url_masked), h('div', {}, 'Dados'), h('div', { class: 'mono', style: 'font-size:12px;word-break:break-all' }, d.storage ? `${d.storage.name} · ${d.data_path}` : 'volume do Docker'), h('div', {}, 'Aplicações'), h('div', {}, d.links.length ? d.links.map(l => h('span', { style: 'margin-right:8px' }, h('a', { href: '#/apps/' + l.id }, l.name), can('dev') && h('a', { href: '#', title: 'desvincular', onclick: async (e) => { e.preventDefault(); if (await act(() => api('DELETE', `/api/apps/${l.id}/databases/${d.id}`), 'Desvinculado')) render(); } }, '✕'))) : '—')),
      h('div', { class: 'row' }, can('dev') && (up ? [h('button', { class: 'btn sm', onclick: async () => { if (await act(() => api('POST', `/api/databases/${d.id}/action`, { action: 'stop' }), 'Banco parado')) render(); } }, 'Parar'), h('button', { class: 'btn sm', onclick: async () => { if (await act(() => api('POST', `/api/databases/${d.id}/action`, { action: 'restart' }), 'Reiniciado')) render(); } }, 'Reiniciar')]
          : h('button', { class: 'btn sm pri', onclick: async () => { if (await act(() => api('POST', `/api/databases/${d.id}/action`, { action: 'start' }), 'Banco iniciado')) render(); } }, 'Iniciar')),
        can('dev') && h('button', { class: 'btn sm', onclick: () => linkTo(d) }, 'Vincular a app'), can('dev') && h('button', { class: 'btn sm', onclick: () => logs(d) }, 'Logs'),
        can('admin') && h('button', { class: 'btn sm', onclick: () => edit(d) }, 'Editar'), can('admin') && h('button', { class: 'btn sm', onclick: () => reveal(d) }, 'Ver senha')),
      h('div', { class: 'row', style: 'margin-top:8px' }, can('dev') && h('button', { class: 'btn sm', onclick: () => act(() => api('POST', `/api/databases/${d.id}/backup`), 'Backup criado (veja o menu Backups)') }, 'Backup agora'), h('a', { class: 'btn sm', href: '#/backups' }, 'Backups'),
        can('admin') && h('button', { class: 'btn sm dan right', onclick: () => removeDb(d) }, 'Remover'))); })) : empty('Nenhum banco ainda. Clique em "+ Novo banco".'));
  return { node, poll: true };
}

// ------------------------------------------------------------------ containers Docker da máquina
const DCK = { data: null, busy: new Set(), timer: null };
async function viewDocker() {
  const first = await api('GET', '/api/docker'); DCK.data = first;
  if (!first.available) return { node: h('div', {}, head('Containers', 'Docker da máquina'), h('div', { class: 'card' }, h('h2', {}, 'Docker indisponível'), h('p', {}, first.detail), h('p', { class: 'muted' }, 'O usuário que roda o painel precisa estar no grupo docker.'))) };
  const root = h('div', {}), listBox = h('div', { class: 'card' }), stats = h('section', { class: 'card kpis', style: 'margin-bottom:14px', 'aria-label': 'Resumo dos containers' }), chips = h('div', { class: 'tabs', style: 'margin:0' });
  const st = () => ({ filter: sessionStorage.getItem('tb_dfilter') || 'all', q: (sessionStorage.getItem('tb_dq') || '').toLowerCase() });
  const stBadge = (c) => badge(c.state === 'running' ? 'success' : c.state === 'paused' ? 'warning' : 'skipped', { running: 'rodando', paused: 'pausado', exited: 'parado', created: 'criado', restarting: 'reiniciando' }[c.state] || c.state);
  const ownerBadge = (c) => c.managed ? h('span', { class: 'badge b-info' }, { app: 'app', database: 'banco', proxy: 'proxy', monitoring: 'monitoramento' }[c.managed.kind] + ' · ' + c.managed.name) : h('span', { class: 'badge' }, 'externo');
  // ação com resposta imediata: o botão mostra "…" e o estado muda na hora; o servidor confirma em seguida
  const NEXT = { pause: 'paused', unpause: 'running', stop: 'exited', start: 'running', restart: 'running' };
  const go2 = async (c, action, msg) => {
    if (DCK.busy.has(c.name)) return;
    if (action === 'remove' && !confirm(`Remover o container ${c.name}? Os volumes são preservados.`)) return;
    if (action === 'stop' && c.managed && !confirm(`${c.name} é gerenciado pelo painel (${c.managed.name}). Parar mesmo assim?`)) return;
    DCK.busy.add(c.name); const old = c.state; if (NEXT[action]) c.state = NEXT[action]; if (action === 'remove') c.removing = true; draw();
    try { await api('POST', `/api/docker/${encodeURIComponent(c.name)}/action`, { action }); toast(msg); }
    catch (e) { c.state = old; c.removing = false; toast(e.message, true); }
    DCK.busy.delete(c.name); await refresh(true);
  };
  const logs = async (c) => { const r = await act(() => api('GET', `/api/docker/${encodeURIComponent(c.name)}/logs`)); if (r) modal('Logs de ' + c.name, h('pre', { class: 'log' }, r.logs || '(vazio)')); };
  const limits = async (c) => { const l = await act(() => api('GET', `/api/docker/${encodeURIComponent(c.name)}/limits`)); if (!l) return;
    const mem = h('input', { type: 'number', min: 32, value: l.memory_mb || '', placeholder: 'sem limite' }), cpu = h('input', { type: 'number', step: '0.1', min: 0.1, value: l.cpus || '', placeholder: 'sem limite' }), rst = h('select', {}, ['no', 'on-failure', 'unless-stopped', 'always'].map(x => h('option', { selected: x === l.restart }, x)));
    modal('Configurar ' + c.name, h('div', {}, h('p', { class: 'muted' }, 'Vale já, sem recriar o container. Deixe vazio para não alterar.'), field('Memória máxima (MB)', mem), field('CPUs máximas', cpu), field('Reiniciar automaticamente', rst)),
      async () => { if (!can('admin')) { toast('Só administradores alteram limites', true); return false; } const r = await act(() => api('PUT', `/api/docker/${encodeURIComponent(c.name)}/limits`, { memory_mb: mem.value, cpus: cpu.value, restart: rst.value }), 'Configuração aplicada'); if (!r) return false; refresh(true); }); };
  const btn = (c, label, action, msg, cls) => h('button', { class: 'btn sm ' + (cls || ''), disabled: DCK.busy.has(c.name), onclick: () => go2(c, action, msg) }, DCK.busy.has(c.name) ? '…' : label);
  function draw() {
    const o = DCK.data, { filter, q } = st(), c = o.counts;
    stats.replaceChildren(...[['Total', c.total], ['Rodando', c.running], ['Parados', c.stopped], ['Fora do painel', c.external]].map(([t, v]) => h('div', { class: 'k' }, h('b', {}, v), h('span', {}, t))));
    chips.replaceChildren(...[['all', 'Todos'], ['run', 'Rodando'], ['stop', 'Parados'], ['ext', 'Externos']].map(([k, t]) => h('a', { href: '#', class: k === filter ? 'on' : '', onclick: (e) => { e.preventDefault(); sessionStorage.setItem('tb_dfilter', k); draw(); } }, t)));
    const list = o.containers.filter(x => !x.removing && (filter === 'all' || (filter === 'ext' ? !x.managed : filter === 'run' ? x.state === 'running' : x.state !== 'running')) && (!q || (x.name + x.image).toLowerCase().includes(q)));
    listBox.replaceChildren(list.length ? h('table', {}, h('thead', {}, h('tr', {}, ['Container', 'Estado', 'Origem', 'Portas', 'CPU', 'Memória', ''].map(x => h('th', {}, x)))),
      h('tbody', {}, list.map(x => h('tr', { class: DCK.busy.has(x.name) ? 'busy' : '' }, h('td', {}, h('b', {}, x.name), h('div', { class: 'hint mono' }, x.image)), h('td', {}, stBadge(x), h('div', { class: 'hint' }, x.status)), h('td', {}, ownerBadge(x)), h('td', { class: 'mono' }, x.ports ? x.ports.split(', ').map(p => h('div', {}, p)) : '—'),
        h('td', {}, x.cpu == null ? '—' : x.cpu.toFixed(1) + '%'), h('td', {}, x.mem_mb == null ? '—' : Math.round(x.mem_mb) + ' MB'),
        h('td', {}, h('div', { class: 'row', style: 'gap:4px;flex-wrap:nowrap' }, can('dev') && (x.state === 'running' ? [btn(x, 'Reiniciar', 'restart', 'Reiniciado'), menu('Mais ações para ' + x.name, btn(x, 'Pausar', 'pause', 'Pausado'), btn(x, 'Parar', 'stop', 'Parado'))]
          : x.state === 'paused' ? btn(x, 'Retomar', 'unpause', 'Retomado', 'pri') : btn(x, 'Iniciar', 'start', 'Iniciado', 'pri')),
          can('dev') && h('button', { class: 'btn sm', onclick: () => logs(x) }, 'Logs'), h('button', { class: 'btn sm', onclick: () => limits(x) }, 'Config.'), can('admin') && !x.managed && btn(x, '✕', 'remove', 'Removido', 'dan'))))))) : empty('Nenhum container neste filtro.'));
    decorateTables(listBox);
  }
  // atualização em segundo plano: só redesenha se algo mudou e nada está sendo usado; nunca troca a tela inteira
  async function refresh(force) {
    if (!location.hash.startsWith('#/docker')) return;
    try { const n = await api('GET', '/api/docker'); if (force || JSON.stringify(n.containers) !== JSON.stringify(DCK.data.containers)) { DCK.data = n; if (!document.querySelector('.modal')) draw(); } } catch { /* tenta de novo no próximo ciclo */ }
  }
  clearInterval(DCK.timer); DCK.timer = setInterval(() => { if (!location.hash.startsWith('#/docker')) return clearInterval(DCK.timer); if (!document.hidden && !DCK.busy.size) refresh(false); }, 8000);
  const search = h('input', { value: sessionStorage.getItem('tb_dq') || '', placeholder: 'buscar por nome ou imagem', style: 'max-width:280px', oninput: (e) => { sessionStorage.setItem('tb_dq', e.target.value); draw(); } });
  root.append(head('Containers', `Docker ${first.version} · tudo o que roda nesta máquina, do painel ou não`), stats, h('div', { class: 'row', style: 'margin-bottom:12px' }, chips, search), listBox);
  draw();
  return { node: root };
}

// ------------------------------------------------------------------ monitoramento, segurança, auditoria, usuários, configurações
async function viewMonitoring(parts) {
  const g = S.settings.grafana_url, p = S.settings.prometheus_url, tab = parts[1] || 'central';
  const tabs = h('div', { class: 'tabs' }, [['central', 'Visão central'], ['grafana', 'Grafana']].map(([k, l]) => h('a', { href: '#/monitoring/' + (k === 'central' ? '' : k), class: k === tab ? 'on' : '' }, l)));
  if (tab === 'grafana') return { node: h('div', {}, head('Monitoramento', 'Dashboards do Grafana', p && h('a', { class: 'btn', href: p, target: '_blank', rel: 'noopener' }, 'Abrir Prometheus')), tabs,
    g ? h('iframe', { class: 'graf', src: g, title: 'Grafana', referrerpolicy: 'no-referrer' }) : h('div', { class: 'card' }, h('h2', {}, 'Conecte o Grafana'), h('p', {}, 'Informe o endereço do Grafana em Configurações (por exemplo http://localhost:3001). Rode "make monitoring-up" para subir Prometheus + Grafana já ligados ao painel.'))) };
  const hours = Number(sessionStorage.getItem('tb_range') || 6);
  const m = await api('GET', '/api/monitoring?hours=' + hours);
  const sel = h('select', { style: 'width:auto', onchange: (e) => { sessionStorage.setItem('tb_range', e.target.value); render(); } }, [1, 6, 24, 72].map(x => h('option', { value: x, selected: x === hours }, x < 24 ? x + ' h' : x / 24 + ' d')));
  const hl = m.host.latest, memp = (r) => 100 * r.mem_used_mb / Math.max(1, r.mem_total_mb), diskp = (r) => 100 * r.disk_used_gb / Math.max(0.01, r.disk_total_gb);
  const series = m.host.series.map(r => ({ ...r, memp: memp(r), diskp: diskp(r) }));
  const kpi = (t, v, sub, cls) => h('div', { class: 'card kpi ' + (cls || '') }, h('div', { class: 'muted' }, t), h('div', { class: 'big' }, v), sub && h('div', { class: 'muted' }, sub));
  const appsUp = m.apps.filter(a => a.published && a.up > 0).length, appsPub = m.apps.filter(a => a.published).length, d = m.deploys;
  const act_ = m.alerts.active;
  const node = h('div', {}, head('Monitoramento central', 'Servidores, aplicações, bancos, backups e alertas', sel, g && h('a', { class: 'btn', href: '#/monitoring/grafana' }, 'Grafana')), tabs,
    h('div', { class: 'grid g4', style: 'margin-bottom:14px' },
      kpi('Alertas ativos', act_.length, act_.length ? act_[0].title : 'tudo certo', act_.length ? 'bad' : 'good'), kpi('Aplicações no ar', `${appsUp}/${appsPub}`, `${m.apps.length} cadastradas`),
      kpi('Deploys por dia', d.frequency_per_day, `${d.total} em 14 dias · ${d.failure_rate ?? 0}% com falha`), kpi('Pipeline médio', d.avg_pipeline_s ? d.avg_pipeline_s + ' s' : '—', d.mttr_s ? 'recuperação média ' + Math.round(d.mttr_s / 60) + ' min' : `${d.rollbacks} rollbacks`)),
    act_.length ? h('div', { class: 'card badbox', style: 'margin-bottom:14px' }, h('h2', {}, 'Alertas ativos'), h('table', {}, h('tbody', {}, act_.map(a => h('tr', {}, h('td', {}, badge(a.severity === 'critical' ? 'failed' : 'warning', a.severity === 'critical' ? 'crítico' : 'atenção')), h('td', {}, h('b', {}, a.title)), h('td', { class: 'muted' }, a.detail), h('td', { class: 'muted' }, ago(a.since))))))) : null,
    h('h2', { style: 'margin:6px 0 10px' }, 'Servidor do painel'),
    hl ? h('div', { class: 'grid g4', style: 'margin-bottom:14px' }, [['CPU', series, 'cpu', hl.cpu.toFixed(0) + '%', '%', m.thresholds.alert_cpu], ['Memória', series, 'memp', memp(hl).toFixed(0) + '% de ' + Math.round(hl.mem_total_mb / 1024 * 10) / 10 + ' GB', '%', m.thresholds.alert_mem],
        ['Disco', series, 'diskp', diskp(hl).toFixed(0) + '% de ' + Math.round(hl.disk_total_gb) + ' GB', '%', m.thresholds.alert_disk], ['Carga (1 min)', series, 'load1', hl.load1, '', 0]].map(([t, pts, k, val, u, th]) =>
        h('div', { class: 'card' }, h('div', { class: 'muted' }, t), h('div', { class: 'big' }, val), chart(pts, k, { unit: u, max: u === '%' ? 100 : undefined })))) : h('div', { class: 'card', style: 'margin-bottom:14px' }, empty('Sem dados do servidor ainda (a coleta roda a cada ~15 s; só funciona quando o painel roda em Linux).')),
    h('h2', { style: 'margin:6px 0 10px' }, 'Servidores'), h('div', { class: 'card', style: 'margin-bottom:14px' }, h('table', {}, h('thead', {}, h('tr', {}, ['Servidor', 'Endereço', 'Estado', 'Réplicas'].map(x => h('th', {}, x)))),
      h('tbody', {}, m.servers.map(sv => h('tr', {}, h('td', {}, h('b', {}, sv.name)), h('td', { class: 'mono' }, sv.host), h('td', {}, badge(sv.status === 'online' ? 'success' : 'failed', sv.status)), h('td', {}, sv.replicas)))))),
    h('h2', { style: 'margin:6px 0 10px' }, 'Aplicações'), h('div', { class: 'card', style: 'margin-bottom:14px' }, m.apps.length ? h('table', {}, h('thead', {}, h('tr', {}, ['Aplicação', 'Réplicas', 'CPU', 'Memória', 'Latência', 'Disponib. 24 h', 'Tendência de CPU'].map(x => h('th', {}, x)))),
      h('tbody', {}, m.apps.map(a => h('tr', {}, h('td', {}, h('a', { href: `#/apps/${a.id}/metrics` }, a.name), a.domain ? h('div', { class: 'muted' }, a.domain) : ''),
        h('td', {}, a.up == null ? '—' : badge(a.up === a.total ? 'success' : a.up ? 'warning' : 'failed', `${a.up}/${a.total}`)), h('td', {}, a.cpu != null ? a.cpu.toFixed(1) + '%' : '—'), h('td', {}, a.mem_mb != null ? Math.round(a.mem_mb) + ' MB' : '—'),
        h('td', {}, a.latency_ms != null ? Math.round(a.latency_ms) + ' ms' : '—'), h('td', {}, a.uptime_24h != null ? a.uptime_24h + '%' : '—'), h('td', {}, a.series.length ? spark(a.series, 'cpu', '#1FBFA8') : ''))))) : empty('Sem aplicações.')),
    h('div', { class: 'grid g2' }, h('div', {}, h('h2', { style: 'margin:6px 0 10px' }, 'Bancos de dados'), h('div', { class: 'card' }, m.databases.length ? h('table', {}, h('thead', {}, h('tr', {}, ['Banco', 'Estado', 'Memória', 'Último backup'].map(x => h('th', {}, x)))),
        h('tbody', {}, m.databases.map(b => h('tr', {}, h('td', {}, h('b', {}, b.name), ' ', badge('skipped', b.engine)), h('td', {}, b.up == null ? '—' : badge(b.up ? 'success' : 'failed', b.up ? 'no ar' : 'parado')), h('td', {}, b.mem_mb != null ? Math.round(b.mem_mb) + ' MB' : '—'),
          h('td', {}, b.last_backup ? ago(b.last_backup.created_at) : badge('warning', 'nunca')))))) : empty('Nenhum banco.'))),
      h('div', {}, h('h2', { style: 'margin:6px 0 10px' }, 'Deploys (14 dias)'), h('div', { class: 'card' }, bars(d.per_day), h('div', { class: 'muted', style: 'margin-top:6px' }, 'verde = sucesso · vermelho = falha · backups: ', bytes(m.backups.total_bytes), m.backups.failed_24h ? ' · ' + m.backups.failed_24h + ' com falha nas últimas 24 h' : '')))));
  return { node, poll: true };
}

async function viewBackups() {
  const r = await api('GET', '/api/backups'), o = r.overview, items = r.items;
  const policy = (d) => { const e = h('input', { type: 'number', value: d.every_h, min: 0, max: 720 }), k = h('input', { type: 'number', value: d.keep, min: 1, max: 90 });
    modal(`Política de backup — ${d.name}`, h('div', {}, field('Fazer backup a cada (horas, 0 = desligado)', e), field('Quantos backups manter', k), h('p', { class: 'muted' }, 'Os backups mais antigos além do limite são apagados. Backups feitos antes de deploy e antes de restaurar nunca são apagados automaticamente.')),
      async () => { if (!(await act(() => api('PUT', `/api/databases/${d.id}/backup-policy`, { every_h: Number(e.value), keep: Number(k.value) }), 'Política salva'))) return false; render(); }, 'Salvar'); };
  const restore = (b) => { const c = h('input', { placeholder: b.ref_name });
    modal('Restaurar backup', h('div', {}, h('p', {}, 'Os dados atuais de ', h('b', {}, b.ref_name), ' serão substituídos pelo conteúdo de ', h('span', { class: 'mono' }, b.file), ' (', when(b.created_at), ').'), h('p', { class: 'muted' }, 'Antes de restaurar, o painel salva o estado atual em um backup de segurança, para você poder desfazer.'), field(`Digite "${b.ref_name}" para confirmar`, c)),
      async () => { const x = await act(() => api('POST', `/api/backups/${b.id}/restore`, { confirm: c.value }), 'Restaurado'); if (!x) return false; render(); }, 'Restaurar'); };
  const TRG = { manual: 'manual', schedule: 'agendado', 'pre-deploy': 'antes do deploy', 'pre-restore': 'antes de restaurar' };
  const row = (b) => h('tr', {}, h('td', {}, when(b.created_at)), h('td', {}, h('b', {}, b.ref_name), ' ', badge('skipped', b.kind === 'database' ? 'banco' : b.kind === 'volume' ? 'volume' : 'painel')), h('td', {}, badge(b.trigger === 'manual' ? 'skipped' : 'warning', TRG[b.trigger] || b.trigger)),
    h('td', {}, b.status === 'ok' ? bytes(b.size) : badge('failed', 'falhou'), b.status !== 'ok' && b.note ? h('div', { class: 'muted' }, b.note.slice(0, 80)) : ''),
    h('td', {}, can('admin') && b.status === 'ok' && b.exists && [b.kind !== 'panel' && h('button', { class: 'btn sm', onclick: () => restore(b) }, 'Restaurar'), ' ', h('button', { class: 'btn sm', onclick: () => download(`/api/backups/${b.id}/download`, b.file) }, 'Baixar'), ' ',
      h('button', { class: 'btn sm dan', onclick: () => confirm('Apagar este backup?') && act(() => api('DELETE', '/api/backups/' + b.id), 'Apagado').then(render) }, 'Apagar')]));
  const node = h('div', {}, head('Backups', `Bancos, volumes das aplicações e o próprio painel · ${bytes(o.total_bytes)} em disco`),
    h('div', { class: 'card', style: 'margin-bottom:14px' }, h('h2', {}, 'Bancos de dados'), o.databases.length ? h('table', {}, h('thead', {}, h('tr', {}, ['Banco', 'Agenda', 'Último backup', 'Guardados', ''].map(x => h('th', {}, x)))),
      h('tbody', {}, o.databases.map(d => h('tr', {}, h('td', {}, h('b', {}, d.name), ' ', badge('skipped', d.engine)), h('td', {}, d.every_h ? `a cada ${d.every_h} h · manter ${d.keep}` : badge('warning', 'desligada')), h('td', {}, d.last ? ago(d.last.created_at) : badge('warning', 'nunca')), h('td', {}, d.count),
        h('td', {}, can('dev') && [h('button', { class: 'btn sm', onclick: () => act(() => api('POST', `/api/databases/${d.id}/backup`), 'Backup criado').then(render) }, 'Backup agora'), ' ', h('button', { class: 'btn sm', onclick: () => policy(d) }, 'Agenda')]))))) : empty('Nenhum banco criado.')),
    h('div', { class: 'grid g2', style: 'margin-bottom:14px' },
      h('div', { class: 'card' }, h('h2', {}, 'Volumes das aplicações'), o.apps.some(a => a.volumes.length) ? h('table', {}, h('tbody', {}, o.apps.filter(a => a.volumes.length).map(a => h('tr', {}, h('td', {}, h('a', { href: `#/apps/${a.id}/config` }, a.name)), h('td', { class: 'muted' }, a.volumes.map(v => v.path).join(', ')),
        h('td', {}, can('dev') && h('button', { class: 'btn sm', onclick: () => act(() => api('POST', `/api/apps/${a.id}/backup-volumes`), 'Volumes salvos').then(render) }, 'Backup agora')))))) : empty('Nenhuma aplicação usa volumes. Defina em Aplicação → Configuração.'),
        h('p', { class: 'muted', style: 'margin-top:8px' }, 'Aplicações com "backup antes do deploy" salvam bancos vinculados e volumes automaticamente antes de cada publicação.')),
      h('div', { class: 'card' }, h('h2', {}, 'Banco do próprio painel'), h('div', { class: 'kv' }, h('div', {}, 'Último'), h('div', {}, o.panel.last ? ago(o.panel.last) : 'nunca'), h('div', {}, 'Agenda'), h('div', {}, o.panel.every_h ? `a cada ${o.panel.every_h} h · manter ${o.panel.keep}` : 'desligada')),
        h('p', { class: 'muted' }, 'Contém usuários, aplicações e segredos. O arquivo fica com permissão restrita; guarde cópias fora deste servidor.'),
        can('admin') && h('button', { class: 'btn', onclick: () => act(() => api('POST', '/api/backups/panel'), 'Backup do painel criado').then(render) }, 'Backup agora'))),
    h('div', { class: 'card' }, h('h2', {}, 'Histórico'), items.length ? h('table', {}, h('thead', {}, h('tr', {}, ['Quando', 'Origem', 'Tipo', 'Tamanho', ''].map(x => h('th', {}, x)))), h('tbody', {}, items.map(row))) : empty('Nenhum backup ainda.')));
  return { node };
}

async function viewGroups() {
  const gs = await api('GET', '/api/env-groups');
  const edit = (g) => { const body = h('tbody'), dels = [];
    const add = (k, v, sec) => { const kk = h('input', { value: k || '', readOnly: !!k, placeholder: 'NOME', class: 'mono' }), vv = h('input', { value: v || '', placeholder: 'valor', class: 'mono' }), sc = h('input', { type: 'checkbox', checked: sec !== false, style: 'width:auto' });
      const tr = h('tr', {}, h('td', {}, kk), h('td', {}, vv), h('td', {}, sc), h('td', {}, h('button', { class: 'btn sm dan', onclick: () => { if (k) dels.push(k); tr.remove(); } }, 'x'))); tr._g = () => ({ key: kk.value.trim(), value: vv.value, secret: sc.checked }); body.append(tr); };
    g.vars.forEach(v => add(v.key, v.value, v.secret));
    modal(`Grupo ${g.name}`, h('div', {}, h('table', {}, h('thead', {}, h('tr', {}, ['Nome', 'Valor', 'Secreto', ''].map(x => h('th', {}, x)))), body), h('button', { class: 'btn sm', style: 'margin-top:8px', onclick: () => add('', '', true) }, '+ Variável')),
      async () => { if (!(await act(() => api('PUT', `/api/env-groups/${g.id}`, { vars: [...body.children].map(t => t._g()).filter(x => x.key), delete: dels }), 'Grupo salvo'))) return false; render(); }, 'Salvar'); };
  const create = () => { const n = h('input', { placeholder: 'smtp-e-observabilidade' }), d = h('input', { placeholder: 'para que serve (opcional)' });
    modal('Novo grupo de variáveis', h('div', {}, field('Nome', n), field('Descrição', d)), async () => { if (!(await act(() => api('POST', '/api/env-groups', { name: n.value, description: d.value }), 'Grupo criado'))) return false; render(); }, 'Criar'); };
  const node = h('div', {}, head('Variáveis comuns', 'Defina uma vez e use em várias aplicações. Prioridade: grupos, terabits.toml, variáveis da aplicação, URLs dos bancos', can('dev') && h('button', { class: 'btn pri', onclick: create }, '+ Novo grupo')),
    gs.length ? h('div', { class: 'grid g3' }, gs.map(g => h('div', { class: 'card' }, h('div', { class: 'row' }, h('b', {}, g.name), can('admin') && !g.apps.length && h('button', { class: 'btn sm dan right', onclick: () => confirm('Remover o grupo?') && act(() => api('DELETE', '/api/env-groups/' + g.id), 'Removido').then(render) }, 'remover')),
      g.description && h('div', { class: 'muted' }, g.description), h('div', { class: 'kv', style: 'margin:10px 0' }, ...g.vars.flatMap(v => [h('div', { class: 'mono' }, v.key), h('div', { class: 'mono' }, v.value)])),
      h('div', { class: 'muted' }, 'Usado por: ', g.apps.length ? g.apps.map(a => h('a', { href: '#/apps/' + a.id + '/config', style: 'margin-right:6px' }, a.name)) : 'ninguma aplicação ainda'), can('dev') && h('button', { class: 'btn sm', style: 'margin-top:10px', onclick: () => edit(g) }, 'Editar variáveis')))) : h('div', { class: 'card' }, empty('Nenhum grupo ainda.')));
  return { node };
}

async function viewSecurity() {
  const s = await api('GET', '/api/security');
  const node = h('div', {}, head('Segurança e acesso', 'Verificações do pipeline e da plataforma'), await EXTRA.readinessCard(),
    h('div', { class: 'grid g2' }, h('div', { class: 'card' }, h('h2', {}, 'Postura da plataforma'), s.checks.map(c => h('div', { class: 'check' }, h('span', { class: 'badge b-' + (c.ok ? 'success' : 'warning') }, c.ok ? '✓' : '!'), h('div', {}, h('div', {}, c.name), !c.ok && c.hint && h('div', { class: 'muted' }, c.hint)))),
        h('p', { class: 'muted', style: 'margin-top:10px' }, 'Logins com falha nas últimas 24 h: ', h('b', {}, s.failed_logins_24h))),
      h('div', { class: 'card' }, h('h2', {}, 'Última verificação por aplicação'), s.apps.length ? s.apps.map(r => h('div', { class: 'check' }, h('div', { style: 'flex:1' }, h('div', { class: 'row' }, h('b', {}, h('a', { href: '#/apps/' + r.app_id }, r.app)), r.scan ? badge(r.scan.status) : badge('skipped', 'sem verificação'), badge(r.trivy ? 'success' : 'skipped', r.trivy ? 'Trivy ligado' : 'Trivy desligado')),
        r.scan && h('pre', { class: 'log', style: 'margin-top:8px;max-height:170px' }, r.scan.log), r.scan && h('a', { href: `#/apps/${r.app_id}/pipelines/${r.scan.dep}` }, 'ver pipeline #' + r.scan.dep)))) : empty('Sem aplicações.'))),
    h('div', { class: 'card', style: 'margin-top:14px' }, h('h2', {}, 'O que o pipeline verifica antes de publicar'), h('ul', { style: 'margin:0;padding-left:20px' },
      h('li', {}, 'Segredos no código (chaves AWS, chaves privadas, tokens, senhas fixas): bloqueia o deploy.'), h('li', {}, 'Dockerfile: usuário não-root, HEALTHCHECK e imagem base com versão fixa (avisos).'),
      h('li', {}, 'Vulnerabilidades CRITICAL na imagem com Trivy (opcional por aplicação): bloqueia o deploy.'), h('li', {}, 'Candidato saudável antes de tocar na produção, e rollback automático se o smoke test falhar.'))));
  return { node };
}

// ------------------------------------------------------------------ verificações (portas, aplicações, segurança)
const SEV = { critical: 'crítico', high: 'alto', medium: 'médio', low: 'baixo', info: 'info' };
const CAT = { ports: 'Portas', apps: 'Aplicações', security: 'Segurança' };
async function viewChecks() {
  const c = await api('GET', '/api/checks?cached=1');
  const run = async () => { if (await act(() => api('POST', '/api/checks/run'), 'Verificação concluída')) render(); };
  const rescan = async () => { if (await act(() => api('POST', '/api/checks/rescan'), 'Nova varredura de imagens iniciada')) setTimeout(render, 4000); };
  const kp = (sev, cls) => h('div', { class: 'card kpi ' + (c.counts[sev] ? cls : 'good') }, h('div', { class: 'muted' }, SEV[sev]), h('div', { class: 'big' }, c.counts[sev] || 0));
  const groups = ['ports', 'apps', 'security'].map(cat => [cat, c.findings.filter(f => f.category === cat)]);
  const ap = h('input', { value: c.allowed_ports || '', placeholder: 'ex.: 8081, 9000' });
  const node = h('div', {}, head('Verificações', c.last_run ? 'Última execução ' + ago(c.last_run) + ' · automática a cada 5 min' : 'Ainda não executou',
      can('dev') && h('button', { class: 'btn', onclick: rescan }, 'Reescanear imagens'), can('dev') && h('button', { class: 'btn pri', onclick: run }, 'Verificar agora')),
    h('div', { class: 'grid g4', style: 'margin-bottom:16px' }, kp('critical', 'bad'), kp('high', 'bad'), kp('medium', ''), kp('low', '')),
    h('div', { class: 'grid g2' },
      h('div', { class: 'card' }, h('h2', {}, 'Achados abertos'), c.findings.length ? groups.filter(g => g[1].length).map(([cat, fs]) => h('div', {}, h('h3', { class: 'muted', style: 'margin-top:10px' }, CAT[cat] || cat),
          fs.map(f => h('div', { class: 'check' }, h('div', { class: 'sev ' + f.severity }), h('div', { style: 'flex:1;min-width:0' }, h('div', { class: 'row' }, h('b', {}, f.title), badge(f.severity, SEV[f.severity])),
            f.detail && h('div', { class: 'muted' }, f.detail), f.hint && h('div', { class: 'hint' }, '→ ' + f.hint), h('div', { class: 'hint' }, 'aberto ' + ago(f.since))))))) : h('div', { class: 'empty' }, '✓ Nenhum achado aberto.')),
      h('div', {}, h('div', { class: 'card' }, h('h2', {}, 'Portas das aplicações'), c.ports.length ? h('div', { class: 'portgrid' }, c.ports.map(p => h('div', { class: 'port' + (p.up ? '' : ' down') }, h('div', { class: 'row' }, h('span', { class: 'dot ' + (p.up ? 'ok' : 'bad') }), h('b', {}, p.app)), h('div', { class: 'hint' }, 'réplica ' + p.replica + ' · porta ' + p.port + (p.up ? ' · aberta' : ' · sem resposta'))))) : empty('Nenhuma aplicação publicada.')),
        h('div', { class: 'card', style: 'margin-top:16px' }, h('h2', {}, 'Portas permitidas no servidor'), h('p', { class: 'muted' }, 'Qualquer outra porta ouvindo em todas as interfaces vira um achado. 22 (SSH) e a do painel já são aceitas.'),
          h('div', { class: 'row' }, h('div', { style: 'flex:1;min-width:160px' }, ap), can('admin') && h('button', { class: 'btn pri', onclick: async () => { if (await act(() => api('PUT', '/api/checks/allowed-ports', { ports: ap.value }), 'Portas salvas')) render(); } }, 'Salvar'))),
        c.recent.length ? h('div', { class: 'card', style: 'margin-top:16px' }, h('h2', {}, 'Resolvidos recentemente'), c.recent.map(r => h('div', { class: 'check' }, badge('success', '✓'), h('div', {}, r.title, h('div', { class: 'hint' }, ago(r.resolved_at)))))) : null)));
  return { node, poll: true };
}

// ------------------------------------------------------------------ GitHub e GitLab
async function viewGithub() {
  const g = await api('GET', '/api/github'), st = g.settings, gl = st.gitlab || {};
  const mk = (ph, set, hint) => h('input', { type: 'password', placeholder: set ? 'token salvo (' + hint + ') — deixe vazio para manter' : ph, autocomplete: 'off' });
  const tok = mk('ghp_… ou github_pat_…', st.token_set, st.token_hint), gtok = mk('glpat-…', gl.token_set, gl.token_hint);
  const hosts = h('input', { value: (gl.hosts || []).join(', '), placeholder: 'gitlab.suaempresa.com (só para GitLab self-managed; gitlab.com já vale)', class: 'mono' }), pub = h('input', { value: st.public_url || '', placeholder: 'https://painel.suaempresa.com' });
  const save = async () => { const body = { public_url: pub.value, gitlab_hosts: hosts.value }; if (tok.value) body.token = tok.value; if (gtok.value) body.gitlab_token = gtok.value; if (await act(() => api('PUT', '/api/github', body), 'Configuração Git salva')) render(); };
  const test = async (provider) => { const r = await act(() => api('POST', '/api/github/test', { provider })); if (r) toast('Conectado como ' + r.login + (r.host ? ' em ' + r.host : '')); };
  const prov = (r) => r.provider === 'gitlab' ? badge('warning', 'GitLab') : r.provider === 'github' ? badge('info', 'GitHub') : badge('skipped', 'outro Git');
  const node = h('div', {}, head('GitHub e GitLab', 'Status no commit, CI como portão do deploy, previews e métricas — nos dois provedores'),
    h('div', { class: 'grid g2' },
      h('div', { class: 'card' }, h('h2', {}, 'GitHub'), h('p', { class: 'muted' }, 'Token com permissão de "Commit statuses" e leitura de "Actions", "Pull requests" e "Webhooks". Ele nunca volta para a tela.'),
        field('Token de acesso do GitHub', tok),
        h('div', { class: 'row', style: 'margin-top:10px' }, can('admin') && h('button', { class: 'btn', disabled: !st.token_set, onclick: () => test('github') }, 'Testar GitHub'), st.token_set ? badge('success', 'token configurado') : badge('warning', 'sem token'))),
      h('div', { class: 'card' }, h('h2', {}, 'GitLab (gitlab.com ou self-managed)'), h('p', { class: 'muted' }, 'Token de acesso pessoal ou de projeto com o escopo "api" (status no commit, pipelines, merge requests e webhooks). O token global só é enviado para gitlab.com e para os hosts listados abaixo; também funciona um token por aplicação.'),
        field('Token de acesso do GitLab', gtok), field('Hosts de GitLab self-managed (separados por vírgula)', hosts),
        h('div', { class: 'row', style: 'margin-top:10px' }, can('admin') && h('button', { class: 'btn', disabled: !gl.token_set, onclick: () => test('gitlab') }, 'Testar GitLab'), gl.token_set ? badge('success', 'token configurado') : badge('warning', 'sem token')))),
    h('div', { class: 'grid g2', style: 'margin-top:16px' },
      h('div', { class: 'card' }, h('h2', {}, 'Painel'), field('URL pública do painel (aparece no link do status do commit e nos webhooks)', pub), h('div', { class: 'row', style: 'margin-top:14px' }, can('admin') && h('button', { class: 'btn pri', onclick: save }, 'Salvar'))),
      h('div', { class: 'card' }, h('h2', {}, 'Como funciona'), h('div', { class: 'trail' }, h('span', { class: 'step' }, 'push'), h('span', { class: 'arrow' }, '→'), h('span', { class: 'step' }, 'Actions / GitLab CI'), h('span', { class: 'arrow' }, '→'), h('span', { class: 'step' }, 'portão "ci"'), h('span', { class: 'arrow' }, '→'), h('span', { class: 'step' }, 'deploy')),
        h('ul', { style: 'margin:0;padding-left:20px' }, h('li', {}, 'Cada pipeline publica o status "terabits/deploy" no commit (pendente → sucesso/falha).'), h('li', {}, 'Com "exigir CI", o deploy só segue se os checks do commit passarem; produção não é tocada se falharem.'), h('li', {}, 'A cada deploy o painel guarda o histórico de commits (quem fez o quê) na aba Histórico da aplicação.'), h('li', {}, 'Rollback e escala não esperam o CI.')))),
    h('div', { class: 'card', style: 'margin-top:16px' }, h('h2', {}, 'Aplicações'), g.apps.length ? h('table', {}, h('thead', {}, h('tr', {}, ['Aplicação', 'Provedor', 'Repositório', 'CI exigido', 'Último CI', 'Sucesso', 'PRs/MRs abertos', ''].map(x => h('th', {}, x)))),
      h('tbody', {}, g.apps.map(r => { const d = r.state, last = d && d.last; return h('tr', {}, h('td', {}, h('a', { href: '#/apps/' + r.app_id }, r.app)), h('td', {}, prov(r)), h('td', { class: 'mono muted' }, r.repo_url.replace(/^https?:\/\//, '').slice(0, 40)),
        h('td', {}, r.require_ci ? badge('success', 'sim') : badge('skipped', 'não')), h('td', {}, !r.is_git ? badge('skipped', 'sem CI') : !r.has_token ? badge('warning', 'sem token') : last ? [badge(last.conclusion === 'success' ? 'success' : last.conclusion === 'failure' ? 'failed' : 'running', last.conclusion || 'em execução'), ' ', last.html_url ? h('a', { href: last.html_url, target: '_blank', rel: 'noopener' }, last.name || 'run') : ''] : '—'),
        h('td', {}, d && d.success_ratio != null ? Math.round(d.success_ratio * 100) + '%' : '—'), h('td', {}, d ? d.open_pulls : '—'),
        h('td', {}, can('dev') && r.is_git && h('button', { class: 'btn sm', onclick: async () => { await act(() => api('PATCH', `/api/apps/${r.app_id}`, { require_ci: !r.require_ci }), r.require_ci ? 'CI não é mais exigido' : 'CI agora é exigido'); render(); } }, r.require_ci ? 'Não exigir CI' : 'Exigir CI'))); }))) : empty('Nenhuma aplicação.')));
  return { node };
}

// ------------------------------------------------------------------ Ansible
async function viewAnsible() {
  const o = await api('GET', '/api/ansible');
  const st = (r) => r.status === 'failed' ? 'failed' : r.check_mode && r.changed ? 'warning' : 'success';
  const node = h('div', {}, head('Ansible', 'Execuções de playbooks, servidores e desvio de configuração'),
    o.alerts.length ? h('div', { class: 'card', style: 'margin-bottom:16px' }, o.alerts.map(a => h('div', { class: 'check' }, badge(a.severity === 'critical' ? 'failed' : 'warning', a.severity === 'critical' ? 'crítico' : 'atenção'), h('div', {}, h('b', {}, a.title), h('div', { class: 'muted' }, a.detail))))) : null,
    h('div', { class: 'grid g4', style: 'margin-bottom:16px' },
      h('div', { class: 'card kpi ' + (o.last && o.last.status !== 'failed' ? 'good' : o.last ? 'bad' : '') }, h('div', { class: 'muted' }, 'Última execução'), h('div', { class: 'big' }, o.last ? (o.last.status === 'failed' ? 'falhou' : 'ok') : '—'), h('div', { class: 'hint' }, o.last ? ago(o.last.started_at) : 'nenhuma ainda')),
      h('div', { class: 'card kpi' }, h('div', { class: 'muted' }, 'Servidores vistos'), h('div', { class: 'big' }, o.hosts.length)),
      h('div', { class: 'card kpi ' + (o.unmanaged_servers.length ? 'bad' : 'good') }, h('div', { class: 'muted' }, 'Sem Ansible'), h('div', { class: 'big' }, o.unmanaged_servers.length), h('div', { class: 'hint' }, o.unmanaged_servers.join(', '))),
      h('div', { class: 'card kpi' }, h('div', { class: 'muted' }, 'Alerta se parado há'), h('div', { class: 'big' }, o.stale_days + ' d'))),
    h('div', { class: 'grid g2' },
      h('div', { class: 'card' }, h('h2', {}, 'Servidores'), o.hosts.length ? h('table', {}, h('thead', {}, h('tr', {}, ['Host', 'Ok', 'Alterados', 'Falhas', 'Quando'].map(x => h('th', {}, x)))), h('tbody', {}, o.hosts.map(x => h('tr', {}, h('td', {}, h('b', {}, x.name)), h('td', {}, x.ok), h('td', {}, x.changed), h('td', {}, x.failed ? badge('failed', x.failed) : '0'), h('td', { class: 'muted' }, ago(x.at)))))) : empty('Nenhum host reportou ainda.')),
      h('div', { class: 'card' }, h('h2', {}, 'Execuções recentes'), o.runs.length ? h('table', {}, h('thead', {}, h('tr', {}, ['', 'Playbook', 'Tarefas', 'Duração', 'Quando'].map(x => h('th', {}, x)))), h('tbody', {}, o.runs.slice(0, 12).map(r => h('tr', {}, h('td', {}, badge(st(r), r.check_mode ? 'simulação' : r.status === 'failed' ? 'falhou' : 'ok')), h('td', {}, r.playbook), h('td', { class: 'muted' }, `${r.ok} ok · ${r.changed} alt.` + (r.failed + r.unreachable ? ` · ${r.failed + r.unreachable} falhas` : '')), h('td', {}, Math.round(r.duration) + ' s'), h('td', { class: 'muted' }, ago(r.started_at)))))) : empty('Sem execuções.'))),
    h('div', { class: 'card', style: 'margin-top:16px' }, h('h2', {}, 'Como ligar'), h('pre', { class: 'log' }, 'export PANEL_URL=http://127.0.0.1:8090\nexport PANEL_TOKEN=<token de API criado em Configurações>\nmake configure PANEL_PASSWORD=...   # relata cada execução ao painel\nmake ansible-drift                   # simulação (--check): mostra desvios')));
  return { node, poll: true };
}

// ------------------------------------------------------------------ diagrama (arrastar, ligar, ramificar — estilo Argo CD / n8n)
const DK = { repo: ['Repositório', '#8E8E93', 'M6 3v12 M18 9a3 3 0 1 0 0-6 3 3 0 0 0 0 6z M6 21a3 3 0 1 0 0-6 3 3 0 0 0 0 6z M18 9a9 9 0 0 1-9 9'], app: ['Aplicação', '#0FB5A0', IC['#/apps']], db: ['Banco', '#0A84FF', IC['#/databases']], server: ['Servidor', '#BF5AF2', IC['#/servers']],
  proxy: ['Proxy', '#FF9F0A', IC['#/security']], container: ['Container', '#8E8E93', IC['#/docker']], monitoring: ['Monitoramento', '#FF453A', IC['#/monitoring']], panel: ['Painel', '#0FB5A0', IC['#/']] };
const NW = 210, NH = 64;
async function viewAudit() {
  const rows = await api('GET', '/api/audit');
  return { node: h('div', {}, head('Auditoria', 'Últimos 200 eventos'), h('div', { class: 'card' }, h('table', {}, h('thead', {}, h('tr', {}, ['Quando', 'Usuário', 'Ação', 'Alvo', 'Detalhe', 'IP'].map(x => h('th', {}, x)))),
    h('tbody', {}, rows.map(r => h('tr', {}, h('td', { class: 'muted' }, when(r.ts)), h('td', {}, r.user), h('td', {}, h('span', { class: 'mono' }, r.action)), h('td', {}, r.target), h('td', { class: 'muted' }, r.detail), h('td', { class: 'muted' }, r.ip))))))) };
}
async function viewUsers() {
  const us = await api('GET', '/api/users');
  const create = () => { const n = h('input'), e = h('input', { type: 'email', placeholder: 'opcional; confirmado automaticamente' }), p = h('input', { type: 'password' }), r = h('select', {}, ['viewer', 'dev', 'admin'].map(x => h('option', {}, x)));
    modal('Novo usuário', h('div', {}, field('Usuário', n), field('E-mail (para recuperar a senha e entrar com o Google)', e), field('Senha (10+ caracteres, maiúscula, minúscula e número; deixe vazia se informar o e-mail: a pessoa define pelo link ou entra pelo Google)', p), field('Perfil', r), h('p', { class: 'muted' }, 'viewer: só leitura · dev: publica, faz rollback, edita variáveis e bancos · admin: tudo, inclusive usuários e auditoria')),
      async () => { const x = await act(() => api('POST', '/api/users', { username: n.value, email: e.value, password: p.value, role: r.value }), 'Usuário criado'); if (!x) return false; render(); }, 'Criar'); };
  const row = (u) => {
    const roleSel = h('select', { style: 'width:auto', disabled: u.username === S.user.username, onchange: (e) => act(() => api('PATCH', '/api/users/' + u.username, { role: e.target.value }), 'Perfil alterado') },
      ['viewer', 'dev', 'admin'].map(x => h('option', { selected: x === u.role }, x)));
    const reset = h('button', { class: 'btn sm', onclick: () => { const p = h('input', { type: 'password' }); modal('Nova senha para ' + u.username, field('Senha', p), async () => { const x = await act(() => api('PATCH', '/api/users/' + u.username, { password: p.value }), 'Senha alterada; sessões encerradas'); if (!x) return false; }); } }, 'redefinir senha');
    const toggle = u.username !== S.user.username && h('button', { class: 'btn sm ' + (u.disabled ? '' : 'dan'), onclick: () => act(() => api('PATCH', '/api/users/' + u.username, { disabled: !u.disabled }), u.disabled ? 'Ativado' : 'Desativado').then(render) }, u.disabled ? 'ativar' : 'desativar');
    const more = u.username !== S.user.username && h('button', { class: 'btn sm', onclick: () => modal('Acesso de ' + u.username, h('div', { class: 'row' },
      h('button', { class: 'btn', onclick: async () => { await act(() => api('POST', `/api/users/${u.username}/sessions/revoke`), 'Sessões encerradas'); } }, 'Encerrar sessões abertas'),
      u.totp_enabled && h('button', { class: 'btn dan', onclick: async () => { if (confirm('Remover a verificação em duas etapas de ' + u.username + '? A pessoa terá de configurar de novo.') && await act(() => api('POST', `/api/users/${u.username}/2fa/reset`), '2FA redefinido')) render(); } }, 'Redefinir 2FA')), null) }, 'Acesso');
    const mail = h('button', { class: 'btn sm', onclick: () => { const e = h('input', { type: 'email', value: u.email || '' }); modal('E-mail de ' + u.username, h('div', {}, field('E-mail (deixe vazio para remover)', e), h('p', { class: 'hint' }, 'Cadastrado por você, o e-mail já vale como confirmado.')), async () => { const x = await act(() => api('PATCH', '/api/users/' + u.username, { email: e.value }), 'E-mail salvo'); if (!x) return false; render(); }); } }, 'e-mail');
    const link = h('button', { class: 'btn sm', title: 'Gera um link de uso único para a pessoa criar uma nova senha', onclick: async () => { const r = await act(() => api('POST', `/api/users/${u.username}/reset-link`)); if (!r) return; const inp = h('input', { readOnly: true, value: r.link }); modal('Link de redefinição de senha', h('div', {}, h('p', {}, 'Entregue este link a ', h('b', {}, u.username), ' por um canal seguro. Vale por ', r.expires_minutes, ' minutos e funciona uma só vez; quem tem verificação em duas etapas ainda precisa do código.'), inp, r.needs_base && h('p', { class: 'hint' }, 'Defina a URL pública em Configurações para o link sair completo.'), h('div', { class: 'row', style: 'margin-top:8px' }, h('button', { class: 'btn', onclick: () => { inp.select(); navigator.clipboard && navigator.clipboard.writeText(r.link); toast('Copiado'); } }, 'Copiar'))), null); } }, 'link de senha');
    return h('tr', {}, h('td', {}, u.username, u.email && h('div', { class: 'hint' }, u.email, ' ', u.email_verified ? '✓' : '(não confirmado)')), h('td', {}, roleSel), h('td', {}, u.disabled ? badge('failed', 'desativado') : badge('success', 'ativo'), ' ', u.totp_enabled ? badge('info', '2FA') : null, ' ', u.google ? badge('info', 'Google') : null), h('td', {}, reset, ' ', link, ' ', mail, ' ', toggle, ' ', more));
  };
  const node = h('div', {}, head('Usuários e acesso', null, h('button', { class: 'btn pri', onclick: create }, '+ Novo usuário')),
    h('div', { class: 'card' }, h('table', {}, h('thead', {}, h('tr', {}, ['Usuário', 'Perfil', 'Situação', ''].map(x => h('th', {}, x)))), h('tbody', {}, us.map(row)))));
  return { node };
}
async function viewSettings(parts) {
  const sec = (parts && parts[1]) || '';
  const st = await api('GET', '/api/settings'), f = {};
  const I = (k) => (f[k] = h('input', { value: st[k] || '', placeholder: 'http://localhost:3001', disabled: !can('admin') }));
  const old = h('input', { type: 'password' }), nw = h('input', { type: 'password' }), label = h('input', { placeholder: 'github-actions' }), out = h('pre', { class: 'log', style: 'display:none;margin-top:8px' });
  const al = await api('GET', '/api/alerts'), tf = {};
  const px = await api('GET', '/api/proxy'), nt = can('admin') ? await api('GET', '/api/notifications') : null, pf = {}, nf = {};
  // Seções em abas (#/settings/<seção>): cada pessoa acha o que procura sem rolar uma parede de cartões.
  const groups = [
    ['conta', 'Minha conta', 'Senha, aparência, sessões e tokens de API', [
      h('div', { class: 'card' }, h('h2', {}, 'Minha conta'), field('Senha atual', old), field('Nova senha', nw), h('button', { class: 'btn pri', style: 'margin-top:12px', onclick: () => act(() => api('POST', '/api/me/password', { old: old.value, new: nw.value }), 'Senha alterada') }, 'Alterar senha'),
      can('dev') && [h('h3', { style: 'margin-top:22px' }, 'Token de API (para pipelines externos)'), field('Descrição', label), h('button', { class: 'btn', style: 'margin-top:10px', onclick: async () => { const r = await act(() => api('POST', '/api/tokens', { label: label.value || 'api' })); if (r) { out.style.display = 'block'; out.textContent = r.token + '\n\n(guarde agora: não será mostrado de novo; vale 90 dias)'; } } }, 'Gerar token'), out]),
      h('div', { class: 'card' }, h('h2', {}, 'Aparência'), h('p', { class: 'muted' }, 'Auto segue o tema do seu sistema. A escolha vale só para este navegador.'), themeSeg(), liteSwitch()),
      EXTRA.accountCard()]],
    ['plataforma', 'Plataforma', 'Integrações, domínios e HTTPS, alertas, avisos e imagens base', [
      h('div', { class: 'card' }, h('h2', {}, 'Integrações'), field('URL do Grafana', I('grafana_url')), field('URL do Prometheus', I('prometheus_url')),
      h('div', { class: 'row', style: 'margin-top:12px' }, can('admin') && h('button', { class: 'btn pri', onclick: async () => { const b = { grafana_url: f.grafana_url.value, prometheus_url: f.prometheus_url.value }; if (await act(() => api('PUT', '/api/settings', b), 'Salvo')) S.settings = await api('GET', '/api/settings'); } }, 'Salvar')),
      h('h3', { style: 'margin-top:20px' }, 'Motor de containers'), h('div', { class: 'row' }, badge(st.engine.ok ? 'success' : 'failed', st.engine.ok ? 'Docker ' + st.engine.version : 'Docker indisponível'))),
      h('div', { class: 'card' }, h('h2', {}, 'Domínios e HTTPS'), h('p', { class: 'muted' }, 'Um proxy Caddy gerenciado publica cada aplicação no seu domínio, com certificado HTTPS automático (Let\'s Encrypt) e balanceamento entre as réplicas. Domínios .localhost usam um certificado local, para testar.'),
      h('div', { class: 'row' }, badge(px.enabled ? (px.running ? 'success' : 'failed') : 'skipped', px.enabled ? (px.running ? 'proxy ativo' : 'proxy parado') : 'desativado')),
      h('div', { class: 'form', style: 'margin-top:10px' }, field('Porta HTTP', pf.http = h('input', { type: 'number', value: px.http_port, disabled: !can('admin') })), field('Porta HTTPS', pf.https = h('input', { type: 'number', value: px.https_port, disabled: !can('admin') })),
        field('E-mail para o certificado', pf.email = h('input', { value: px.email, placeholder: 'ti@empresa.com.br', disabled: !can('admin') }))),
      px.domains.length ? h('table', { style: 'margin-top:10px' }, h('tbody', {}, px.domains.map(d => h('tr', {}, h('td', {}, d.app), h('td', { class: 'mono' }, d.domain), h('td', {}, d.internal ? 'certificado local' : 'Let\'s Encrypt'))))) : h('p', { class: 'muted' }, 'Nenhuma aplicação com domínio. Defina em Aplicação → Configuração.'),
      can('admin') && h('div', { class: 'row', style: 'margin-top:12px' }, h('button', { class: 'btn pri', onclick: async () => { if (await act(() => api('PUT', '/api/proxy', { enabled: true, http_port: Number(pf.http.value), https_port: Number(pf.https.value), email: pf.email.value }), 'Proxy ativado')) render(); } }, px.enabled ? 'Salvar e recarregar' : 'Ativar proxy'),
        px.enabled && h('button', { class: 'btn', onclick: async () => { if (await act(() => api('PUT', '/api/proxy', { enabled: false }), 'Proxy desativado')) render(); } }, 'Desativar'))),
      h('div', { class: 'card' }, h('h2', {}, 'Limites dos alertas'), h('p', { class: 'muted' }, 'O painel avisa (tela de monitoramento e notificações) quando o servidor passa destes limites por 3 coletas seguidas.'),
      h('div', { class: 'form' }, field('CPU (%)', tf.alert_cpu = h('input', { type: 'number', value: al.thresholds.alert_cpu, disabled: !can('admin') })), field('Memória (%)', tf.alert_mem = h('input', { type: 'number', value: al.thresholds.alert_mem, disabled: !can('admin') })), field('Disco (%)', tf.alert_disk = h('input', { type: 'number', value: al.thresholds.alert_disk, disabled: !can('admin') }))),
      can('admin') && h('button', { class: 'btn pri', style: 'margin-top:12px', onclick: () => act(() => api('PUT', '/api/alerts/thresholds', Object.fromEntries(Object.entries(tf).map(([k, e]) => [k, Number(e.value)]))), 'Limites salvos') }, 'Salvar limites')),
      nt && EXTRA.notifyCard(nt, nf),
      can('admin') && EXTRA.dockerHubCard && EXTRA.dockerHubCard()]],
    ['seguranca', 'Segurança e acesso', 'Login, política de segurança e terminal web', [
      EXTRA.loginCard && EXTRA.loginCard(),
      can('admin') && EXTRA.policyCard(),
      can('admin') && EXTRA.terminalCard()]],
    ['marca', 'Marca e IA', 'Nome, logo, cores e assistente de IA', [
      can('admin') && EXTRA.brandCard(),
      can('admin') && EXTRA.aiCard()]],
  ].filter(g => g[3].some(Boolean));
  const cur = groups.find(g => g[0] === sec) || groups[0];
  const node = h('div', {}, head('Configurações', cur[2]),
    h('nav', { class: 'tabs', 'aria-label': 'Seções das configurações' }, groups.map(g => h('a', { href: '#/settings/' + g[0], class: g === cur ? 'on' : '' }, g[1]))),
    h('div', { class: 'grid g2 settings' }, cur[3]));
  return { node };
}

window.TB = { keep, authHeaders, startSession, viewAnsibleOverview: viewAnsible, brandEl, boot, renderLogin, logout, h, svg, api, act, toast, badge, field, modal, head, can, go, render, when, ago, dur, bytes, download, saveJson, empty, S, icon, IC, LABEL, DK, NW, NH, sha7, chain, flow, EXTRA };
boot();
})();
