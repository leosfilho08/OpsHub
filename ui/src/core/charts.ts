/* Gráficos em SVG, sem bibliotecas. */
import { svg } from './dom';
import { num } from './format';

const TALL = 120, // altura fixa; a largura acompanha o espaço disponível
  LOW = 72;

/** SVG redesenhado na largura real do cartão: esticar o desenho pronto deformaria os números dos eixos. */
function responsive(draw, H = TALL) {
  const el = svg('svg', { class: 'chart' + (H === LOW ? ' low' : '') });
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
/** `low`: gráfico baixo, para quando há vários lado a lado. */
const chart = (points, key, o: Record<string, any> = {}) => responsive(W => chartAt(points, key, o, W), o.low ? LOW : TALL);

function barsAt(days, W) {
  const H = TALL,
    max = Math.max(1, ...days.map(d => d.ok + d.failed)),
    bw = (W - 30) / days.length,
    el: SVGElement[] = [];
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
  const H = o.low ? LOW : TALL,
    pl = 34,
    pb = o.low ? 8 : 16,
    pt = 8;
  if (!points.length) return [svg('text', { x: 8, y: H / 2 }, 'sem dados ainda (a cada ~15 s)')];
  const el: SVGElement[] = [];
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

function spark(points, key, color?) {
  const line = chartAt(points, key, { color }, 600).pop(); // só a linha, sem eixos nem área; pode esticar à vontade
  const c = svg('svg', { class: 'spark', viewBox: `0 0 600 ${TALL}`, preserveAspectRatio: 'none' });
  c.append(line!);
  return c;
}

/** Colunas empilhadas por hora. `say` diz em palavras o que a coluna mostra, para a dica do mouse. */
const stacked = (points, colors: string[], say) => responsive(W => stackedAt(points, colors, say, W));

function stackedAt(points, colors, say, W) {
  const H = TALL,
    left = 34,
    foot = 16,
    top = Math.max(1, ...points.map(p => p.parts.reduce((a, b) => a + b, 0))),
    step = (W - left - 6) / points.length,
    gap = step > 8 ? 2 : step > 3 ? 1 : 0,
    tall = H - foot - 10,
    el: SVGElement[] = [];
  for (const f of [0, 0.5, 1]) {
    const y = 10 + tall * (1 - f);
    if (f !== 0.5 || top > 1)
      el.push(svg('line', { x1: left, x2: W - 6, y1: y, y2: y }), svg('text', { x: 2, y: y + 3 }, num(top * f, top < 10 ? 1 : 0)));
  }
  const every = Math.ceil(70 / step);
  points.forEach((p, i) => {
    const x = left + i * step;
    let y = 10 + tall;
    p.parts.forEach((v, k) => {
      if (!v) return;
      const high = Math.max(1, (tall * v) / top);
      y -= high;
      el.push(svg('rect', { x: x + gap / 2, y, width: Math.max(1, step - gap), height: high, fill: colors[k] }));
    });
    // a coluna inteira responde ao mouse, mesmo a que não tem quase nada desenhado
    el.push(svg('rect', { x, y: 0, width: step, height: H - foot, fill: 'transparent' }, svg('title', {}, say(p))));
    if (i % every === 0) {
      const at = new Date(p.ts * 1000);
      el.push(
        svg(
          'text',
          { x, y: H - 3 },
          points.length > 24 ? at.toLocaleDateString('pt-BR', { day: '2-digit', month: '2-digit' }) : at.getHours() + 'h',
        ),
      );
    }
  });
  return el;
}

export { bars, chart, spark, stacked };
