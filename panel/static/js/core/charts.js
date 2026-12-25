/* Gráficos em SVG, sem bibliotecas. */
import { svg } from './dom.js';
import { num } from './format.js';

const H = 120; // altura fixa; a largura acompanha o espaço disponível

/** SVG redesenhado na largura real do cartão: esticar o desenho pronto deformaria os números dos eixos. */
function responsive(draw) {
  const el = svg('svg', { class: 'chart' });
  const paint = W => {
    el.setAttribute('viewBox', `0 0 ${W} ${H}`);
    el.replaceChildren(...draw(W));
  };
  paint(600);
  new ResizeObserver(([e]) => {
    const W = Math.round(e.contentRect.width);
    if (W > 0 && el.getAttribute('viewBox') !== `0 0 ${W} ${H}`) paint(W);
  }).observe(el);
  return el;
}

const bars = days => responsive(W => barsAt(days, W));
const chart = (points, key, o = {}) => responsive(W => chartAt(points, key, o, W));

function barsAt(days, W) {
  const max = Math.max(1, ...days.map(d => d.ok + d.failed)),
    bw = (W - 30) / days.length,
    el = [];
  days.forEach((d, i) => {
    const x = 26 + i * bw,
      hh = ((H - 22) * d.ok) / max,
      hf = ((H - 22) * d.failed) / max;
    el.push(
      svg('rect', { x: x + 2, y: H - 14 - hh, width: bw - 4, height: hh, fill: 'var(--green)', rx: 2 }),
      svg('rect', { x: x + 2, y: H - 14 - hh - hf, width: bw - 4, height: hf, fill: 'var(--red)', rx: 2 }),
    );
    if (i % (bw < 14 ? 4 : 2) === 0) el.push(svg('text', { x: x + 2, y: H - 2 }, d.day.slice(8)));
  });
  el.push(svg('text', { x: 2, y: 12 }, String(max)));
  return el;
}

function chartAt(points, key, o, W) {
  const pl = 34,
    pb = 16,
    pt = 8;
  if (!points.length) return [svg('text', { x: 8, y: 60 }, 'sem dados ainda (a cada ~15 s)')];
  const el = [];
  const vals = points.map(p => p[key] || 0),
    max = o.max || Math.max(1, ...vals) * 1.15;
  const t0 = points[0].ts,
    t1 = Math.max(points[points.length - 1].ts, t0 + 1), // uma medida só não pode virar divisão por zero
    span = Math.max(1, t1 - t0);
  const X = t => pl + ((t - t0) / span) * (W - pl - 6),
    Y = v => pt + (1 - v / max) * (H - pt - pb);
  for (const f of [0, 0.5, 1]) {
    el.push(
      svg('line', { x1: pl, x2: W - 6, y1: Y(max * f), y2: Y(max * f) }),
      svg('text', { x: 2, y: Y(max * f) + 3 }, num(max * f, max < 10 ? 1 : 0) + (o.unit || '')),
    );
  }
  const d = points.map((p, i) => (i ? 'L' : 'M') + X(p.ts).toFixed(1) + ' ' + Y(p[key] || 0).toFixed(1)).join(' ');
  el.push(
    svg('path', {
      d: d + ` L${X(points[points.length - 1].ts)} ${H - pb} L${X(t0)} ${H - pb} Z`,
      fill: o.color || 'var(--acc-i)',
      'fill-opacity': 0.1,
    }),
    svg('path', { d, fill: 'none', stroke: o.color || 'var(--acc-i)', 'stroke-width': 1.5, 'vector-effect': 'non-scaling-stroke' }),
  );
  return el;
}

function spark(points, key, color) {
  const line = chartAt(points.slice(-40), key, { color }, 600).pop(); // só a linha, sem eixos nem área; pode esticar à vontade
  const c = svg('svg', { class: 'spark', viewBox: `0 0 600 ${H}`, preserveAspectRatio: 'none' });
  c.append(line);
  return c;
}

export { bars, chart, spark };
