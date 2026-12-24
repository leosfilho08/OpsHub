/* Diagrama interativo da plataforma. */
import { act, api } from '../core/api.js';
import { fill, h, svg } from '../core/dom.js';
import { hasUrl } from '../core/format.js';
import { IC } from '../core/icons.js';
import { render } from '../core/router.js';
import { EXTRA, can } from '../core/state.js';
import { ask, btn, chk, field, head, kv, sel, toast } from '../core/ui.js';

const DK = {
  repo: ['Repositório', '#8E8E93', 'M6 3v12 M18 9a3 3 0 1 0 0-6 3 3 0 0 0 0 6z M6 21a3 3 0 1 0 0-6 3 3 0 0 0 0 6z M18 9a9 9 0 0 1-9 9'],
  app: ['Aplicação', '#0FB5A0', IC['#/apps']],
  db: ['Banco', '#0A84FF', IC['#/databases']],
  server: ['Servidor', '#BF5AF2', IC['#/servers']],
  proxy: ['Proxy', '#FF9F0A', IC['#/security']],
  container: ['Container', '#8E8E93', IC['#/docker']],
  monitoring: ['Monitoramento', '#FF453A', IC['#/monitoring']],
  panel: ['Painel', '#0FB5A0', IC['#/']],
};

const NW = 210,
  NH = 64;

const TYPE_LABEL = { web: 'Web', worker: 'Worker', cron: 'Cron', compose: 'Compose' };

DK.infra = ['Infraestrutura', '#5E5CE6', IC['#/infra']];

const EC = {
  deploy: '#8E8E93',
  http: '#FF9F0A',
  data: '#0A84FF',
  runs: '#BF5AF2',
  metrics: '#FF453A',
  preview: '#30D158',
  provision: '#5E5CE6',
};

const EDGE_HELP = {
  deploy: 'Pipeline: o código do repositório vira a aplicação',
  http: 'Domínio publicado no proxy HTTPS',
  data: 'A aplicação usa este banco (variável de ambiente injetada)',
  runs: 'A aplicação executa neste servidor',
  metrics: 'O Prometheus coleta métricas do painel',
  preview: 'Ambiente temporário criado a partir de um Pull Request',
  provision: 'Servidor criado pelo OpenTofu/Terraform',
};

const FILTERS = [
  ['app', 'Aplicações'],
  ['db', 'Bancos'],
  ['server', 'Servidores'],
  ['infra', 'Infraestrutura'],
  ['repo', 'Repositórios'],
  ['ext', 'Containers externos'],
];

