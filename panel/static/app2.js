/* Terabits Panel — telas da fase 5/6: diagrama novo, infraestrutura (OpenTofu), cron/workers, estratégia de deploy, previews, templates, clientes, IA e ações por link. */
(function () {
'use strict';
const { h, svg, api, act, toast, badge, field, modal, head, can, go, render, when, ago, dur, bytes, download, saveJson, empty, S, icon, IC, DK, NW, NH, sha7, EXTRA } = window.TB;
const kv = (obj) => h('div', { class: 'kv' }, Object.entries(obj).flatMap(([k, v]) => [h('div', {}, k), h('div', {}, v == null || v === '' ? '—' : v)]));
const btn = (label, fn, cls) => { const b = h('button', { class: 'btn ' + (cls || '') }, label); b.onclick = async () => { if (b.disabled) return; b.disabled = true; const old = b.textContent; b.textContent = '…'; try { await fn(); } finally { b.disabled = false; b.textContent = old; } }; return b; };
const sel = (opts, val, dis) => h('select', { disabled: !!dis }, opts.map(([v, l]) => h('option', { value: v, selected: String(v) === String(val) }, l)));
const chk = (label, on, dis) => { const i = h('input', { type: 'checkbox', checked: !!on, style: 'width:auto', disabled: !!dis }); return [h('label', { class: 'row', style: 'margin:0;color:inherit' }, i, label), i]; };
const add = (el, ...kids) => { kids.flat(9).forEach(c => c != null && c !== false && el.append(c.nodeType ? c : document.createTextNode(String(c)))); return el; };
const fill = (el, ...kids) => { el.replaceChildren(); return add(el, ...kids); };
const money = (v) => 'R$ ' + (Number(v) || 0).toLocaleString('pt-BR', { minimumFractionDigits: 2, maximumFractionDigits: 2 });

// ================================================================== DIAGRAMA
const TYPE_LABEL = { web: 'Web', worker: 'Worker', cron: 'Cron' };
DK.infra = ['Infraestrutura', '#5E5CE6', IC['#/infra']];
const EC = { deploy: '#8E8E93', http: '#FF9F0A', data: '#0A84FF', runs: '#BF5AF2', metrics: '#FF453A', preview: '#30D158', provision: '#5E5CE6' };
const EDGE_HELP = { deploy: 'Pipeline: o código do repositório vira a aplicação', http: 'Domínio publicado no proxy HTTPS', data: 'A aplicação usa este banco (variável de ambiente injetada)', runs: 'A aplicação executa neste servidor', metrics: 'O Prometheus coleta métricas do painel', preview: 'Ambiente temporário criado a partir de um Pull Request', provision: 'Servidor criado pelo OpenTofu/Terraform' };
const FILTERS = [['app', 'Aplicações'], ['db', 'Bancos'], ['server', 'Servidores'], ['infra', 'Infraestrutura'], ['repo', 'Repositórios'], ['ext', 'Containers externos']];

async function viewDiagram() {
  const g = await api('GET', '/api/diagram');
  const store = (k, d) => { try { return JSON.parse(sessionStorage.getItem(k)) ?? d; } catch { return d; } };
  const hadView = !!sessionStorage.getItem('tb_dgview'), view = store('tb_dgview', { x: 20, y: 20, k: 1 });
  const off = new Set(store('tb_dgoff', ['ext'])); let query = '', selected = sessionStorage.getItem('tb_dgsel');
  const all = g.nodes, byAll = Object.fromEntries(all.map(n => [n.id, n]));
  const isOn = (n) => !off.has(n.external ? 'ext' : n.kind) && (!query || (n.label + ' ' + n.sub).toLowerCase().includes(query));
  const nodes = all.filter(isOn), byId = Object.fromEntries(nodes.map(n => [n.id, n])), edges = g.edges.filter(e => byId[e.from] && byId[e.to]);
  const COL = { infra: 0, repo: 1, proxy: 2, app: 3, db: 4, server: 5, container: 6, monitoring: 6, panel: 6 }, rows = {};
  const used = [...new Set(all.filter(n => n.x == null).map(n => COL[n.kind] ?? 3))].sort((a, b) => a - b);
  all.forEach(n => { if (n.x == null) { const c = COL[n.kind] ?? 3; rows[c] = rows[c] || 0; n.x = used.indexOf(c) * 270; n.y = rows[c]++ * 90; } });
  const wrap = h('div', { class: 'dg', tabindex: 0 }), stage = h('div', { class: 'dg-stage' }), svgE = svg('svg', { class: 'dg-edges' });
  svgE.append(svg('defs', {}, svg('marker', { id: 'arr', viewBox: '0 0 10 10', refX: 9, refY: 5, markerWidth: 7, markerHeight: 7, orient: 'auto-start-reverse' }, svg('path', { d: 'M0 0L10 5L0 10z', fill: 'currentColor' }))));
  stage.append(svgE); wrap.append(stage);
  const dirty = new Set(); let saveT = null;
  const persist = () => { clearTimeout(saveT); saveT = setTimeout(async () => { if (!can('dev') || !dirty.size) return; const body = {}; dirty.forEach(id => body[id] = { x: byAll[id].x, y: byAll[id].y }); dirty.clear(); await api('PUT', '/api/diagram', { positions: body }).catch(() => {}); }, 500); };
  const apply = () => { stage.style.transform = `translate(${view.x}px,${view.y}px) scale(${view.k})`; sessionStorage.setItem('tb_dgview', JSON.stringify(view)); };
  const path = (a, b) => { const x1 = a.x + NW, y1 = a.y + NH / 2, x2 = b.x, y2 = b.y + NH / 2, dx = Math.max(50, Math.abs(x2 - x1) / 2); return `M${x1} ${y1} C${x1 + dx} ${y1},${x2 - dx} ${y2},${x2} ${y2}`; };
  const edgeEls = [], nodeEls = {};
  const drawEdges = () => edgeEls.forEach(e => { const a = byId[e.e.from], b = byId[e.e.to]; e.p.setAttribute('d', path(a, b)); e.t.setAttribute('x', (a.x + NW + b.x) / 2); e.t.setAttribute('y', (a.y + b.y + NH) / 2 - 6); });
  const insp = h('aside', { class: 'dg-insp' });

  // ligações: clique explica o que a linha significa; as de banco podem ser removidas
  edges.forEach(e => {
    const p = svg('path', { class: 'dg-edge ' + e.kind + (e.removable ? ' rem' : ''), fill: 'none', 'marker-end': 'url(#arr)', style: `color:${EC[e.kind] || '#8E8E93'}` }), t = svg('text', { class: 'dg-elabel', 'text-anchor': 'middle' }); t.textContent = e.label;
    const tip = svg('title', {}); tip.textContent = (EDGE_HELP[e.kind] || '') + (e.removable ? ' — clique para desvincular' : ''); p.append(tip);
    p.onclick = async () => { if (!e.removable) return toast(EDGE_HELP[e.kind] || 'Ligação automática'); if (!can('dev')) return toast('Sem permissão', true); const [a, d] = [e.from.split(':')[1], e.to.split(':')[1]];
      if (confirm(`Desvincular o banco ${byId[e.to].label} de ${byId[e.from].label}? A aplicação perde a variável de conexão no próximo deploy.`) && await act(() => api('DELETE', `/api/apps/${a}/databases/${d}`), 'Desvinculado')) render(); };
    svgE.append(p, t); edgeEls.push({ e, p, t });
  });

  // ---------- inspetor
  const highlight = (id) => { selected = id; if (id) sessionStorage.setItem('tb_dgsel', id); else sessionStorage.removeItem('tb_dgsel'); wrap.classList.toggle('has-sel', !!id);
    const near = new Set(id ? [id, ...(byAll[id]?.links || []).map(l => l.id)] : []);
    Object.entries(nodeEls).forEach(([k, el]) => { el.classList.toggle('sel', k === id); el.classList.toggle('dim', !!id && !near.has(k)); });
    edgeEls.forEach(x => { const on = !id || x.e.from === id || x.e.to === id; x.p.style.opacity = on ? '' : '.15'; x.t.style.opacity = on ? '' : '.15'; }); };
  const integ = (n) => { const I = Object.fromEntries((g.integrations || []).map(i => [i.id, i])), out = [];
    if (n.kind === 'app' && !n.preview) { const c = n.cfg || {};
      out.push([true, 'Repositório', 'branch ' + (n.detail.Branch || '')]);
      out.push([I.github?.ok, 'GitHub (CI, status, previews)', I.github?.ok ? 'token configurado' : 'sem token — configure em GitHub']);
      out.push([n.last ? n.last.status === 'success' : null, 'Pipeline', n.last ? `#${n.last.id} ${n.last.status} (${n.last.sha})` : 'nunca executou — clique em Deploy']);
      if (c.kind === 'web') out.push([c.domain ? !!I.proxy?.ok : null, 'Domínio e HTTPS', c.domain || 'sem domínio (acesso só pela porta local)']);
      out.push([I.monitoring?.ok, 'Monitoramento', I.monitoring?.detail || '']);
      out.push([I.notify?.ok, 'Notificações', I.notify?.detail || '']);
      out.push([(n.links || []).some(l => l.kind === 'data') ? true : null, 'Banco de dados', (n.links || []).filter(l => l.kind === 'data').map(l => l.label).join(', ') || 'nenhum vinculado']); }
    else if (n.kind === 'db') out.push([n.status === 'ok', 'Container do banco', n.status === 'ok' ? 'em execução' : 'parado'], [I.monitoring?.ok, 'Monitoramento', I.monitoring?.detail || ''], [n.detail['Último backup'] !== 'nunca', 'Backup', n.detail['Último backup']]);
    else if (n.kind === 'infra') out.push([!!I.infra?.ok, 'OpenTofu/Terraform', I.infra?.detail || '']);
    return out; };
  const actions = (n) => { const A = []; const L = (t, hh, cls) => A.push(h('a', { class: 'btn sm ' + (cls || ''), href: hh }, t)); const P = (t, path_, body, msg, cls) => A.push(btn(t, async () => { if (await act(() => api('POST', path_, body), msg)) render(); }, 'sm ' + (cls || '')));
    if (n.kind === 'app') { if (can('dev') && n.app_type !== 'cron') { P('Deploy agora', `/api/apps/${n.ref}/deploy`, undefined, 'Pipeline iniciado', 'pri'); if (n.last) P('Reiniciar', `/api/apps/${n.ref}/restart`, undefined, 'Reiniciado'); }
      if (can('dev') && n.app_type === 'cron') P('Executar agora', `/api/apps/${n.ref}/jobs/run`, undefined, 'Execução iniciada');
      L('Pipelines', `#/apps/${n.ref}/pipelines`); L('Versões e rollback', `#/apps/${n.ref}/versions`); L('Logs', `#/apps/${n.ref}/logs`); L('Configuração completa', `#/apps/${n.ref}/config`); if (n.app_type === 'web') L('Previews', `#/apps/${n.ref}/previews`); }
    else if (n.kind === 'db') { L('Abrir bancos', '#/databases'); if (can('dev')) { P('Backup agora', `/api/databases/${n.ref}/backup`, undefined, 'Backup criado'); P('Reiniciar', `/api/databases/${n.ref}/action`, { action: 'restart' }, 'Reiniciado'); } }
    else if (n.kind === 'repo') L('Configurar origem e pipeline', `#/apps/${n.ref}/flow`);
    else if (n.kind === 'server') L('Gerenciar servidores', '#/servers');
    else if (n.kind === 'infra') L('Abrir infraestrutura', `#/infra/${n.ref}`);
    else if (n.kind === 'container') { L('Containers', '#/docker'); if (can('dev')) { const name = n.id.slice(4), a2 = (a) => `/api/docker/${encodeURIComponent(name)}/action`; P(n.status === 'paused' ? 'Retomar' : 'Pausar', a2(), { action: n.status === 'paused' ? 'unpause' : 'pause' }, 'Ok'); P('Parar', a2(), { action: 'stop' }, 'Parado', 'dan'); } }
    else if (n.kind === 'monitoring') { L('Monitoramento', '#/monitoring'); L('Verificações', '#/checks'); } else if (n.kind === 'proxy') L('Domínios e HTTPS', '#/settings/plataforma');
    return A; };
  const quick = (n) => { if (n.kind !== 'app' || n.preview || !can('dev')) return null; const c = n.cfg || {}, f = {};
    const rows = [];
    if (c.kind === 'web') { rows.push(field('Domínio', f.domain = h('input', { value: c.domain || '', placeholder: 'app.empresa.com.br' })), field('Porta do container', f.container_port = h('input', { type: 'number', value: c.container_port })), field('Health check', f.health_path = h('input', { value: c.health_path })),
      field('Estratégia de deploy', f.strategy = sel([['rolling', 'Rolling (padrão)'], ['canary', 'Canário (troca gradual)'], ['bluegreen', 'Blue-green']], c.strategy))); }
    else if (c.kind === 'cron') rows.push(field('Agenda (cron)', f.schedule = h('input', { value: c.schedule || '', class: 'mono' })));
    const [al, ai] = chk('Deploy automático a cada commit', c.auto_deploy);
    return h('div', { class: 'dg-sec' }, h('h4', {}, 'Configuração rápida'), h('div', { class: 'form one' }, ...rows), al,
      btn('Salvar', async () => { const b = { auto_deploy: ai.checked }; for (const [k, e] of Object.entries(f)) b[k] = k === 'container_port' ? Number(e.value) : e.value; if (await act(() => api('PATCH', `/api/apps/${n.ref}`, b), 'Salvo — vale no próximo deploy')) render(); }, 'pri sm'));
  };
  const showInsp = (n) => {
    highlight(n.id); insp.classList.add('open');
    const [kl, color, d] = DK[n.kind] || DK.container, ints = integ(n);
    const statusTxt = { ok: 'saudável', bad: 'com problema', running: 'executando', paused: 'pausado', new: 'ainda não publicada' }[n.status] || n.status;
    fill(insp, 
      h('div', { class: 'dg-ih', style: `--c:${color}` }, h('div', { class: 'dg-ic' }, svg('svg', { viewBox: '0 0 24 24', width: 20, height: 20, fill: 'none', stroke: 'currentColor', 'stroke-width': 1.8, 'stroke-linecap': 'round', 'stroke-linejoin': 'round' }, svg('path', { d }))),
        h('div', { class: 'grow' }, h('b', {}, n.label), h('div', { class: 'muted' }, kl + (n.app_type ? ' · ' + TYPE_LABEL[n.app_type] : '') + (n.preview ? ' · preview' : ''))), h('button', { class: 'btn sm', 'aria-label': 'Fechar', onclick: () => { highlight(null); insp.classList.remove('open'); } }, '✕')),
      h('div', { class: 'row', style: 'margin:4px 0 10px' }, h('span', { class: 'dot ' + (n.status === 'ok' ? 'ok' : n.status === 'running' ? 'run' : n.status === 'bad' ? 'bad' : '') }), statusTxt, h('span', { class: 'muted' }, ' · ' + n.sub)),
      n.detail && h('div', { class: 'dg-sec' }, h('h4', {}, 'Detalhes'), kv(n.detail)),
      ints.length ? h('div', { class: 'dg-sec' }, h('h4', {}, 'Integrações'), h('ul', { class: 'dg-int' }, ints.map(([ok, t, dd]) => h('li', {}, h('i', { class: ok === true ? 'y' : ok === false ? 'n' : 'u' }, ok === true ? '✔' : ok === false ? '✘' : '○'), h('div', {}, h('b', {}, t), h('div', { class: 'muted' }, dd || ''))))), h('div', { class: 'muted', style: 'font-size:11px' }, '✔ integrado e funcionando · ✘ com problema · ○ não configurado')) : null,
      quick(n),
      h('div', { class: 'dg-sec' }, h('h4', {}, 'Ações'), h('div', { class: 'row', style: 'flex-wrap:wrap' }, ...actions(n))),
      (n.links || []).length ? h('div', { class: 'dg-sec' }, h('h4', {}, 'Ligado a'), h('ul', { class: 'dg-links' }, n.links.map(l => h('li', {}, h('a', { href: '#', onclick: (e) => { e.preventDefault(); const t = byAll[l.id]; if (t && byId[l.id]) { center(t); showInsp(t); } else toast('Bloco oculto pelos filtros'); } }, l.label), h('span', { class: 'muted' }, ` · ${l.dir === 'out' ? '→' : '←'} ${l.text || l.kind}`))))) : null);
  };
  const center = (n) => { const r = wrap.getBoundingClientRect(); view.x = r.width / 2 - (n.x + NW / 2) * view.k - (window.innerWidth > 900 ? 150 : 0); view.y = r.height / 2 - (n.y + NH / 2) * view.k; apply(); };

  // ---------- blocos
  let link = null;
  nodes.forEach(n => { const [kl, color, d] = DK[n.kind] || DK.container;
    const el = h('div', { class: 'dg-node st-' + n.status + (n.preview ? ' prev' : ''), 'data-id': n.id, title: `${n.label} — ${kl}. Clique para ver detalhes e configurar.`, style: `left:${n.x}px;top:${n.y}px;width:${NW}px;height:${NH}px;--c:${color}` },
      h('div', { class: 'dg-ic' }, svg('svg', { viewBox: '0 0 24 24', width: 20, height: 20, fill: 'none', stroke: 'currentColor', 'stroke-width': 1.8, 'stroke-linecap': 'round', 'stroke-linejoin': 'round' }, svg('path', { d }))),
      h('div', { class: 'dg-t' }, h('div', { class: 'dg-n' }, n.label), h('div', { class: 'dg-s' }, n.sub)), n.app_type && n.app_type !== 'web' && h('span', { class: 'dg-tag' }, TYPE_LABEL[n.app_type]), h('span', { class: 'dg-dot' }),
      n.kind === 'app' && n.app_type === 'web' && can('dev') && h('span', { class: 'dg-port out', title: 'Arraste até um banco para vincular' }), n.kind === 'db' && h('span', { class: 'dg-port in' }));
    nodeEls[n.id] = el; stage.append(el);
    el.addEventListener('pointerdown', (ev) => {
      if (ev.target.classList.contains('dg-port')) { if (!ev.target.classList.contains('out')) return; ev.stopPropagation(); ev.preventDefault(); const tmp = svg('path', { class: 'dg-edge data tmp', fill: 'none', style: 'color:#0A84FF' }); svgE.append(tmp); link = { from: n, tmp };
        const mv = (e) => { const r = stage.getBoundingClientRect(), x = (e.clientX - r.left) / view.k, y = (e.clientY - r.top) / view.k; tmp.setAttribute('d', path(n, { x, y: y - NH / 2 })); wrap.querySelectorAll('.dg-node').forEach(x2 => x2.classList.toggle('drop', x2.dataset.id.startsWith('db:') && x2.matches(':hover'))); };
        const up = async (e) => { window.removeEventListener('pointermove', mv); window.removeEventListener('pointerup', up); tmp.remove(); wrap.querySelectorAll('.drop').forEach(x2 => x2.classList.remove('drop')); const t = document.elementsFromPoint(e.clientX, e.clientY).find(x2 => x2.classList && x2.classList.contains('dg-node') && x2.dataset.id.startsWith('db:'));
          if (t) { const db = byId[t.dataset.id]; if (edges.find(x2 => x2.from === n.id && x2.to === db.id)) return toast('Já vinculado'); if (await act(() => api('POST', `/api/apps/${n.ref}/databases`, { database_id: db.ref }), `${n.label} → ${db.label} vinculado. Faça um deploy para aplicar.`)) render(); } link = null; };
        window.addEventListener('pointermove', mv); window.addEventListener('pointerup', up); return; }
      ev.stopPropagation(); const sx = ev.clientX, sy = ev.clientY, ox = n.x, oy = n.y; let moved = false; el.setPointerCapture(ev.pointerId);
      const mv = (e) => { const dx = (e.clientX - sx) / view.k, dy = (e.clientY - sy) / view.k; if (Math.abs(dx) + Math.abs(dy) > 4) { moved = true; el.classList.add('drag'); } if (!moved || !can('dev')) return; n.x = Math.round(ox + dx); n.y = Math.round(oy + dy); el.style.left = n.x + 'px'; el.style.top = n.y + 'px'; drawEdges(); };
      const up = () => { el.removeEventListener('pointermove', mv); el.removeEventListener('pointerup', up); el.classList.remove('drag'); if (moved && can('dev')) { dirty.add(n.id); persist(); } else if (!moved) showInsp(n); };
      el.addEventListener('pointermove', mv); el.addEventListener('pointerup', up); });
  });

  // ---------- quadro: mover, zoom, ajustar
  wrap.addEventListener('pointerdown', (ev) => { if (ev.target !== wrap && ev.target !== stage && ev.target.tagName !== 'svg') return; const sx = ev.clientX, sy = ev.clientY, ox = view.x, oy = view.y, mv0 = { m: false }; wrap.classList.add('pan');
    const mv = (e) => { if (Math.abs(e.clientX - sx) + Math.abs(e.clientY - sy) > 3) mv0.m = true; view.x = ox + e.clientX - sx; view.y = oy + e.clientY - sy; apply(); };
    const up = () => { window.removeEventListener('pointermove', mv); window.removeEventListener('pointerup', up); wrap.classList.remove('pan'); if (!mv0.m) { highlight(null); insp.classList.remove('open'); showEmpty(); } }; window.addEventListener('pointermove', mv); window.addEventListener('pointerup', up); });
  const zoom = (f, cx, cy) => { const k = Math.min(2, Math.max(.3, view.k * f)), r = wrap.getBoundingClientRect(); cx = cx ?? r.width / 2; cy = cy ?? r.height / 2; view.x = cx - (cx - view.x) * k / view.k; view.y = cy - (cy - view.y) * k / view.k; view.k = k; apply(); };
  wrap.addEventListener('wheel', (e) => { e.preventDefault(); const r = wrap.getBoundingClientRect(); zoom(e.deltaY < 0 ? 1.1 : 1 / 1.1, e.clientX - r.left, e.clientY - r.top); }, { passive: false });
  const fit = () => { if (!nodes.length) return; const xs = nodes.map(n => n.x), ys = nodes.map(n => n.y), minx = Math.min(...xs), maxx = Math.max(...xs) + NW, miny = Math.min(...ys), maxy = Math.max(...ys) + NH, r = wrap.getBoundingClientRect(); const k = Math.min(1.2, Math.max(.3, Math.min((r.width - 40) / (maxx - minx), (r.height - 130) / (maxy - miny)))); view.k = k; view.x = 20 - minx * k + (r.width - 40 - (maxx - minx) * k) / 2; view.y = 70 - miny * k + Math.max(0, (r.height - 110 - (maxy - miny) * k) / 2); apply(); };
  wrap.addEventListener('keydown', (e) => { if (e.key === 'Escape') { highlight(null); insp.classList.remove('open'); showEmpty(); } if (e.key === '+') zoom(1.2); if (e.key === '-') zoom(1 / 1.2); if (e.key === '0') fit(); });

  // ---------- barra de ferramentas (rotulada) e legenda
  const setOff = (k, v) => { v ? off.delete(k) : off.add(k); sessionStorage.setItem('tb_dgoff', JSON.stringify([...off])); render(); };
  const search = h('input', { type: 'search', placeholder: 'Buscar bloco…', 'aria-label': 'Buscar bloco', value: '', style: 'width:150px;padding:5px 10px' });
  search.oninput = () => { const q = search.value.trim().toLowerCase(); Object.entries(nodeEls).forEach(([id, el]) => { const n = byId[id]; el.classList.toggle('dim', !!q && !(n.label + ' ' + n.sub).toLowerCase().includes(q)); }); };
  const bar = h('div', { class: 'dg-bar' }, h('button', { class: 'btn sm', title: 'Aproximar', onclick: () => zoom(1.2) }, '＋'), h('button', { class: 'btn sm', title: 'Afastar', onclick: () => zoom(1 / 1.2) }, '－'), h('button', { class: 'btn sm', onclick: fit }, '⤢ Ajustar à tela'),
    can('dev') && h('button', { class: 'btn sm', title: 'Volta os blocos para a organização automática', onclick: async () => { if (await act(() => api('DELETE', '/api/diagram'), 'Reorganizado')) { sessionStorage.removeItem('tb_dgview'); render(); } } }, '↺ Reorganizar'), search,
    h('details', { class: 'dg-filt' }, h('summary', { class: 'btn sm' }, 'Filtros'), h('div', { class: 'dg-fm' }, FILTERS.map(([k, l]) => { const i = h('input', { type: 'checkbox', checked: !off.has(k), style: 'width:auto', onchange: (e) => setOff(k, e.target.checked) }); return h('label', { class: 'row', style: 'margin:0;color:inherit' }, i, l); }))));
  const legend = h('div', { class: 'dg-legend' }, Object.entries({ deploy: 'pipeline', http: 'domínio', data: 'banco', runs: 'executa em', preview: 'preview de PR', provision: 'provisionado' }).map(([k, t]) => h('span', {}, h('i', { style: `background:${EC[k]}` }), t)));
  const strip = h('div', { class: 'dg-strip' }, (g.integrations || []).map(i => h('a', { href: i.link, class: 'dg-chip ' + (i.ok ? 'ok' : 'off'), title: i.detail }, h('i', {}), i.label, h('small', {}, i.detail))));
  const showEmpty = () => fill(insp, h('div', { class: 'dg-empty' }, h('h3', {}, 'Clique em um bloco'), h('p', { class: 'muted' }, 'O painel lateral mostra o estado real, as integrações (✔ funcionando · ✘ com problema · ○ não configurado), a configuração rápida e as ações.'),
    h('ul', { class: 'muted' }, h('li', {}, 'Arraste um bloco para reorganizar (a posição é salva).'), h('li', {}, 'Em aplicações web, puxe a bolinha da direita até um banco para vincular.'), h('li', {}, 'Clique numa linha para ver o que ela significa.'), h('li', {}, 'Roda do mouse dá zoom; arraste o fundo para mover.'))));
  showEmpty();
  const node = h('div', {}, head('Diagrama da plataforma', 'Componentes em execução e como se ligam. Clique em um bloco para ver detalhes e ações.'), strip,
    h('div', { class: 'dg-layout' }, h('div', { class: 'dg-wrap' }, wrap, bar, legend), insp));
  drawEdges(); apply(); if (!hadView) setTimeout(fit, 0);
  if (selected && byId[selected]) setTimeout(() => showInsp(byId[selected]), 0);
  return { node, poll: false };
}
EXTRA.views.diagram = viewDiagram;

// ================================================================== INFRAESTRUTURA (OpenTofu / Terraform)
const ACT = { create: ['criar', 'success'], update: ['alterar', 'warning'], delete: ['destruir', 'failed'], replace: ['recriar', 'failed'] };
const strVal = (v) => v == null || v === '' ? '' : typeof v === 'object' ? JSON.stringify(v) : String(v);

async function viewInfra(parts) {
  if (parts[1]) return viewInfraWs(Number(parts[1]));
  const d = await api('GET', '/api/infra'), st = d.status;
  const create = (path, copy) => { const name = h('input', { placeholder: 'lab-aws', value: '' }), vf = h('input', { placeholder: 'envs/floci.tfvars (opcional)' });
    modal(copy ? 'Copiar e editar' : 'Usar esta pasta', h('div', {}, h('p', { class: 'muted' }, copy ? 'Cria uma cópia em data/infra-workspaces para você editar sem mexer no repositório.' : 'O código será usado onde está. O estado do OpenTofu fica em data/infra (fora do repositório).'), field('Nome do workspace (minúsculas, números e hífen)', name), field('Arquivo de variáveis padrão', vf)),
      async () => { const r = await act(() => api('POST', '/api/infra', copy ? { name: name.value, copy_from: path, var_file: vf.value } : { name: name.value, path, var_file: vf.value }), 'Workspace criado'); if (!r) return false; go('#/infra/' + r.id); }, 'Criar'); };
  const bin = h('div', { class: 'card ' + (st.ready ? '' : 'warnbox'), style: 'margin-bottom:14px' }, h('div', { class: 'row' }, badge(st.ready ? 'success' : 'failed', st.ready ? 'OpenTofu/Terraform pronto' : 'não instalado'), st.version && h('span', { class: 'muted' }, st.version), h('span', { class: 'muted' }, st.binary || '')),
    !st.ready && h('p', {}, st.hint, ' Sem o programa instalado você ainda pode cadastrar workspaces e preencher variáveis; só não consegue executar.'));
  const list = d.workspaces.length ? h('div', { class: 'grid g3' }, d.workspaces.map(w => w.error ? h('div', { class: 'card badbox' }, w.error) : h('a', { href: '#/infra/' + w.id, class: 'card hov' }, h('h2', {}, w.name), h('div', { class: 'muted mono' }, w.path.replace(/^.*\/(infra\/)/, '$1')),
    h('div', { class: 'row', style: 'margin-top:10px' }, w.last_run ? [badge(w.last_run.status), h('span', { class: 'muted' }, w.last_run.action + ' · ' + ago(w.last_run.started_at))] : badge('pending', 'nunca executado'), w.plan_ready && badge('warning', w.plan_ready.changes + ' mudança(s) aguardando')), h('div', { class: 'muted', style: 'margin-top:6px' }, `${w.variables.length} variáveis · ${w.resources_declared.length} recursos no código`))))
    : empty('Nenhum workspace ainda. Escolha uma pasta de código abaixo.');
  const avail = h('div', { class: 'card', style: 'margin-top:16px' }, h('h2', {}, 'Código de infraestrutura encontrado'), h('p', { class: 'muted' }, 'Pastas com arquivos .tf em infra/ do projeto. O laboratório (emulador Floci) não tem custo; para a AWS real preencha as variáveis e use as credenciais do ambiente.'),
    d.available.length ? h('table', {}, h('thead', {}, h('tr', {}, ['Pasta', 'Arquivos', ''].map(x => h('th', {}, x)))), h('tbody', {}, d.available.map(a => h('tr', {}, h('td', { class: 'mono' }, a.label), h('td', { class: 'muted' }, a.files.join(', ')), h('td', {}, a.registered ? badge('success', 'em uso') : can('admin') && [h('button', { class: 'btn sm', onclick: () => create(a.path, false) }, 'Usar'), ' ', h('button', { class: 'btn sm', onclick: () => create(a.path, true) }, 'Copiar e editar')]))))) : empty('Nenhuma pasta com .tf em infra/.'));
  return { node: h('div', {}, head('Infraestrutura como código', 'Workspaces OpenTofu/Terraform: variáveis, plano revisado e aplicação'), bin, list, avail), poll: d.workspaces.some(w => w.busy) };
}

async function viewInfraWs(id) {
  const [w, runs, outs] = await Promise.all([api('GET', '/api/infra/' + id), api('GET', `/api/infra/${id}/runs`), api('GET', `/api/infra/${id}/resources`).catch(() => ({ resources: [] }))]);
  const st = (await api('GET', '/api/infra')).status; let outputs = null;
  const vf = {}, missing = w.variables.filter(v => v.required && !v.set);
  const control = (v) => { const val = v.secret ? '' : strVal(v.value), ph = v.value_hint || (v.default != null ? 'padrão: ' + v.default : v.required ? 'obrigatória' : '');
    if (v.type === 'bool') return vf[v.name] = sel([['', v.default ? 'padrão (' + v.default + ')' : '— escolha —'], ['true', 'verdadeiro'], ['false', 'falso']], val, !can('admin'));
    if (/^(list|set|map|object|tuple)/.test(v.type)) return vf[v.name] = h('textarea', { rows: 2, class: 'mono', placeholder: ph || '{ }', disabled: !can('admin') }, val);
    return vf[v.name] = h('input', { type: v.secret ? 'password' : v.type === 'number' ? 'number' : 'text', value: val, placeholder: ph, disabled: !can('admin'), autocomplete: 'off' }); };
  const saveVars = async () => { const values = {}; for (const v of w.variables) { const e = vf[v.name]; if (!e) continue; if (v.secret && !e.value) continue; values[v.name] = e.value; } const body = { values }; if (vfile) body.var_file = vfile.value; return act(() => api('PUT', `/api/infra/${id}/vars`, body), 'Variáveis salvas'); };
  const vfile = sel([['', '(nenhum)'], ...w.var_files.map(f => [f, f + (/floci/.test(f) ? ' — laboratório (emulador)' : /example/.test(f) ? ' — exemplo' : '')])], w.var_file, !can('admin'));
  const vars = h('div', { class: 'card' }, h('h2', {}, '1 · Variáveis'), h('p', { class: 'muted' }, 'Detectadas do código (variables.tf). O que você deixar vazio usa o padrão do código ou do arquivo de variáveis. Valores sensíveis nunca aparecem de novo e vão ao OpenTofu por variável de ambiente.'),
    field('Arquivo de variáveis base', vfile),
    h('div', { class: 'form', style: 'margin-top:12px' }, w.variables.map(v => h('div', {}, h('label', {}, v.name, ' ', v.required && !v.set && badge('warning', 'obrigatória'), v.secret && badge('skipped', 'sensível'), h('span', { class: 'muted' }, ' ' + v.type)), control(v), (v.description || v.validation_msg) && h('div', { class: 'muted', style: 'font-size:12px' }, [v.description, v.validation_msg && 'Regra: ' + v.validation_msg].filter(Boolean).join(' · '))))),
    can('admin') && h('div', { class: 'row', style: 'margin-top:12px' }, btn('Salvar variáveis', async () => { if (await saveVars()) render(); }, 'pri')), missing.length ? h('p', { class: 'muted' }, 'Obrigatórias sem valor aqui: ' + missing.map(v => v.name).join(', ') + '. Podem vir do arquivo de variáveis; senão o plan avisa.') : null);
  const run = (action, extra, msg) => btn(msg, async () => { if (can('admin')) await saveVars(); const r = await act(() => api('POST', `/api/infra/${id}/action`, { action, ...extra }), 'Executando…'); if (r) setTimeout(render, 600); }, extra && extra.cls || '');
  const steps = h('div', { class: 'steps' }, [['Variáveis', !missing.length || w.var_file], ['Inicializar', w.initialized], ['Plan', !!w.plan_ready || w.has_state], ['Aplicado', w.has_state]].map(([t, ok], i) => h('span', { class: 'step ' + (ok ? 'ok' : '') }, h('i', {}, ok ? '✓' : i + 1), t)));
  const actions = h('div', { class: 'card' }, h('h2', {}, '2 · Executar'), steps, h('div', { class: 'row', style: 'flex-wrap:wrap;margin-top:12px' },
    run('init', {}, 'Inicializar'), run('validate', {}, 'Validar'), run('plan', {}, 'Planejar (sem alterar nada)'), can('admin') && run('plan-destroy', { cls: 'dan' }, 'Planejar destruição')),
    !st.ready && h('p', { class: 'muted' }, st.hint), w.busy && h('div', { class: 'row', style: 'margin-top:10px' }, h('span', { class: 'dot run' }), 'executando… esta tela atualiza sozinha'),
    h('p', { class: 'muted', style: 'margin-top:10px' }, 'Planejar só calcula o que mudaria. Nada é criado até um administrador aplicar o plano revisado.'));
  // plano pendente
  const pr = w.plan_ready, lp = w.last_plan;
  const planCard = h('div', { class: 'card' + (pr && pr.destroy ? ' warnbox' : '') }, h('h2', {}, '3 · Revisar e aplicar'));
  if (pr && lp) { const s = lp.summary; const destroyMode = s.mode === 'destroy';
    add(planCard, h('div', { class: 'row', style: 'gap:18px' }, h('span', {}, h('b', { style: 'color:var(--green)' }, '+' + s.add), ' criar'), h('span', {}, h('b', { style: 'color:var(--amber)' }, '~' + s.change), ' alterar'), h('span', {}, h('b', { style: 'color:var(--red)' }, '−' + s.destroy), ' destruir'), h('span', { class: 'muted' }, `plan #${lp.id} · ${ago(lp.started_at)}`), destroyMode && badge('failed', 'DESTRUIÇÃO')),
      s.changes && s.changes.length ? h('table', { style: 'margin-top:10px' }, h('thead', {}, h('tr', {}, ['Recurso', 'Tipo', 'O que acontece'].map(x => h('th', {}, x)))), h('tbody', {}, s.changes.map(c => h('tr', {}, h('td', { class: 'mono' }, c.address), h('td', { class: 'muted' }, c.type), h('td', {}, badge(ACT[c.action][1], ACT[c.action][0])))))) : h('p', { class: 'muted' }, s.no_changes ? 'A infraestrutura já está como o código descreve. Nada a fazer.' : 'Sem detalhe de recursos (o plano foi gerado, mas a listagem não está disponível).'),
      (s.destroy > 0 && !destroyMode) && h('p', { class: 'badbox card', style: 'margin-top:10px' }, 'Atenção: este plano destrói ou recria recursos. Confira a lista acima: dados desses recursos podem ser perdidos.'),
      can('admin') ? h('div', { class: 'row', style: 'margin-top:12px' }, btn(destroyMode ? 'Destruir tudo…' : 'Aplicar este plano', async () => { let confirmTxt;
        if (destroyMode) { confirmTxt = prompt(`Isto DESTRÓI os recursos. Digite o nome do workspace "${w.name}" para confirmar:`); if (confirmTxt !== w.name) return; } else if (!confirm(`Aplicar o plano #${lp.id}? ${s.add} criar · ${s.change} alterar · ${s.destroy} destruir.`)) return;
        const r = await act(() => api('POST', `/api/infra/${id}/action`, { action: 'apply', plan_id: lp.id, confirm: confirmTxt }), 'Aplicando…'); if (r) setTimeout(render, 600); }, destroyMode ? 'dan' : 'pri'), h('span', { class: 'muted' }, 'Só este plano é aplicado; se as variáveis mudarem, gere outro.')) : h('p', { class: 'muted' }, 'Somente um administrador aplica.'));
  } else add(planCard, h('p', { class: 'muted' }, lp ? 'O último plano já foi aplicado ou expirou (6 h). Gere um novo para revisar.' : 'Rode “Planejar” para ver exatamente o que seria criado, alterado ou destruído.'));
  // saídas
  const outBox = h('div', {});
  const loadOuts = async () => { const r = await act(() => api('POST', `/api/infra/${id}/action`, { action: 'outputs' })); if (!r) return; fill(outBox, r.outputs.length ? h('table', {}, h('tbody', {}, r.outputs.map(o => h('tr', {}, h('td', { class: 'mono' }, o.name), h('td', { class: 'mono' }, o.sensitive ? '(sensível)' : strVal(o.value)))))) : h('p', { class: 'muted' }, r.note || 'Sem saídas.'), can('admin') && r.outputs.some(o => o.name === 'worker_public_ips') && btn('Cadastrar workers como servidores do painel', async () => { const x = await act(() => api('POST', `/api/infra/${id}/action`, { action: 'register-servers' })); if (x) toast(`${x.added.length} servidor(es) cadastrado(s), ${x.skipped.length} já existiam`); }, 'sm pri')); };
  const outputsCard = h('div', { class: 'card' }, h('h2', {}, '4 · Resultado'), w.has_state ? [h('p', { class: 'muted' }, `${outs.resources.length} recurso(s) gerenciado(s) no estado.`), btn('Ver saídas (IPs, endereços)', loadOuts, 'sm'), outBox] : h('p', { class: 'muted' }, 'Depois do primeiro apply, as saídas (IPs, endereço do balanceador…) aparecem aqui — e os workers criados podem ser cadastrados como servidores com um clique.'));
  // histórico
  const showLog = async (rid) => { const r = await api('GET', '/api/infra/runs/' + rid); modal(`Execução #${rid} — ${r.action} (${r.status})`, h('pre', { class: 'log', style: 'max-height:60vh;overflow:auto' }, r.log || '(sem saída ainda)'), null, 'Fechar'); };
  const hist = h('div', { class: 'card' }, h('h2', {}, 'Histórico'), runs.length ? h('table', {}, h('thead', {}, h('tr', {}, ['#', 'Ação', 'Resultado', 'Por', 'Quando', ''].map(x => h('th', {}, x)))), h('tbody', {}, runs.map(r => h('tr', {}, h('td', {}, r.id), h('td', {}, r.action), h('td', {}, badge(r.status), r.summary && r.summary.add != null && h('span', { class: 'muted' }, ` +${r.summary.add} ~${r.summary.change} −${r.summary.destroy}`)), h('td', {}, r.created_by), h('td', { class: 'muted' }, ago(r.started_at)), h('td', {}, h('button', { class: 'btn sm', onclick: () => showLog(r.id) }, 'Ver log')))))) : empty('Nenhuma execução ainda.'));
  // arquivos
  const fileView = h('pre', { class: 'log', style: 'max-height:380px;overflow:auto;display:none' });
  const files = h('div', { class: 'card' }, h('h2', {}, 'Código'), h('p', { class: 'muted' }, w.path.replace(/^.*\/(infra\/)/, '$1') + ' — somente leitura aqui; edite no repositório (ou use “Copiar e editar”).'), h('div', { class: 'row', style: 'flex-wrap:wrap' }, w.files.map(f => h('button', { class: 'btn sm', onclick: async () => { const r = await act(() => api('GET', `/api/infra/${id}/file?name=${encodeURIComponent(f)}`)); if (r) { fileView.style.display = 'block'; fileView.textContent = r.content; } } }, f))), fileView,
    h('div', { class: 'muted', style: 'margin-top:8px' }, 'Recursos declarados: ' + (w.resources_declared.map(r => r.type).filter((v, i, a) => a.indexOf(v) === i).join(', ') || '—')));
  const node = h('div', {}, head(w.name, [h('a', { href: '#/infra' }, '← infraestrutura'), ' · ', w.path.replace(/^.*\/(infra\/)/, '$1')], can('admin') && h('button', { class: 'btn dan', onclick: async () => { if (confirm(`Remover o workspace ${w.name} do painel? (o código não é apagado)`) && await act(() => api('DELETE', '/api/infra/' + id), 'Removido')) go('#/infra'); } }, 'Remover')),
    h('div', { class: 'grid g2' }, h('div', { class: 'grid' }, vars, files), h('div', { class: 'grid', style: 'align-content:start' }, actions, planCard, outputsCard, hist)));
  return { node, poll: w.busy };
}
EXTRA.views.infra = viewInfra;

// ================================================================== TIPO, ESTRATÉGIA, CRON, PREVIEWS
EXTRA.tabs = (a) => [...(a.preview_of ? [] : [['deploy', 'Tipo e estratégia']]), ...(a.kind === 'cron' ? [['jobs', 'Execuções']] : []), ...(a.kind === 'web' && !a.preview_of ? [['previews', 'Previews de PR']] : []), ...(can('admin') && a.kind !== 'cron' ? [['terminal', 'Terminal']] : [])];

EXTRA.handlers.deploy = async (a) => {
  const f = {}, dis = !can('dev'), clients = can('dev') ? await api('GET', '/api/clients').catch(() => []) : [], ro = a.rollout || {};
  const kindInfo = { web: 'Aplicação com porta e health check (site, API).', worker: 'Processo contínuo sem porta (consumidor de fila). O painel acompanha pelo estado do container.', cron: 'Roda no horário agendado e termina. Histórico e alerta de falha.' };
  const info = h('p', { class: 'muted' }, kindInfo[a.kind]);
  const kind = f.kind = sel([['web', 'Web (porta + health check)'], ['worker', 'Worker (processo em segundo plano)'], ['cron', 'Cron job (agendado)']], a.kind, dis);
  const sched = f.schedule = h('input', { value: a.schedule || '', class: 'mono', placeholder: '*/15 * * * *', disabled: dis }), schedHint = h('div', { class: 'muted', style: 'font-size:12px' });
  const run = f.run_command = h('input', { value: a.run_command || '', class: 'mono', placeholder: 'node worker.js', disabled: dis });
  let t; const prev = async () => { clearTimeout(t); t = setTimeout(async () => { if (!sched.value.trim()) return fill(schedHint, ); const r = await api('POST', '/api/cron/preview', { expr: sched.value }).catch(() => null); if (!r) return; fill(schedHint, r.ok ? `${r.text}. Próximas: ${r.next.join(' · ')}` : '⚠ ' + r.error); }, 300); };
  sched.oninput = prev; prev();
  const strat = f.strategy = sel([['rolling', 'Rolling — atualiza as réplicas uma a uma (padrão)'], ['canary', 'Canário — a versão nova recebe tráfego aos poucos'], ['bluegreen', 'Blue-green — sobe a nova ao lado e troca de uma vez']], a.strategy, dis);
  const R = {}; const rin = (k, label, v, hint, type) => field(label + (hint ? ' — ' + hint : ''), R[k] = h('input', { value: v ?? '', type: type || 'number', disabled: dis }));
  const rollBox = h('div', { class: 'form', style: 'margin-top:10px' }, rin('steps', 'Etapas de tráfego (%)', (ro.steps || [10, 50]).join(','), 'ex.: 10,50 = 10% depois 50% e então 100%', 'text'), rin('step_seconds', 'Segundos por etapa', ro.step_seconds), rin('probes', 'Requisições de teste por etapa', ro.probes),
    rin('max_error_pct', 'Erro máximo (%)', ro.max_error_pct, 'acima disso o deploy é cancelado'), rin('max_latency_ms', 'Latência máxima p95 (ms)', ro.max_latency_ms), rin('hold_seconds', 'Observação final (s)', ro.hold_seconds), rin('probe_path', 'Caminho testado', ro.probe_path || '', 'vazio = health check', 'text'));
  const webOnly = h('div', {}, field('Estratégia de deploy', strat), rollBox, h('p', { class: 'muted', id: 'sinfo' }));
  const cronOnly = h('div', {}, field('Agenda (formato cron: minuto hora dia mês dia-da-semana)', sched), schedHint);
  const run_ = h('div', {}, field('Comando de execução (vazio = padrão do Dockerfile)', run));
  const refresh = () => { const k = kind.value; info.textContent = kindInfo[k]; webOnly.style.display = k === 'web' ? '' : 'none'; cronOnly.style.display = k === 'cron' ? '' : 'none'; run_.style.display = k === 'web' ? 'none' : ''; rollBox.style.display = strat.value === 'rolling' ? 'none' : ''; webOnly.querySelector('#sinfo').textContent = { rolling: 'Rolling é o mais simples e usa menos recursos.', canary: 'Canário sobe um container temporário, mede erros e latência a cada etapa e só então publica. Com domínio e proxy ativos o tráfego é dividido de verdade; sem eles, o painel testa a versão nova diretamente e registra isso.', bluegreen: 'Blue-green sobe a versão nova ao lado, valida e só então troca. Usa o dobro de recursos durante o deploy.' }[strat.value]; };
  kind.onchange = strat.onchange = refresh;
  const client = f.client_id = sel([['', '(nenhum)'], ...clients.map(c => [c.id, c.name])], a.client_id || '', dis);
  const save = async () => { const b = { kind: kind.value, run_command: run.value, schedule: kind.value === 'cron' ? sched.value : '', client_id: client.value ? Number(client.value) : null };
    if (kind.value === 'web') { b.strategy = strat.value; b.rollout = { steps: R.steps.value.split(',').map(x => Number(x.trim())).filter(Boolean), step_seconds: Number(R.step_seconds.value), probes: Number(R.probes.value), max_error_pct: Number(R.max_error_pct.value), max_latency_ms: Number(R.max_latency_ms.value), hold_seconds: Number(R.hold_seconds.value), ...(R.probe_path.value ? { probe_path: R.probe_path.value } : {}) }; }
    if (await act(() => api('PATCH', `/api/apps/${a.id}`, b), 'Salvo — vale a partir do próximo deploy')) render(); };
  const node = h('div', { class: 'grid g2' }, h('div', { class: 'card' }, h('h2', {}, 'Tipo da aplicação'), field('Tipo', kind), info, webOnly, cronOnly, run_, can('dev') && h('div', { class: 'row', style: 'margin-top:14px' }, btn('Salvar', save, 'pri'))),
    h('div', { class: 'card' }, h('h2', {}, 'Cliente'), h('p', { class: 'muted' }, 'Associe a aplicação a um cliente para a página de status pública e o relatório de uso. Cadastre clientes no menu Clientes.'), field('Cliente', client), clients.length === 0 && h('p', { class: 'muted' }, 'Nenhum cliente cadastrado ainda.')));
  refresh(); return { node };
};

EXTRA.handlers.jobs = async (a) => {
  const j = await api('GET', `/api/apps/${a.id}/jobs`);
  const showLog = async (rid) => { const r = await api('GET', '/api/jobs/runs/' + rid); modal(`Execução #${rid} — ${r.status}`, h('pre', { class: 'log', style: 'max-height:60vh;overflow:auto' }, r.log || '(sem saída)'), null); };
  const node = h('div', {}, h('div', { class: 'card', style: 'margin-bottom:14px' }, h('div', { class: 'row', style: 'flex-wrap:wrap;gap:18px' }, h('div', {}, h('div', { class: 'muted' }, 'Agenda'), h('b', { class: 'mono' }, j.schedule || '—'), h('div', { class: 'muted' }, j.text)), h('div', {}, h('div', { class: 'muted' }, 'Próxima execução'), h('b', {}, j.next || '—')), h('div', {}, h('div', { class: 'muted' }, 'Comando'), h('b', { class: 'mono' }, j.command || '(padrão da imagem)')),
    can('dev') && btn('▶ Executar agora', async () => { if (await act(() => api('POST', `/api/apps/${a.id}/jobs/run`), 'Execução iniciada')) setTimeout(render, 800); }, 'pri right'))),
    h('div', { class: 'card' }, h('h2', {}, 'Execuções'), j.runs.length ? h('table', {}, h('thead', {}, h('tr', {}, ['#', 'Origem', 'Resultado', 'Início', 'Duração', ''].map(x => h('th', {}, x)))), h('tbody', {}, j.runs.map(r => h('tr', {}, h('td', {}, r.id), h('td', {}, r.trigger === 'schedule' ? 'agenda' : r.trigger), h('td', {}, badge(r.status)), h('td', { class: 'muted' }, when(r.started_at)), h('td', {}, dur(r.started_at, r.finished_at)), h('td', {}, h('button', { class: 'btn sm', onclick: () => showLog(r.id) }, 'Ver log')))))) : empty('Nenhuma execução ainda. Faça um deploy e aguarde a agenda, ou clique em Executar agora.'), h('p', { class: 'muted' }, 'Falhas geram alerta e notificação (evento job.failed).')));
  return { node, poll: j.runs.some(r => r.status === 'running') };
};

EXTRA.handlers.previews = async (a) => {
  const d = await api('GET', `/api/apps/${a.id}/previews`), s = d.settings, f = {}, dis = !can('dev');
  const [cmt, cmtI] = chk('Comentar a URL no Pull Request', s.comment, dis), [en, enI] = chk('Criar um preview para cada Pull Request aberto', s.enabled, dis);
  const cfg = h('div', { class: 'card' }, h('h2', {}, 'Ambientes de preview'), h('p', { class: 'muted' }, 'Cada Pull Request aberto ganha uma cópia temporária da aplicação, com URL própria, atualizada a cada push e removida quando o PR fecha. PRs de forks são ignorados por segurança.'),
    !s.github_ok && h('div', { class: 'card warnbox' }, 'Precisa de um repositório do GitHub e do token (menu GitHub). Para resposta instantânea, marque o evento “Pull requests” no webhook (veja Configuração).'),
    en, h('div', { class: 'form', style: 'margin-top:10px' }, field('Máximo de previews simultâneos', f.max = h('input', { type: 'number', min: 1, max: 20, value: s.max, disabled: dis })), field('Memória de cada preview', f.memory = h('input', { value: s.memory, disabled: dis })), field('CPUs de cada preview', f.cpus = h('input', { value: s.cpus, disabled: dis })),
      field('Banco próprio por preview', f.db = sel([['', 'Não (não liga o banco de produção)'], ['postgres', 'PostgreSQL novo e vazio'], ['mysql', 'MySQL novo e vazio'], ['redis', 'Redis novo']], s.db, dis)),
      can('admin') && field('Domínio base (opcional, ex.: preview.empresa.com.br)', f.base = h('input', { value: s.base_domain || '', placeholder: 'sem domínio = porta local' }))), cmt,
    h('p', { class: 'muted' }, 'Variáveis com endereço de banco (postgres://…) NÃO são copiadas para o preview: ele nunca fala com o banco de produção. Com domínio base, o DNS curinga (*.dominio) deve apontar para este servidor.'),
    can('dev') && h('div', { class: 'row', style: 'margin-top:12px' }, btn('Salvar', async () => { const b = { enabled: enI.checked, max: Number(f.max.value), memory: f.memory.value, cpus: f.cpus.value, db: f.db.value, comment: cmtI.checked }; if (f.base) b.base_domain = f.base.value; if (await act(() => api('PUT', `/api/apps/${a.id}/previews`, b), 'Salvo')) render(); }, 'pri'),
      btn('Sincronizar agora', async () => { const r = await act(() => api('POST', `/api/apps/${a.id}/previews/sync`)); if (r) { toast(`${r.created.length} criado(s), ${r.updated.length} atualizado(s), ${r.removed.length} removido(s)` + (r.skipped.length ? `, ${r.skipped.length} ignorado(s)` : '')); setTimeout(render, 500); } })));
  const list = h('div', { class: 'card' }, h('h2', {}, 'Previews ativos'), d.previews.length ? h('table', {}, h('thead', {}, h('tr', {}, ['PR', 'Título', 'Estado', 'URL', ''].map(x => h('th', {}, x)))), h('tbody', {}, d.previews.map(p => h('tr', {}, h('td', {}, '#' + p.pr), h('td', {}, p.title), h('td', {}, p.running ? badge('running') : p.last ? badge(p.last.status) : badge('pending', 'aguardando'), p.commit && h('span', { class: 'muted mono' }, ' ' + p.commit)),
    h('td', {}, p.published ? h('a', { href: p.url, target: '_blank', rel: 'noopener' }, p.url) : '—'), h('td', {}, h('a', { class: 'btn sm', href: '#/apps/' + p.id }, 'Abrir'), ' ', can('dev') && h('button', { class: 'btn sm dan', onclick: async () => { if (confirm('Remover este preview?') && await act(() => api('DELETE', '/api/previews/' + p.id), 'Removido')) render(); } }, 'Remover')))))) : empty('Nenhum preview. Abra um Pull Request no repositório ou clique em Sincronizar agora.'));
  return { node: h('div', { class: 'grid' }, cfg, list), poll: d.previews.some(p => p.running) };
};

// ================================================================== PIPELINE: diagnóstico, canário
EXTRA.pipelineExtras = (d, a) => {
  const out = [];
  if (d.rollout && d.rollout.length) out.push(h('div', { class: 'card', style: 'margin-bottom:12px' }, h('h3', {}, 'Troca gradual de tráfego'), h('table', {}, h('thead', {}, h('tr', {}, ['Etapa', 'Tráfego da versão nova', 'Requisições', 'Erros', 'Latência média', 'p95', 'Resultado'].map(x => h('th', {}, x)))),
    h('tbody', {}, d.rollout.map(r => h('tr', {}, h('td', {}, r.step), h('td', {}, r.weight + '%'), h('td', {}, r.probes), h('td', {}, `${r.errors} (${r.probes ? Math.round(100 * r.errors / r.probes) : 0}%)`), h('td', {}, Math.round(r.avg_ms) + ' ms'), h('td', {}, Math.round(r.p95_ms) + ' ms'), h('td', {}, badge(r.ok ? 'success' : 'failed', r.ok ? 'ok' : 'reprovou'))))))));
  const g = d.diagnosis;
  if (g && d.status === 'failed') { const box = h('div', { class: 'card diag', style: 'margin-bottom:12px' });
    const paint = (g) => fill(box, h('div', { class: 'row' }, h('b', {}, 'Causa provável'), h('span', { class: 'badge b-' + (g.confidence === 'alta' ? 'success' : g.confidence === 'média' ? 'warning' : 'skipped') }, 'confiança ' + g.confidence), g.stage && h('span', { class: 'muted' }, 'estágio: ' + g.stage), g.category && h('span', { class: 'badge b-info' }, g.category), g.transient && h('span', { class: 'badge b-warning', title: 'Erros de rede costumam ser passageiros; o painel já repete o clone até 3 vezes.' }, 'pode ser passageira')),
      g.summary && h('p', { class: 'diag-sum' }, g.summary), g.first_error && h('div', { class: 'diag-first' }, h('span', { class: 'muted' }, 'Primeira linha de erro'), h('code', {}, g.first_error)),
      h('p', {}, g.cause), g.fix && g.fix.length ? h('div', {}, h('b', {}, 'Como corrigir'), h('ol', {}, g.fix.map(x => h('li', {}, x)))) : null, g.evidence && g.evidence.length ? h('details', {}, h('summary', { class: 'muted' }, 'Trechos do log que levaram a esta conclusão'), h('pre', { class: 'log' }, g.evidence.join('\n'))) : null,
      g.hint && h('p', { class: 'muted' }, g.hint), g.category === 'rede' && can('dev') && h('button', { class: 'btn sm', onclick: (e) => EXTRA.netCheck(a, e.target) }, '⌁ Testar conexão do repositório'), g.last_good && can('dev') && h('button', { class: 'btn sm', onclick: () => go(`#/apps/${a.id}/versions`) }, '↶ Ver versões para rollback'),
      g.ai ? h('div', { class: 'card', style: 'margin-top:10px' }, h('b', {}, 'Análise assistida ' + (g.ai.model ? `(${g.ai.model})` : '')), h('p', { style: 'white-space:pre-wrap' }, g.ai.text), h('div', { class: 'muted', style: 'font-size:12px' }, 'Segredos foram removidos do log antes do envio.')) : can('dev') && h('button', { class: 'btn sm', style: 'margin-left:6px', onclick: async (e) => { const b = e.target; b.disabled = true; b.textContent = 'Consultando IA…'; const r = await act(() => api('POST', `/api/deployments/${d.id}/diagnosis`)); if (r && r.diagnosis) paint(r.diagnosis); else { b.disabled = false; b.textContent = 'Analisar com IA'; } } }, 'Analisar com IA'));
    paint(g); out.push(box); }
  return out.length ? h('div', {}, out) : null;
};

// ================================================================== NOTIFICAÇÕES e IA (Configurações)
EXTRA.notifyCard = (nt, nf) => {
  const wa = nt.whatsapp || {}, f = {};
  const chan = (nt.channels || []).map(c => ({ slack: 'Slack', teams: 'Teams', discord: 'Discord', generic: 'Webhook' }[c])).join(', ');
  return h('div', { class: 'card' }, h('h2', {}, 'Notificações'), h('p', { class: 'muted' }, 'Slack, Teams e Discord recebem mensagens formatadas com botões. WhatsApp usa a API oficial (Cloud API da Meta). Os botões Aprovar/Rollback abrem uma tela de confirmação no painel — nada é executado só de abrir o link.'),
    h('div', { class: 'form' },
      field('Webhooks (um por linha — Slack, Teams ou Discord)' + (chan ? ' · ativos: ' + chan : ''), nf.webhook = h('textarea', { rows: 3, placeholder: 'https://hooks.slack.com/services/...\nhttps://empresa.webhook.office.com/...', class: 'mono' }, nt.webhook || '')),
      field('URL pública do painel (necessária para os botões)', f.public_url = h('input', { value: nt.public_url || '', placeholder: 'https://painel.empresa.com.br' })),
      field('WhatsApp — ID do número (Cloud API)', f.wa_phone = h('input', { value: wa.phone_id || '', placeholder: '123456789012345' })), field('WhatsApp — token', f.wa_token = h('input', { type: 'password', placeholder: wa.has_token ? '•••••• (definido)' : '' })),
      field('WhatsApp — destinos (DDI+DDD+número, separados por vírgula)', f.wa_to = h('input', { value: wa.to || '', placeholder: '5581999990000' })),
      field('Servidor SMTP', nf.smtp_host = h('input', { value: nt.smtp_host, placeholder: 'smtp.empresa.com' })), field('Porta SMTP', nf.smtp_port = h('input', { type: 'number', value: nt.smtp_port })), field('Usuário SMTP', nf.smtp_user = h('input', { value: nt.smtp_user })),
      field('Senha SMTP', nf.smtp_password = h('input', { type: 'password', placeholder: nt.has_smtp_password ? '•••••• (definida)' : '' })), field('De', nf.smtp_from = h('input', { value: nt.smtp_from })), field('Para (separe por vírgula)', nf.smtp_to = h('input', { value: nt.smtp_to }))),
    h('div', { style: 'margin-top:10px' }, nt.all_events.map(ev => { const c = h('input', { type: 'checkbox', checked: nt.events.includes(ev), style: 'width:auto' }); c.dataset.ev = ev; return h('label', { class: 'row', style: 'margin:0;color:inherit;display:inline-flex;margin-right:14px' }, c, ev); })),
    !nt.public_url && h('p', { class: 'muted' }, 'Sem a URL pública, as mensagens saem sem botões de ação.'), nt.webhook && h('p', { class: 'muted' }, 'Para trocar os webhooks, apague o campo e cole as novas URLs (por segurança só mostramos o começo delas).'),
    h('div', { class: 'row', style: 'margin-top:12px' }, btn('Salvar', async () => { const b = {}; for (const k of Object.keys(nf)) b[k] = nf[k].value; if (!b.smtp_password) delete b.smtp_password; b.public_url = f.public_url.value; b.whatsapp = { phone_id: f.wa_phone.value, to: f.wa_to.value, ...(f.wa_token.value ? { token: f.wa_token.value } : {}) };
      b.events = [...document.querySelectorAll('[data-ev]')].filter(c => c.checked).map(c => c.dataset.ev); await act(() => api('PUT', '/api/notifications', b), 'Notificações salvas'); }, 'pri'), btn('Enviar teste', () => act(() => api('POST', '/api/notifications/test'), 'Teste enviado'))));
};


// ================================================================== MARCA
EXTRA.brandCard = () => {
  const b = S.brand, name = h('input', { value: b.name, maxlength: 40 }), tag = h('input', { value: b.tagline, maxlength: 140, placeholder: 'Texto abaixo do logo na tela de entrada' }), foot = h('input', { value: b.footer || '', maxlength: 140, placeholder: 'Ex.: Suporte: ti@empresa.com.br' });
  const picker = h('input', { type: 'color', value: b.color }), hex = h('input', { value: b.color, maxlength: 7, style: 'width:110px', class: 'mono' });
  const mode = sel([['mark', 'Ícone + nome'], ['wordmark', 'Somente o logo (imagem larga)']], b.logo_mode);
  picker.oninput = () => { hex.value = picker.value.toUpperCase(); paint(); }; hex.oninput = () => { if (/^#[0-9a-fA-F]{6}$/.test(hex.value)) { picker.value = hex.value; paint(); } };
  const prev = h('div', { class: 'brandprev' });
  let pending = null;
  const paint = () => { const logo = pending ? pending.url : b.logo_url; fill(prev, h('span', { class: 'sw', style: `background:${hex.value}` }), logo ? h('img', { src: logo, alt: '' }) : h('span', { class: 'muted' }, 'Sem logo (usa o ícone padrão)'), mode.value === 'mark' && h('b', {}, name.value || b.name)); };
  [name, mode].forEach(e => e.addEventListener('input', paint)); paint();
  const file = h('input', { type: 'file', accept: 'image/png,image/jpeg,image/webp,image/svg+xml' });
  file.onchange = () => { const f = file.files[0]; if (!f) return; if (f.size > 400000) { toast('Logo muito grande (máximo 400 KB)', true); file.value = ''; return; } const r = new FileReader(); r.onload = () => { pending = { url: r.result, name: f.name }; paint(); }; r.readAsDataURL(f); };
  const save = async () => {
    const ok = await act(async () => {
      if (pending) await api('PUT', '/api/brand/logo', { data: pending.url, filename: pending.name });
      await api('PUT', '/api/brand', { name: name.value, tagline: tag.value, footer: foot.value, color: hex.value, logo_mode: mode.value });
      return true;
    }, 'Marca salva');
    if (ok) setTimeout(() => location.reload(), 400);
  };
  return h('div', { class: 'card' }, h('h2', {}, 'Marca'), h('p', { class: 'muted' }, 'Nome, logo e cor aparecem na navegação, na tela de entrada, na aba do navegador e na página pública de status.'),
    h('div', { class: 'form' }, field('Nome do produto', name), field('Cor de destaque', h('div', { class: 'row' }, picker, hex)),
      field('Logo (PNG, JPG, WebP ou SVG, até 400 KB)', file), field('Exibição', mode), h('div', { class: 'full' }, field('Texto da tela de entrada', tag)), h('div', { class: 'full' }, field('Rodapé da tela de entrada', foot))),
    h('div', { style: 'margin-top:12px' }, prev),
    h('div', { class: 'row', style: 'margin-top:12px' }, h('button', { class: 'btn pri', onclick: save }, 'Salvar'),
      b.logo && h('button', { class: 'btn', onclick: async () => { if (await act(async () => { await api('DELETE', '/api/brand/logo'); return true; }, 'Logo removido')) setTimeout(() => location.reload(), 300); } }, 'Remover logo'),
      b.custom && h('button', { class: 'btn dan', onclick: async () => { if (confirm('Voltar nome, cor, logo e textos para o padrão?') && await act(async () => { await api('POST', '/api/brand/reset'); return true; }, 'Marca restaurada')) setTimeout(() => location.reload(), 300); } }, 'Restaurar padrão')));
};


// ================================================================== CONTA, SESSÕES E PRONTIDÃO
const CODES_TXT = (codes) => 'Códigos de recuperação (' + S.brand.name + ')\n' + 'Cada código vale uma vez.\n\n' + codes.join('\n') + '\n';
function showRecovery(codes, then) {
  const dl = () => { const a = document.createElement('a'); a.href = URL.createObjectURL(new Blob([CODES_TXT(codes)], { type: 'text/plain' })); a.download = 'codigos-de-recuperacao.txt'; a.click(); setTimeout(() => URL.revokeObjectURL(a.href), 5000); };
  const close = modal('Códigos de recuperação', h('div', {}, h('p', {}, 'Guarde estes códigos em local seguro (gerenciador de senhas). Cada um vale uma vez e substitui o aplicativo caso você perca o celular. ', h('b', {}, 'Eles não serão mostrados de novo.')),
    h('pre', { class: 'log', style: 'letter-spacing:.05em;font-size:14px' }, codes.join('\n')),
    h('div', { class: 'row' }, h('button', { class: 'btn', onclick: () => { navigator.clipboard && navigator.clipboard.writeText(codes.join('\n')); toast('Copiado'); } }, 'Copiar'), h('button', { class: 'btn', onclick: dl }, 'Baixar .txt'))), null);
  const m = document.body.lastElementChild, b = m.querySelector('.row:last-child .btn');
  m.onclick = null; b.textContent = 'Já guardei'; b.onclick = () => { close(); then && then(); };
}
function setup2fa(done) {
  const pw = h('input', { type: 'password', autocomplete: 'current-password' });
  modal('Ativar verificação em duas etapas', h('div', {}, h('p', { class: 'muted' }, 'Use um aplicativo autenticador (Google Authenticator, Microsoft Authenticator, Authy, 1Password...). Confirme sua senha para gerar a chave.'), field('Sua senha', pw)), async () => {
    const r = await act(() => api('POST', '/api/me/2fa/setup', { password: pw.value })); if (!r) return false;
    const code = h('input', { inputmode: 'numeric', maxlength: 6, placeholder: '000000', autocomplete: 'one-time-code' });
    const spaced = r.secret.replace(/(.{4})/g, '$1 ').trim();
    setTimeout(() => modal('Cadastre a chave no aplicativo', h('div', {}, h('ol', { style: 'padding-left:20px' }, h('li', {}, 'No aplicativo, escolha adicionar conta e "inserir chave de configuração".'), h('li', {}, 'Conta: ', h('b', {}, r.account), ' · Emissor: ', h('b', {}, r.issuer), ' · Tipo: baseado em tempo.'), h('li', {}, 'Digite a chave abaixo e depois o código de 6 dígitos que o aplicativo mostrar.')),
      h('div', { class: 'mono', style: 'font-size:17px;letter-spacing:.08em;padding:10px 12px;border:1px solid var(--line2);border-radius:8px;background:var(--surface-2);user-select:all' }, spaced),
      h('div', { class: 'row', style: 'margin-top:8px' }, h('button', { class: 'btn sm', onclick: () => { navigator.clipboard && navigator.clipboard.writeText(r.secret); toast('Chave copiada'); } }, 'Copiar chave'), h('a', { class: 'btn sm', href: r.uri }, 'Abrir no aplicativo do celular')),
      field('Código de 6 dígitos', code)), async () => { const x = await act(() => api('POST', '/api/me/2fa/enable', { code: code.value })); if (!x) return false; setTimeout(() => showRecovery(x.recovery_codes, done), 50); }, 'Ativar'), 60);
  }, 'Continuar');
}
EXTRA.force2fa = () => {
  const app = document.getElementById('app'); app.replaceChildren();
  app.append(h('div', { class: 'login' }, h('div', { class: 'card', style: 'width:min(460px,100%)' }, S.brand && h('h2', {}, 'Ative a verificação em duas etapas'),
    h('p', { class: 'muted' }, 'A política de segurança desta instalação exige verificação em duas etapas para administradores. Ative agora para continuar.'),
    h('div', { class: 'row', style: 'margin-top:12px' }, h('button', { class: 'btn pri', onclick: () => setup2fa(() => location.reload()) }, 'Ativar agora'), h('button', { class: 'btn', onclick: () => { api('POST', '/api/logout').catch(() => {}); sessionStorage.removeItem('tb_token'); location.reload(); } }, 'Sair')))));
};
const when_ = (t) => t ? ago(t) : '—';
const uaName = (ua) => { ua = ua || ''; const br = /Edg\//.test(ua) ? 'Edge' : /OPR\//.test(ua) ? 'Opera' : /Firefox\//.test(ua) ? 'Firefox' : /Chrome\//.test(ua) ? 'Chrome' : /Safari\//.test(ua) ? 'Safari' : /curl|python|urllib|Go-http/i.test(ua) ? 'Script / API' : 'Navegador';
  const os = /Windows/.test(ua) ? 'Windows' : /Android/.test(ua) ? 'Android' : /iPhone|iPad/.test(ua) ? 'iOS' : /Mac OS X/.test(ua) ? 'macOS' : /Linux/.test(ua) ? 'Linux' : ''; return br + (os ? ' em ' + os : ''); };
EXTRA.accountCard = () => {
  const box = h('div', { class: 'card' }, h('h2', {}, 'Acesso e sessões'), h('p', { class: 'muted' }, 'Carregando…'));
  const paint = async () => {
    const [st, ss] = await Promise.all([api('GET', '/api/me/2fa'), api('GET', '/api/me/sessions')]);
    const pwc = (title, extra) => { const pw = h('input', { type: 'password' }), code = h('input', { inputmode: 'numeric', placeholder: 'código do aplicativo', maxlength: 16 }); modal(title, h('div', {}, field('Sua senha', pw), field('Código atual do aplicativo (ou de recuperação)', code)), async () => { const x = await act(() => extra(pw.value, code.value)); if (!x) return false; if (x.recovery_codes) setTimeout(() => showRecovery(x.recovery_codes), 50); paint(); }, 'Confirmar'); };
    fill(box, h('h2', {}, 'Acesso e sessões'),
      h('h3', {}, 'Verificação em duas etapas'),
      st.enabled ? h('div', {}, h('p', {}, badge('success', 'ativa'), ' Códigos de recuperação restantes: ', h('b', {}, st.recovery_left), st.recovery_left <= 2 ? ' (gere novos)' : ''),
        h('div', { class: 'row' }, h('button', { class: 'btn', onclick: () => pwc('Gerar novos códigos de recuperação', async (p, c) => await api('POST', '/api/me/2fa/recovery', { password: p, code: c })) }, 'Gerar novos códigos'),
          !st.required && h('button', { class: 'btn dan', onclick: () => pwc('Desativar verificação em duas etapas', async (p, c) => { await api('POST', '/api/me/2fa/disable', { password: p, code: c }); return { ok: true }; }) }, 'Desativar')))
        : h('div', {}, h('p', { class: 'muted' }, 'Pede um código do aplicativo autenticador além da senha. Recomendado para todos, obrigatório para administradores em produção.'), h('button', { class: 'btn pri', onclick: () => setup2fa(paint) }, 'Ativar')),
      h('h3', { style: 'margin-top:20px' }, 'Sessões abertas'),
      h('table', { class: 'rt' }, h('thead', {}, h('tr', {}, ['Dispositivo', 'IP', 'Última atividade', ''].map(x => h('th', {}, x)))),
        h('tbody', {}, ss.map(s => h('tr', {}, h('td', { 'data-label': 'Dispositivo' }, (s.kind === 'api' ? 'Token de API' + (s.label ? ': ' + s.label : '') : uaName(s.ua)), s.current && [' ', badge('success', 'esta sessão')]), h('td', { 'data-label': 'IP', class: 'mono' }, s.ip || '—'), h('td', { 'data-label': 'Atividade' }, when_(s.last_seen || s.created_at)),
          h('td', {}, !s.current && h('button', { class: 'btn sm', onclick: async () => { if (await act(async () => { await api('DELETE', '/api/me/sessions/' + s.id); return true; }, 'Sessão encerrada')) paint(); } }, 'Encerrar')))))),
      ss.length > 1 && h('button', { class: 'btn', style: 'margin-top:10px', onclick: async () => { if (await act(async () => { await api('POST', '/api/me/sessions/revoke-others'); return true; }, 'Outras sessões encerradas')) paint(); } }, 'Encerrar todas as outras'));
  };
  paint().catch(e => fill(box, h('h2', {}, 'Acesso e sessões'), h('p', { class: 'muted' }, e.message)));
  return box;
};
EXTRA.policyCard = () => {
  const box = h('div', { class: 'card' }, h('h2', {}, 'Política de segurança'), h('p', { class: 'muted' }, 'Carregando…'));
  api('GET', '/api/security/policy').then(p => {
    const req = h('input', { type: 'checkbox', checked: p.require_2fa }), dir = h('input', { value: p.backup_copy_to || '', placeholder: '/mnt/backup-externo/terabits' });
    fill(box, h('h2', {}, 'Política de segurança'),
      h('label', { class: 'switch' }, req, h('span', { class: 'sw' }), h('span', {}, h('b', {}, 'Exigir verificação em duas etapas dos administradores'), h('span', { class: 'hint', style: 'display:block' }, 'Quem ainda não ativou só vê a tela de configuração do 2FA ao entrar.'))),
      field('Cópia externa do backup do painel (pasta de disco externo ou rede já montada)', dir),
      h('p', { class: 'hint' }, `Sessões expiram após ${p.idle_minutes} min sem atividade e em ${p.session_hours} h no máximo. Proxy confiável: ${p.trusted_proxies || 'nenhum'} · TLS direto: ${p.tls ? 'sim' : 'não'}.`),
      h('button', { class: 'btn pri', style: 'margin-top:8px', onclick: () => act(() => api('PUT', '/api/security/policy', { require_2fa: req.checked, backup_copy_to: dir.value }), 'Política salva') }, 'Salvar'));
  }).catch(e => fill(box, h('h2', {}, 'Política de segurança'), h('p', { class: 'muted' }, e.message)));
  return box;
};
EXTRA.readinessCard = async () => {
  const r = await api('GET', '/api/readiness');
  const areas = [...new Set(r.checks.map(c => c.area))];
  const tone = r.critical_open ? 'var(--red)' : (r.score < 100 ? 'var(--amber)' : 'var(--green)');
  return h('div', { class: 'card', style: 'margin-bottom:16px' }, h('div', { class: 'row' }, h('h2', { style: 'margin:0' }, 'Prontidão para produção'), h('span', { class: 'right muted' }, `${r.checks.filter(c => c.ok).length} de ${r.total} itens em dia` + (r.critical_open ? ` · ${r.critical_open} crítico(s) em aberto` : ''))),
    h('div', { style: 'height:6px;border-radius:3px;background:var(--neutral-bg);margin:10px 0 14px;overflow:hidden' }, h('div', { style: `height:100%;width:${r.score}%;background:${tone}` })),
    h('div', { class: 'grid g2' }, areas.map(a => h('div', {}, h('h3', {}, a), r.checks.filter(c => c.area === a).map(c => h('div', { class: 'check' }, h('span', { class: 'badge b-' + (c.ok ? 'success' : (c.level === 'crit' ? 'failed' : 'warning')) }, c.ok ? '✓' : '!'), h('div', {}, h('div', {}, c.name), !c.ok && c.hint && h('div', { class: 'hint' }, c.hint))))))));
};

EXTRA.aiCard = () => {
  const box = h('div', { class: 'card', id: 'ai-card' }, h('h2', {}, 'Assistente de IA'), h('p', { class: 'muted' }, 'Carregando…'));
  const paint = async () => {
    const s = await api('GET', '/api/ai'), f = {};
    const P = Object.fromEntries(s.providers.map(p => [p.id, p]));
    const prov = sel(s.providers.map(p => [p.id, p.label]), s.provider === 'none' && !s.has_key ? 'gemini' : s.provider);
    const [auto, autoI] = chk('Analisar sozinha toda falha de pipeline (usa a IA a cada falha; atenção ao limite do plano gratuito)', s.auto);
    const list = h('datalist', { id: 'ai-models' });
    f.model = h('input', { value: s.model || '', list: 'ai-models', autocomplete: 'off' });
    f.url = h('input', { value: s.url || '', placeholder: 'em branco = endereço oficial' });
    f.key = h('input', { type: 'password', autocomplete: 'off', placeholder: s.has_key ? `•••••• (${s.key_hint}) — preencha só para trocar` : 'cole a chave aqui' });
    const result = h('div', { role: 'status', 'aria-live': 'polite', style: 'margin-top:10px' });
    const showTest = (t) => { if (!t) return fill(result);
      fill(result, h('div', { class: t.ok ? 'okbox' : 'badbox', style: 'padding:10px 12px;border-radius:8px' }, badge(t.ok ? 'success' : 'failed', t.ok ? 'conectado' : 'falhou'), ' ', t.detail,
        t.latency_ms != null && h('span', { class: 'muted' }, ` · ${t.latency_ms} ms`), t.model && h('span', { class: 'muted' }, ` · modelo ${t.model}`), t.at && h('span', { class: 'muted' }, ' · ' + ago(t.at)),
        t.retry_in && h('div', { class: 'hint' }, `Plano gratuito no limite: o painel espera ${t.retry_in} s antes de chamar a IA de novo.`))); };
    const extra = h('div', {});
    const sync = () => {
      const p = P[prov.value] || {}, gem = prov.value === 'gemini', off = prov.value === 'none';
      fill(list, (p.models || []).concat((s.last_test && s.last_test.models) || []).map(m => h('option', { value: m })));
      f.model.placeholder = gem ? p.default_model : prov.value === 'anthropic' ? 'claude-sonnet-5-5' : 'gpt-4o · llama3.1';
      if (gem && !f.model.value) f.model.value = p.default_model;
      fill(extra, off ? h('p', { class: 'muted' }, 'Sem IA, o diagnóstico por regras continua funcionando em toda falha de pipeline.') : [
        gem && h('ol', { class: 'hint', style: 'margin:0 0 10px 18px;padding:0' },
          h('li', {}, 'Entre no ', h('a', { href: p.key_url, target: '_blank', rel: 'noopener noreferrer' }, 'Google AI Studio ↗'), ' com uma conta Google e clique em “Create API key” (não precisa de cartão).'),
          h('li', {}, 'Cole a chave abaixo e salve. Ela fica cifrada no banco do painel e só vai no cabeçalho das chamadas, nunca em URL ou log.'),
          h('li', {}, 'Clique em “Testar conexão”: o painel confere a chave e pergunta algo curto ao modelo.')),
        h('div', { class: 'form' }, field('Chave de API', f.key), field('Modelo', f.model),
          h('details', { style: 'grid-column:1/-1' }, h('summary', { class: 'muted', style: 'cursor:pointer' }, 'Avançado'), field(gem ? 'Endereço da API' : 'URL (para Ollama/vLLM, ex.: http://localhost:11434/v1)', f.url))),
        gem && h('p', { class: 'hint' }, 'Plano gratuito: há limite de pedidos por minuto e por dia (veja o seu no AI Studio). Ao bater no limite, o painel avisa e espera antes de tentar de novo. No plano gratuito o Google pode usar os textos enviados para melhorar os modelos; o painel já remove senhas e tokens do log antes de enviar.'),
        auto]);
    };
    prov.onchange = () => { f.model.value = ''; sync(); };
    const save = async () => {
      const r = await act(() => api('PUT', '/api/ai', { provider: prov.value, model: f.model.value, url: f.url.value, key: f.key.value, auto: autoI.checked }), prov.value === 'none' ? 'IA desligada' : 'IA salva');
      if (r) { f.key.value = ''; paint(); } return r;
    };
    const test = async () => { if (f.key.value || prov.value !== s.provider || f.model.value !== s.model) { if (!(await save())) return; }
      fill(result, h('p', { class: 'muted' }, 'Testando…')); const t = await act(() => api('POST', '/api/ai/test')); showTest(t); };
    fill(box, h('div', { class: 'row' }, h('h2', { style: 'margin:0' }, 'Assistente de IA'), s.provider !== 'none' && badge(s.last_test ? (s.last_test.ok ? 'success' : 'failed') : 'neutral', s.last_test ? (s.last_test.ok ? 'conectado' : 'com erro') : 'não testado')),
      h('p', { class: 'muted' }, 'Explica com mais contexto por que um pipeline falhou (botão “Analisar com IA”). Recomendado: Google Gemini, que tem plano gratuito.'),
      field('Provedor', prov), list, extra,
      h('div', { class: 'row', style: 'margin-top:12px' }, btn('Salvar', save, 'pri'), btn('Testar conexão', test), s.has_key && btn('Remover chave', async () => { if (confirm('Remover a chave e desligar a IA?') && await act(() => api('PUT', '/api/ai', { provider: 'none', clear_key: true }), 'Chave removida')) paint(); }, 'dan')),
      result);
    sync(); showTest(s.last_test);
    if (s.limited_for) add(result, h('p', { class: 'hint' }, `No limite do plano agora: volta em ${s.limited_for} s.`));
  };
  paint().catch(e => fill(box, h('h2', {}, 'Assistente de IA'), h('p', { class: 'muted' }, e.message)));
  return box;
};

// ================================================================== TEMPLATES DE UM CLIQUE
EXTRA.starters = async () => {
  const list = await api('GET', '/api/starters').catch(() => []); if (!list.length) return null;
  const KIND = { web: 'web', worker: 'worker', cron: 'cron' };
  const open = (t) => { const name = h('input', { placeholder: 'minha-api', value: '' }), gh = h('input', { placeholder: 'dono/repositorio (opcional)' }), gl = h('input', { placeholder: 'grupo/projeto ou grupo/sub/projeto (opcional)' }), sched = h('input', { value: t.schedule, class: 'mono' });
    const [mk, mkI] = chk('Criar o repositório (privado) se não existir', true), [dp, dpI] = chk('Publicar agora (rodar o primeiro pipeline)', true);
    modal('Criar a partir de ' + t.name, h('div', {}, h('p', { class: 'muted' }, `${t.desc} Arquivos: ${t.files.join(', ')}.`), field('Nome da aplicação (minúsculas, números, hífen)', name),
      field('Repositório GitHub para receber o código', gh), field('ou projeto GitLab (gitlab.com) para receber o código — deixe os dois vazios para usar um repositório local gerenciado pelo painel', gl), mk, t.kind === 'cron' && field('Agenda (cron)', sched), dp, t.needs_db && h('p', { class: 'muted' }, `Um banco ${t.needs_db} será criado e ligado (variável DATABASE_URL).`), h('p', { class: 'muted' }, 'Com GitHub ou GitLab, o painel precisa do token com permissão de escrita (menu GitHub e GitLab).')),
      async () => { const r = await act(() => api('POST', `/api/starters/${t.id}/create`, { name: name.value, github_repo: gh.value, gitlab_repo: gl.value, create_repo: mkI.checked, schedule: sched.value, deploy: dpI.checked }), 'Aplicação criada'); if (!r) return false; go(r.deployment ? `#/apps/${r.app_id}/pipelines/${r.deployment}` : '#/apps/' + r.app_id); }, 'Criar'); };
  return h('div', { class: 'card', style: 'margin-bottom:14px' }, h('h2', {}, 'Começar de um projeto pronto (um clique)'), h('p', { class: 'muted' }, 'Código inicial, Dockerfile com boas práticas e pipeline (terabits.toml) já configurados — o painel cria o repositório, a aplicação e publica.'),
    h('div', { class: 'grid g3' }, list.map(t => h('div', { class: 'card tpl' }, h('div', { class: 'row' }, h('b', {}, t.name), badge(t.kind === 'web' ? 'success' : 'warning', KIND[t.kind])), h('div', { class: 'muted' }, t.stack), h('p', { style: 'margin:8px 0' }, t.desc),
      h('div', { class: 'row' }, can('dev') && h('button', { class: 'btn pri sm', onclick: () => open(t) }, 'Usar este modelo'), h('button', { class: 'btn sm', onclick: () => download(`/api/starters/${t.id}/zip`, `${t.id}.zip`) }, 'Baixar ZIP'))))));
};

// ================================================================== CLIENTES, STATUS PÚBLICO, USO
async function viewClients() {
  const [cs, apps] = await Promise.all([api('GET', '/api/clients'), api('GET', '/api/apps')]);
  const edit = (c) => { const f = {}, picks = apps.filter(a => !a.preview_of).map(a => { const i = h('input', { type: 'checkbox', checked: c && c.apps.some(x => x.id === a.id), style: 'width:auto' }); i.dataset.id = a.id; return h('label', { class: 'row', style: 'margin:0;color:inherit' }, i, a.name); });
    const [pub, pubI] = chk('Página de status pública ligada', c ? c.status_public : true);
    modal(c ? 'Editar ' + c.name : 'Novo cliente', h('div', {}, h('div', { class: 'form' }, field('Nome', f.name = h('input', { value: c ? c.name : '' })), field('Título na página de status', f.title = h('input', { value: c ? c.title : '', placeholder: 'igual ao nome' })),
        field('Preço por CPU-hora (R$)', f.price_cpu_h = h('input', { type: 'number', step: '0.0001', value: c ? c.price_cpu_h : 0 })), field('Preço por GB-hora de memória (R$)', f.price_gb_h = h('input', { type: 'number', step: '0.0001', value: c ? c.price_gb_h : 0 })), field('Preço por GB de backup (R$)', f.price_backup_gb = h('input', { type: 'number', step: '0.0001', value: c ? c.price_backup_gb : 0 }))),
      h('h3', { style: 'margin-top:12px' }, 'Aplicações deste cliente'), h('div', {}, picks), pub),
      async () => { const b = { name: f.name.value, title: f.title.value, price_cpu_h: Number(f.price_cpu_h.value), price_gb_h: Number(f.price_gb_h.value), price_backup_gb: Number(f.price_backup_gb.value), status_public: pubI.checked };
        let r = c ? await act(() => api('PUT', '/api/clients/' + c.id, { ...b, apps: picks.map(l => l.querySelector('input')).filter(i => i.checked).map(i => Number(i.dataset.id)) }), 'Salvo') : await act(() => api('POST', '/api/clients', b), 'Cliente criado');
        if (!r) return false; if (!c) await api('PUT', '/api/clients/' + r.id, { apps: picks.map(l => l.querySelector('input')).filter(i => i.checked).map(i => Number(i.dataset.id)) }).catch(() => {}); render(); }, 'Salvar'); };
  const periods = [['30', 'Últimos 30 dias'], ['mes', 'Mês atual'], ['ant', 'Mês anterior']];
  const range = (p) => { const now = new Date(), end = now.getTime() / 1000; if (p === 'mes') return [new Date(now.getFullYear(), now.getMonth(), 1).getTime() / 1000, end]; if (p === 'ant') return [new Date(now.getFullYear(), now.getMonth() - 1, 1).getTime() / 1000, new Date(now.getFullYear(), now.getMonth(), 1).getTime() / 1000]; return [end - 30 * 86400, end]; };
  const card = (c) => { const out = h('div', {}), per = sel(periods, '30'), full = location.origin + c.status_path;
    const load = async () => { const [s, e] = range(per.value), r = await act(() => api('GET', `/api/clients/${c.id}/usage?start=${s}&end=${e}`)); if (!r) return;
      fill(out, h('table', { style: 'margin-top:10px' }, h('thead', {}, h('tr', {}, ['Aplicação', 'Disponib.', 'CPU média', 'Memória média', 'CPU-horas', 'GB-horas', 'Deploys'].map(x => h('th', {}, x)))),
        h('tbody', {}, r.apps.map(a => h('tr', {}, h('td', {}, a.app, h('span', { class: 'muted' }, ' ' + a.kind)), h('td', {}, a.uptime_pct == null ? '—' : a.uptime_pct + '%'), h('td', {}, a.avg_cpu_pct + '%'), h('td', {}, Math.round(a.avg_mem_mb) + ' MB'), h('td', {}, a.cpu_hours), h('td', {}, a.gb_hours), h('td', {}, a.deploys))))),
        h('div', { class: 'row', style: 'gap:22px;margin-top:10px;flex-wrap:wrap' }, h('div', {}, h('div', { class: 'muted' }, 'CPU'), h('b', {}, money(r.cost.cpu))), h('div', {}, h('div', { class: 'muted' }, 'Memória'), h('b', {}, money(r.cost.memory))), h('div', {}, h('div', { class: 'muted' }, 'Backups (' + r.totals.backup_gb + ' GB)'), h('b', {}, money(r.cost.backup))), h('div', {}, h('div', { class: 'muted' }, 'Total do período'), h('b', { style: 'font-size:20px' }, money(r.cost.total))),
          h('button', { class: 'btn sm right', onclick: () => download(`/api/clients/${c.id}/usage.csv?start=${s}&end=${e}`, `uso-${c.slug}.csv`) }, '⬇ CSV para cobrança')), h('p', { class: 'muted', style: 'font-size:12px' }, r.note)); };
    return h('div', { class: 'card' }, h('div', { class: 'row' }, h('h2', { style: 'margin:0' }, c.name), badge(c.status_public ? 'success' : 'skipped', c.status_public ? 'status público' : 'status desligado'), h('span', { class: 'muted' }, c.apps.map(a => a.name).join(', ') || 'sem aplicações'), can('admin') && h('button', { class: 'btn sm right', onclick: () => edit(c) }, 'Editar')),
      c.status_public && h('div', { class: 'row', style: 'margin:10px 0;flex-wrap:wrap' }, h('a', { class: 'btn sm', href: c.status_path, target: '_blank', rel: 'noopener' }, 'Abrir página de status'), h('input', { readonly: true, value: c.status_url || full, style: 'flex:1;min-width:220px', onfocus: (e) => e.target.select() }), h('button', { class: 'btn sm', onclick: () => { navigator.clipboard && navigator.clipboard.writeText(c.status_url || full); toast('Link copiado'); } }, 'Copiar'),
        can('admin') && h('button', { class: 'btn sm', onclick: async () => { if (confirm('Gerar um link novo? O link atual deixa de funcionar.') && await act(() => api('POST', `/api/clients/${c.id}/rotate`), 'Link renovado')) render(); } }, 'Renovar link')),
      h('div', { class: 'row' }, h('b', {}, 'Relatório de uso'), (per.style.width = 'auto', per), btn('Gerar', load, 'sm pri')), out); };
  const node = h('div', {}, head('Clientes', 'Status público e relatório de uso por cliente', can('admin') && h('button', { class: 'btn pri', onclick: () => edit(null) }, '+ Novo cliente')),
    cs.length ? h('div', { class: 'grid' }, cs.map(card)) : empty('Nenhum cliente ainda. Crie um e associe as aplicações dele.'), h('p', { class: 'muted' }, 'A página pública mostra só o nome das aplicações, se estão no ar, a disponibilidade de 30 dias e incidentes — nunca endereços, versões, logs ou variáveis. Quem tem o link pode ver; renove o link se ele vazar.'));
  return { node };
}
EXTRA.views.clients = viewClients;

// ================================================================== AÇÃO POR LINK (aprovar / rollback vindos de notificações)
async function viewAction(parts) {
  const token = decodeURIComponent(parts.slice(1).join('/')); let info;
  try { info = await api('GET', '/api/actions/preview?token=' + encodeURIComponent(token)); } catch (e) { return { node: h('div', { class: 'card', style: 'max-width:560px;margin:40px auto' }, h('h2', {}, 'Link inválido ou expirado'), h('p', {}, e.message), h('a', { class: 'btn', href: '#/' }, 'Ir para o painel')) }; }
  const icon_ = '', result = h('div', {});
  const node = h('div', { class: 'card', style: 'max-width:620px;margin:40px auto' }, h('h2', {}, `${info.label}`), kv({ Aplicação: info.app, Pipeline: '#' + info.deployment, Commit: (info.commit || '') + (info.message ? ' — ' + info.message : '') }),
    info.checks && h('div', { style: 'margin-top:12px' }, h('h3', {}, 'Verificações do rollback'), h('ul', {}, info.checks.map(c => h('li', {}, (c.level === 'ok' ? '✔ ' : c.level === 'warn' ? '⚠ ' : '✘ ') + c.title + (c.detail ? ' — ' + c.detail : ''))))),
    info.can ? h('div', { class: 'row', style: 'margin-top:16px' }, btn('Confirmar: ' + info.label, async () => { const r = await act(() => api('POST', '/api/actions/execute', { token }), 'Feito'); if (r) { fill(result, h('p', { class: 'card okbox' }, r.message || 'Ação executada.'), h('a', { class: 'btn', href: `#/apps/${info.app_id}/pipelines${r.deployment ? '/' + r.deployment : ''}` }, 'Abrir pipeline')); } }, info.action === 'reject' ? 'dan' : 'pri'), h('a', { class: 'btn', href: '#/' }, 'Cancelar'))
      : h('div', { class: 'card warnbox', style: 'margin-top:16px' }, h('b', {}, 'Não é possível executar: '), info.reason, h('div', { style: 'margin-top:10px' }, h('a', { class: 'btn', href: `#/apps/${info.app_id}/pipelines/${info.deployment}` }, 'Ver pipeline'))), result,
    h('p', { class: 'muted', style: 'font-size:12px;margin-top:14px' }, 'Abrir o link não executa nada: a ação só acontece quando você confirma, com seu perfil de acesso e uma única vez.'));
  return { node };
}
EXTRA.views.action = viewAction;
})();