async function viewDiagram() {
  const g = await api('GET', '/api/diagram');
  const store = (k, d) => {
    try {
      return JSON.parse(sessionStorage.getItem(k)) ?? d;
    } catch {
      return d;
    }
  };
  const hadView = !!sessionStorage.getItem('tb_dgview'),
    view = store('tb_dgview', { x: 20, y: 20, k: 1 });
  const off = new Set(store('tb_dgoff', ['ext']));
  let query = '',
    selected = sessionStorage.getItem('tb_dgsel');
  const all = g.nodes,
    byAll = Object.fromEntries(all.map(n => [n.id, n]));
  const isOn = n => !off.has(n.external ? 'ext' : n.kind) && (!query || (n.label + ' ' + n.sub).toLowerCase().includes(query));
  const nodes = all.filter(isOn),
    byId = Object.fromEntries(nodes.map(n => [n.id, n])),
    edges = g.edges.filter(e => byId[e.from] && byId[e.to]);
  const COL = { infra: 0, repo: 1, proxy: 2, app: 3, db: 4, server: 5, container: 6, monitoring: 6, panel: 6 },
    rows = {};
  const used = [...new Set(all.filter(n => n.x == null).map(n => COL[n.kind] ?? 3))].sort((a, b) => a - b);
  all.forEach(n => {
    if (n.x == null) {
      const c = COL[n.kind] ?? 3;
      rows[c] = rows[c] || 0;
      n.x = used.indexOf(c) * 270;
      n.y = rows[c]++ * 90;
    }
  });
  const wrap = h('div', { class: 'dg', tabindex: 0 }),
    stage = h('div', { class: 'dg-stage' }),
    svgE = svg('svg', { class: 'dg-edges' });
  svgE.append(
    svg(
      'defs',
      {},
      svg(
        'marker',
        { id: 'arr', viewBox: '0 0 10 10', refX: 9, refY: 5, markerWidth: 7, markerHeight: 7, orient: 'auto-start-reverse' },
        svg('path', { d: 'M0 0L10 5L0 10z', fill: 'currentColor' }),
      ),
    ),
  );
  stage.append(svgE);
  wrap.append(stage);
  const dirty = new Set();
  let saveT = null;
  const persist = () => {
    clearTimeout(saveT);
    saveT = setTimeout(async () => {
      if (!can('dev') || !dirty.size) return;
      const body = {};
      dirty.forEach(id => (body[id] = { x: byAll[id].x, y: byAll[id].y }));
      dirty.clear();
      await api('PUT', '/api/diagram', { positions: body }).catch(() => {});
    }, 500);
  };
  const apply = () => {
    stage.style.transform = `translate(${view.x}px,${view.y}px) scale(${view.k})`;
    sessionStorage.setItem('tb_dgview', JSON.stringify(view));
  };
  const path = (a, b) => {
    const x1 = a.x + NW,
      y1 = a.y + NH / 2,
      x2 = b.x,
      y2 = b.y + NH / 2,
      dx = Math.max(50, Math.abs(x2 - x1) / 2);
    return `M${x1} ${y1} C${x1 + dx} ${y1},${x2 - dx} ${y2},${x2} ${y2}`;
  };
  const edgeEls = [],
    nodeEls = {};
  const drawEdges = () =>
    edgeEls.forEach(e => {
      const a = byId[e.e.from],
        b = byId[e.e.to];
      e.p.setAttribute('d', path(a, b));
      e.t.setAttribute('x', (a.x + NW + b.x) / 2);
      e.t.setAttribute('y', (a.y + b.y + NH) / 2 - 6);
    });
  const insp = h('aside', { class: 'dg-insp' });

  // ligações: clique explica o que a linha significa; as de banco podem ser removidas
  edges.forEach(e => {
    const p = svg('path', {
        class: 'dg-edge ' + e.kind + (e.removable ? ' rem' : ''),
        fill: 'none',
        'marker-end': 'url(#arr)',
        style: `color:${EC[e.kind] || '#8E8E93'}`,
      }),
      t = svg('text', { class: 'dg-elabel', 'text-anchor': 'middle' });
    t.textContent = e.label;
    const tip = svg('title', {});
    tip.textContent = (EDGE_HELP[e.kind] || '') + (e.removable ? ' — clique para desvincular' : '');
    p.append(tip);
    p.onclick = async () => {
      if (!e.removable) return toast(EDGE_HELP[e.kind] || 'Ligação automática');
      if (!can('dev')) return toast('Sem permissão', true);
      const [a, d] = [e.from.split(':')[1], e.to.split(':')[1]];
      if (
        (await ask(
          `Desvincular o banco ${byId[e.to].label} de ${byId[e.from].label}? A aplicação perde a variável de conexão no próximo deploy.`,
        )) &&
        (await act(() => api('DELETE', `/api/apps/${a}/databases/${d}`), 'Desvinculado'))
      )
        render();
    };
    svgE.append(p, t);
    edgeEls.push({ e, p, t });
  });

  // ---------- inspetor
  const highlight = id => {
    selected = id;
    if (id) sessionStorage.setItem('tb_dgsel', id);
    else sessionStorage.removeItem('tb_dgsel');
    wrap.classList.toggle('has-sel', !!id);
    const near = new Set(id ? [id, ...(byAll[id]?.links || []).map(l => l.id)] : []);
    Object.entries(nodeEls).forEach(([k, el]) => {
      el.classList.toggle('sel', k === id);
      el.classList.toggle('dim', !!id && !near.has(k));
    });
    edgeEls.forEach(x => {
      const on = !id || x.e.from === id || x.e.to === id;
      x.p.style.opacity = on ? '' : '.15';
      x.t.style.opacity = on ? '' : '.15';
    });
  };
  const integ = n => {
    const I = Object.fromEntries((g.integrations || []).map(i => [i.id, i])),
      out = [];
    if (n.kind === 'app' && !n.preview) {
      const c = n.cfg || {};
      out.push([true, 'Repositório', 'branch ' + (n.detail.Branch || '')]);
      out.push([I.github?.ok, 'GitHub (CI, status, previews)', I.github?.ok ? 'token configurado' : 'sem token — configure em GitHub']);
      out.push([
        n.last ? n.last.status === 'success' : null,
        'Pipeline',
        n.last ? `#${n.last.id} ${n.last.status} (${n.last.sha})` : 'nunca executou — clique em Deploy',
      ]);
      if (hasUrl(c)) out.push([c.domain ? !!I.proxy?.ok : null, 'Domínio e HTTPS', c.domain || 'sem domínio (acesso só pela porta local)']);
      out.push([I.monitoring?.ok, 'Monitoramento', I.monitoring?.detail || '']);
      out.push([I.notify?.ok, 'Notificações', I.notify?.detail || '']);
      out.push([
        (n.links || []).some(l => l.kind === 'data') ? true : null,
        'Banco de dados',
        (n.links || [])
          .filter(l => l.kind === 'data')
          .map(l => l.label)
          .join(', ') || 'nenhum vinculado',
      ]);
    } else if (n.kind === 'db')
      out.push(
        [n.status === 'ok', 'Container do banco', n.status === 'ok' ? 'em execução' : 'parado'],
        [I.monitoring?.ok, 'Monitoramento', I.monitoring?.detail || ''],
        [n.detail['Último backup'] !== 'nunca', 'Backup', n.detail['Último backup']],
      );
    else if (n.kind === 'infra') out.push([!!I.infra?.ok, 'OpenTofu/Terraform', I.infra?.detail || '']);
    return out;
  };
  const actions = n => {
    const A = [];
    const L = (t, hh, cls) => A.push(h('a', { class: 'btn sm ' + (cls || ''), href: hh }, t));
    const P = (t, path_, body, msg, cls) =>
      A.push(
        btn(
          t,
          async () => {
            if (await act(() => api('POST', path_, body), msg)) render();
          },
          'sm ' + (cls || ''),
        ),
      );
    if (n.kind === 'app') {
      if (can('dev') && n.app_type !== 'cron') {
        P('Deploy agora', `/api/apps/${n.ref}/deploy`, undefined, 'Pipeline iniciado', 'pri');
        if (n.last) P('Reiniciar', `/api/apps/${n.ref}/restart`, undefined, 'Reiniciado');
      }
      if (can('dev') && n.app_type === 'cron') P('Executar agora', `/api/apps/${n.ref}/jobs/run`, undefined, 'Execução iniciada');
      L('Pipelines', `#/apps/${n.ref}/pipelines`);
      L('Versões e rollback', `#/apps/${n.ref}/versions`);
      L('Logs', `#/apps/${n.ref}/logs`);
      L('Configuração completa', `#/apps/${n.ref}/config`);
      if (n.app_type === 'web') L('Previews', `#/apps/${n.ref}/previews`);
    } else if (n.kind === 'db') {
      L('Abrir bancos', '#/databases');
      if (can('dev')) {
        P('Backup agora', `/api/databases/${n.ref}/backup`, undefined, 'Backup criado');
        P('Reiniciar', `/api/databases/${n.ref}/action`, { action: 'restart' }, 'Reiniciado');
      }
    } else if (n.kind === 'repo') L('Configurar origem e pipeline', `#/apps/${n.ref}/flow`);
    else if (n.kind === 'server') L('Gerenciar servidores', '#/servers');
    else if (n.kind === 'infra') L('Abrir infraestrutura', `#/infra/${n.ref}`);
    else if (n.kind === 'container') {
      L('Containers', '#/docker');
      if (can('dev')) {
        const name = n.id.slice(4),
          url = `/api/docker/${encodeURIComponent(name)}/action`;
        P(n.status === 'paused' ? 'Retomar' : 'Pausar', url, { action: n.status === 'paused' ? 'unpause' : 'pause' }, 'Ok');
        P('Parar', url, { action: 'stop' }, 'Parado', 'dan');
      }
    } else if (n.kind === 'monitoring') {
      L('Monitoramento', '#/monitoring');
      L('Verificações', '#/checks');
    } else if (n.kind === 'proxy') L('Domínios e HTTPS', '#/settings/plataforma');
    return A;
  };
  const quick = n => {
    if (n.kind !== 'app' || n.preview || !can('dev')) return null;
    const c = n.cfg || {},
      f = {};
    const rows = [];
    if (c.kind === 'web') {
      rows.push(
        field('Domínio', (f.domain = h('input', { value: c.domain || '', placeholder: 'app.empresa.com.br' }))),
        field('Porta do container', (f.container_port = h('input', { type: 'number', value: c.container_port }))),
        field('Health check', (f.health_path = h('input', { value: c.health_path }))),
        field(
          'Estratégia de deploy',
          (f.strategy = sel(
            [
              ['rolling', 'Rolling (padrão)'],
              ['canary', 'Canário (troca gradual)'],
              ['bluegreen', 'Blue-green'],
            ],
            c.strategy,
          )),
        ),
      );
    } else if (c.kind === 'cron') rows.push(field('Agenda (cron)', (f.schedule = h('input', { value: c.schedule || '', class: 'mono' }))));
    const [al, ai] = chk('Deploy automático a cada commit', c.auto_deploy);
    return h(
      'div',
      { class: 'dg-sec' },
      h('h4', {}, 'Configuração rápida'),
      h('div', { class: 'form one' }, ...rows),
      al,
      btn(
        'Salvar',
        async () => {
          const b = { auto_deploy: ai.checked };
          for (const [k, e] of Object.entries(f)) b[k] = k === 'container_port' ? Number(e.value) : e.value;
          if (await act(() => api('PATCH', `/api/apps/${n.ref}`, b), 'Salvo — vale no próximo deploy')) render();
        },
        'pri sm',
      ),
    );
  };
  const showInsp = n => {
    highlight(n.id);
    insp.classList.add('open');
    const [kl, color, d] = DK[n.kind] || DK.container,
      ints = integ(n);
    const statusTxt =
      { ok: 'saudável', bad: 'com problema', running: 'executando', paused: 'pausado', new: 'ainda não publicada' }[n.status] || n.status;
    fill(
      insp,
      h(
        'div',
        { class: 'dg-ih', style: `--c:${color}` },
        h(
          'div',
          { class: 'dg-ic' },
          svg(
            'svg',
            {
              viewBox: '0 0 24 24',
              width: 20,
              height: 20,
              fill: 'none',
              stroke: 'currentColor',
              'stroke-width': 1.8,
              'stroke-linecap': 'round',
              'stroke-linejoin': 'round',
            },
            svg('path', { d }),
          ),
        ),
        h(
          'div',
          { class: 'grow' },
          h('b', {}, n.label),
          h('div', { class: 'muted' }, kl + (n.app_type ? ' · ' + TYPE_LABEL[n.app_type] : '') + (n.preview ? ' · preview' : '')),
        ),
        h(
          'button',
          {
            class: 'btn sm',
            'aria-label': 'Fechar',
            onclick: () => {
              highlight(null);
              insp.classList.remove('open');
            },
          },
          '✕',
        ),
      ),
      h(
        'div',
        { class: 'row', style: 'margin:4px 0 10px' },
        h('span', { class: 'dot ' + (n.status === 'ok' ? 'ok' : n.status === 'running' ? 'run' : n.status === 'bad' ? 'bad' : '') }),
        statusTxt,
        h('span', { class: 'muted' }, ' · ' + n.sub),
      ),
      n.detail && h('div', { class: 'dg-sec' }, h('h4', {}, 'Detalhes'), kv(n.detail)),
      ints.length
        ? h(
            'div',
            { class: 'dg-sec' },
            h('h4', {}, 'Integrações'),
            h(
              'ul',
              { class: 'dg-int' },
              ints.map(([ok, t, dd]) =>
                h(
                  'li',
                  {},
                  h('i', { class: ok === true ? 'y' : ok === false ? 'n' : 'u' }, ok === true ? '✔' : ok === false ? '✘' : '○'),
                  h('div', {}, h('b', {}, t), h('div', { class: 'muted' }, dd || '')),
                ),
              ),
            ),
            h('div', { class: 'muted', style: 'font-size:11px' }, '✔ integrado e funcionando · ✘ com problema · ○ não configurado'),
          )
        : null,
      quick(n),
      h('div', { class: 'dg-sec' }, h('h4', {}, 'Ações'), h('div', { class: 'row', style: 'flex-wrap:wrap' }, ...actions(n))),
      (n.links || []).length
        ? h(
            'div',
            { class: 'dg-sec' },
            h('h4', {}, 'Ligado a'),
            h(
              'ul',
              { class: 'dg-links' },
              n.links.map(l =>
                h(
                  'li',
                  {},
                  h(
                    'a',
                    {
                      href: '#',
                      onclick: e => {
                        e.preventDefault();
                        const t = byAll[l.id];
                        if (t && byId[l.id]) {
                          center(t);
                          showInsp(t);
                        } else toast('Bloco oculto pelos filtros');
                      },
                    },
                    l.label,
                  ),
                  h('span', { class: 'muted' }, ` · ${l.dir === 'out' ? '→' : '←'} ${l.text || l.kind}`),
                ),
              ),
            ),
          )
        : null,
    );
  };
  const center = n => {
    const r = wrap.getBoundingClientRect();
    view.x = r.width / 2 - (n.x + NW / 2) * view.k - (window.innerWidth > 900 ? 150 : 0);
    view.y = r.height / 2 - (n.y + NH / 2) * view.k;
    apply();
  };

  // ---------- blocos
  nodes.forEach(n => {
    const [kl, color, d] = DK[n.kind] || DK.container;
    const el = h(
      'div',
      {
        class: 'dg-node st-' + n.status + (n.preview ? ' prev' : ''),
        'data-id': n.id,
        title: `${n.label} — ${kl}. Clique para ver detalhes e configurar.`,
        style: `left:${n.x}px;top:${n.y}px;width:${NW}px;height:${NH}px;--c:${color}`,
      },
      h(
        'div',
        { class: 'dg-ic' },
        svg(
          'svg',
          {
            viewBox: '0 0 24 24',
            width: 20,
            height: 20,
            fill: 'none',
            stroke: 'currentColor',
            'stroke-width': 1.8,
            'stroke-linecap': 'round',
            'stroke-linejoin': 'round',
          },
          svg('path', { d }),
        ),
      ),
      h('div', { class: 'dg-t' }, h('div', { class: 'dg-n' }, n.label), h('div', { class: 'dg-s' }, n.sub)),
      n.app_type && n.app_type !== 'web' && h('span', { class: 'dg-tag' }, TYPE_LABEL[n.app_type]),
      h('span', { class: 'dg-dot' }),
      n.kind === 'app' &&
        n.app_type === 'web' &&
        can('dev') &&
        h('span', { class: 'dg-port out', title: 'Arraste até um banco para vincular' }),
      n.kind === 'db' && h('span', { class: 'dg-port in' }),
    );
    nodeEls[n.id] = el;
    stage.append(el);
    el.addEventListener('pointerdown', ev => {
      if (ev.target.classList.contains('dg-port')) {
        if (!ev.target.classList.contains('out')) return;
        ev.stopPropagation();
        ev.preventDefault();
        const tmp = svg('path', { class: 'dg-edge data tmp', fill: 'none', style: 'color:#0A84FF' });
        svgE.append(tmp);
        const mv = e => {
          const r = stage.getBoundingClientRect(),
            x = (e.clientX - r.left) / view.k,
            y = (e.clientY - r.top) / view.k;
          tmp.setAttribute('d', path(n, { x, y: y - NH / 2 }));
          wrap
            .querySelectorAll('.dg-node')
            .forEach(x2 => x2.classList.toggle('drop', x2.dataset.id.startsWith('db:') && x2.matches(':hover')));
        };
        const up = async e => {
          window.removeEventListener('pointermove', mv);
          window.removeEventListener('pointerup', up);
          tmp.remove();
          wrap.querySelectorAll('.drop').forEach(x2 => x2.classList.remove('drop'));
          const t = document
            .elementsFromPoint(e.clientX, e.clientY)
            .find(x2 => x2.classList && x2.classList.contains('dg-node') && x2.dataset.id.startsWith('db:'));
          if (t) {
            const db = byId[t.dataset.id];
            if (edges.find(x2 => x2.from === n.id && x2.to === db.id)) return toast('Já vinculado');
            if (
              await act(
                () => api('POST', `/api/apps/${n.ref}/databases`, { database_id: db.ref }),
                `${n.label} → ${db.label} vinculado. Faça um deploy para aplicar.`,
              )
            )
              render();
          }
        };
        window.addEventListener('pointermove', mv);
        window.addEventListener('pointerup', up);
        return;
      }
      ev.stopPropagation();
      const sx = ev.clientX,
        sy = ev.clientY,
        ox = n.x,
        oy = n.y;
      let moved = false;
      el.setPointerCapture(ev.pointerId);
      const mv = e => {
        const dx = (e.clientX - sx) / view.k,
          dy = (e.clientY - sy) / view.k;
        if (Math.abs(dx) + Math.abs(dy) > 4) {
          moved = true;
          el.classList.add('drag');
        }
        if (!moved || !can('dev')) return;
        n.x = Math.round(ox + dx);
        n.y = Math.round(oy + dy);
        el.style.left = n.x + 'px';
        el.style.top = n.y + 'px';
        drawEdges();
      };
      const up = () => {
        el.removeEventListener('pointermove', mv);
        el.removeEventListener('pointerup', up);
        el.classList.remove('drag');
        if (moved && can('dev')) {
          dirty.add(n.id);
          persist();
        } else if (!moved) showInsp(n);
      };
      el.addEventListener('pointermove', mv);
      el.addEventListener('pointerup', up);
    });
  });

  // ---------- quadro: mover, zoom, ajustar
  wrap.addEventListener('pointerdown', ev => {
    if (ev.target !== wrap && ev.target !== stage && ev.target.tagName !== 'svg') return;
    const sx = ev.clientX,
      sy = ev.clientY,
      ox = view.x,
      oy = view.y,
      mv0 = { m: false };
    wrap.classList.add('pan');
    const mv = e => {
      if (Math.abs(e.clientX - sx) + Math.abs(e.clientY - sy) > 3) mv0.m = true;
      view.x = ox + e.clientX - sx;
      view.y = oy + e.clientY - sy;
      apply();
    };
    const up = () => {
      window.removeEventListener('pointermove', mv);
      window.removeEventListener('pointerup', up);
      wrap.classList.remove('pan');
      if (!mv0.m) {
        highlight(null);
        insp.classList.remove('open');
        showEmpty();
      }
    };
    window.addEventListener('pointermove', mv);
    window.addEventListener('pointerup', up);
  });
  const zoom = (f, cx, cy) => {
    const k = Math.min(2, Math.max(0.3, view.k * f)),
      r = wrap.getBoundingClientRect();
    cx = cx ?? r.width / 2;
    cy = cy ?? r.height / 2;
    view.x = cx - ((cx - view.x) * k) / view.k;
    view.y = cy - ((cy - view.y) * k) / view.k;
    view.k = k;
    apply();
  };
  wrap.addEventListener(
    'wheel',
    e => {
      e.preventDefault();
      const r = wrap.getBoundingClientRect();
      zoom(e.deltaY < 0 ? 1.1 : 1 / 1.1, e.clientX - r.left, e.clientY - r.top);
    },
    { passive: false },
  );
  const fit = () => {
    if (!nodes.length) return;
    const xs = nodes.map(n => n.x),
      ys = nodes.map(n => n.y),
      minx = Math.min(...xs),
      maxx = Math.max(...xs) + NW,
      miny = Math.min(...ys),
      maxy = Math.max(...ys) + NH,
      r = wrap.getBoundingClientRect();
    const k = Math.min(1.2, Math.max(0.3, Math.min((r.width - 40) / (maxx - minx), (r.height - 130) / (maxy - miny))));
    view.k = k;
    view.x = 20 - minx * k + (r.width - 40 - (maxx - minx) * k) / 2;
    view.y = 70 - miny * k + Math.max(0, (r.height - 110 - (maxy - miny) * k) / 2);
    apply();
  };
  wrap.addEventListener('keydown', e => {
    if (e.key === 'Escape') {
      highlight(null);
      insp.classList.remove('open');
      showEmpty();
    }
    if (e.key === '+') zoom(1.2);
    if (e.key === '-') zoom(1 / 1.2);
    if (e.key === '0') fit();
  });

  // ---------- barra de ferramentas (rotulada) e legenda
  const setOff = (k, v) => {
    v ? off.delete(k) : off.add(k);
    sessionStorage.setItem('tb_dgoff', JSON.stringify([...off]));
    render();
  };
  const search = h('input', {
    type: 'search',
    placeholder: 'Buscar bloco…',
    'aria-label': 'Buscar bloco',
    value: '',
    style: 'width:150px;padding:5px 10px',
  });
  search.oninput = () => {
    const q = search.value.trim().toLowerCase();
    Object.entries(nodeEls).forEach(([id, el]) => {
      const n = byId[id];
      el.classList.toggle('dim', !!q && !(n.label + ' ' + n.sub).toLowerCase().includes(q));
    });
  };
  const bar = h(
    'div',
    { class: 'dg-bar' },
    h('button', { class: 'btn sm', title: 'Aproximar', onclick: () => zoom(1.2) }, '＋'),
    h('button', { class: 'btn sm', title: 'Afastar', onclick: () => zoom(1 / 1.2) }, '－'),
    h('button', { class: 'btn sm', onclick: fit }, '⤢ Ajustar à tela'),
    can('dev') &&
      h(
        'button',
        {
          class: 'btn sm',
          title: 'Volta os blocos para a organização automática',
          onclick: async () => {
            if (await act(() => api('DELETE', '/api/diagram'), 'Reorganizado')) {
              sessionStorage.removeItem('tb_dgview');
              render();
            }
          },
        },
        '↺ Reorganizar',
      ),
    search,
    h(
      'details',
      { class: 'dg-filt' },
      h('summary', { class: 'btn sm' }, 'Filtros'),
      h(
        'div',
        { class: 'dg-fm' },
        FILTERS.map(([k, l]) => {
          const i = h('input', { type: 'checkbox', checked: !off.has(k), style: 'width:auto', onchange: e => setOff(k, e.target.checked) });
          return h('label', { class: 'opt' }, i, l);
        }),
      ),
    ),
  );
  const legend = h(
    'div',
    { class: 'dg-legend' },
    Object.entries({
      deploy: 'pipeline',
      http: 'domínio',
      data: 'banco',
      runs: 'executa em',
      preview: 'preview de PR',
      provision: 'provisionado',
    }).map(([k, t]) => h('span', {}, h('i', { style: `background:${EC[k]}` }), t)),
  );
  const strip = h(
    'div',
    { class: 'dg-strip' },
    (g.integrations || []).map(i =>
      h('a', { href: i.link, class: 'dg-chip ' + (i.ok ? 'ok' : 'off'), title: i.detail }, h('i', {}), i.label, h('small', {}, i.detail)),
    ),
  );
  const showEmpty = () =>
    fill(
      insp,
      h(
        'div',
        { class: 'dg-empty' },
        h('h3', {}, 'Clique em um bloco'),
        h(
          'p',
          { class: 'muted' },
          'O painel lateral mostra o estado real, as integrações (✔ funcionando · ✘ com problema · ○ não configurado), a configuração rápida e as ações.',
        ),
        h(
          'ul',
          { class: 'muted' },
          h('li', {}, 'Arraste um bloco para reorganizar (a posição é salva).'),
          h('li', {}, 'Em aplicações web, puxe a bolinha da direita até um banco para vincular.'),
          h('li', {}, 'Clique numa linha para ver o que ela significa.'),
          h('li', {}, 'Roda do mouse dá zoom; arraste o fundo para mover.'),
        ),
      ),
    );
  showEmpty();
  const node = h(
    'div',
    {},
    head('Diagrama da plataforma', 'Componentes em execução e como se ligam. Clique em um bloco para ver detalhes e ações.'),
    strip,
    h('div', { class: 'dg-layout' }, h('div', { class: 'dg-wrap' }, wrap, bar, legend), insp),
  );
  drawEdges();
  apply();
  if (!hadView) setTimeout(fit, 0);
  if (selected && byId[selected]) setTimeout(() => showInsp(byId[selected]), 0);
  return { node, poll: false };
}

EXTRA.views.diagram = viewDiagram;
