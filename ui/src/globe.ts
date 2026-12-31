/* O globo dos acessos: pontos de terra e um círculo em cada país, desenhados em um canvas comum, sem biblioteca. É um arquivo à parte, que só
   é baixado na tela que o usa. Gira uma volta e para; parado, fora da vista ou com a aba escondida, não gasta nada. */
import { DOTS, LAND, PLACES } from './globe-data';

const RAD = Math.PI / 180,
  FRAME = 1000 / 30, // 30 quadros por segundo bastam para um giro lento
  SPEED = 6, // graus por segundo: uma volta por minuto
  SIZE = 340,
  R = SIZE / 2 - 4;

type Point = [x: number, y: number, z: number];
const onSphere = (lat: number, lon: number): Point => [
  Math.cos(lat * RAD) * Math.sin(lon * RAD),
  Math.sin(lat * RAD),
  Math.cos(lat * RAD) * Math.cos(lon * RAD),
];

const land = (() => {
  const bits = atob(LAND),
    out: number[] = [];
  for (let i = 0; i < DOTS; i++)
    if (bits.charCodeAt(i >> 3) & (1 << (i & 7)))
      out.push(...onSphere(Math.asin(1 - (2 * (i + 0.5)) / DOTS) / RAD, i * 137.50776405003785));
  return new Float32Array(out);
})();

const places = new Map(PLACES.split(' ').map(p => [p.slice(0, 2), p.slice(2).split(',').map(Number) as [number, number]]));

interface Options {
  points: { code: string; hits: number }[];
  name: (code: string) => string;
  label: string;
  still: boolean; // quem pediu menos movimento: nada se mexe sozinho
  onSpin: (spinning: boolean) => void;
}

let forget = () => {}; // só há um globo na tela: o novo desliga o anterior

function create({ points, name, label, still, onSpin }: Options) {
  const canvas = document.createElement('canvas'),
    ctx = canvas.getContext('2d'),
    dpr = Math.min(devicePixelRatio || 1, 2);
  canvas.width = canvas.height = SIZE * dpr;
  canvas.setAttribute('role', 'img');
  canvas.setAttribute('aria-label', label);
  const most = Math.max(1, ...points.map(p => p.hits));
  const marks = points
    .filter(p => places.has(p.code))
    .map(p => ({ code: p.code, at: onSphere(...places.get(p.code)!), size: 3 + 7 * Math.sqrt(p.hits / most), x: 0, y: 0, z: -1 }));

  let [lat, lon] = (marks[0] && places.get(marks[0].code)) || [10, -40];
  lat = Math.max(-35, Math.min(35, lat));
  let chosen = '',
    spinning = !still,
    left = 360, // graus até completar a volta
    target: [number, number] | null = null,
    seen = false,
    last = 0,
    frame = 0;

  function draw() {
    const style = getComputedStyle(canvas),
      sinA = Math.sin(lat * RAD),
      cosA = Math.cos(lat * RAD),
      sinO = Math.sin(lon * RAD),
      cosO = Math.cos(lon * RAD);
    ctx!.setTransform(dpr, 0, 0, dpr, (SIZE / 2) * dpr, (SIZE / 2) * dpr);
    ctx!.clearRect(-SIZE / 2, -SIZE / 2, SIZE, SIZE);
    // três passadas, da beirada para o centro: trocar de cor é o que custa no canvas
    for (const [from, to, alpha, side] of [
      [0.02, 0.3, 0.4, 1.1],
      [0.3, 0.65, 0.7, 1.5],
      [0.65, 1.01, 0.95, 1.8],
    ]) {
      ctx!.globalAlpha = alpha;
      for (let i = 0; i < land.length; i += 3) {
        const forward = land[i] * sinO + land[i + 2] * cosO,
          z = land[i + 1] * sinA + forward * cosA;
        if (z < from || z >= to) continue;
        ctx!.fillRect((land[i] * cosO - land[i + 2] * sinO) * R, (forward * sinA - land[i + 1] * cosA) * R, side, side);
      }
    }
    // a terra pronta recebe as cores de uma vez, do roxo ao azul da logo: um degradê por ponto custaria o dobro
    const tones = ctx!.createLinearGradient(-R, -R, R, R);
    tones.addColorStop(0.15, style.color);
    tones.addColorStop(0.85, style.textDecorationColor);
    ctx!.fillStyle = tones;
    ctx!.globalAlpha = 1;
    ctx!.globalCompositeOperation = 'source-in';
    ctx!.fillRect(-SIZE / 2, -SIZE / 2, SIZE, SIZE);
    ctx!.globalCompositeOperation = 'source-over';
    ctx!.fillStyle = ctx!.strokeStyle = style.caretColor;
    for (const m of marks) {
      const [x, y, z] = m.at,
        forward = x * sinO + z * cosO;
      m.z = y * sinA + forward * cosA;
      m.x = (x * cosO - z * sinO) * R;
      m.y = (forward * sinA - y * cosA) * R;
      if (m.z < 0.03) continue;
      const alpha = Math.min(1, m.z * 4);
      ctx!.globalAlpha = alpha * 0.25;
      ctx!.beginPath();
      ctx!.arc(m.x, m.y, m.size + 4, 0, 7);
      ctx!.fill();
      ctx!.globalAlpha = alpha;
      ctx!.beginPath();
      ctx!.arc(m.x, m.y, m.size, 0, 7);
      ctx!.fill();
      if (m.code !== chosen) continue;
      ctx!.lineWidth = 2;
      ctx!.beginPath();
      ctx!.arc(m.x, m.y, m.size + 7, 0, 7);
      ctx!.stroke();
    }
  }

  const spin = (on: boolean) => {
    if (on) left = 360;
    if (spinning !== on) onSpin((spinning = on));
    wake();
  };

  function step(now: number) {
    frame = 0;
    if (!canvas.isConnected || !seen) return;
    const passed = Math.min(now - last, 100);
    if (passed >= FRAME - 4) {
      last = now;
      if (target) {
        const turn = ((((target[1] - lon) % 360) + 540) % 360) - 180,
          tilt = target[0] - lat,
          part = 1 - Math.exp(-passed / 180);
        lon += turn * part;
        lat += tilt * part;
        if (Math.abs(turn) + Math.abs(tilt) < 0.3) target = null;
      } else if (spinning) {
        const move = (SPEED * passed) / 1000;
        lon -= move;
        left -= move;
        if (left <= 0) spin(false);
      }
      draw();
    }
    wake();
  }
  // só pede o próximo quadro quando há movimento
  function wake() {
    if (!frame && seen && (spinning || target)) frame = requestAnimationFrame(step);
  }

  const sight = new IntersectionObserver(([e]) => {
    seen = e.isIntersecting;
    if (seen) draw();
    last = performance.now();
    wake();
  });
  sight.observe(canvas);
  // o tema mudou com o globo parado
  const theme = new MutationObserver(draw);
  theme.observe(document.documentElement, {
    attributeFilter: ['data-theme', 'data-contrast'],
  });

  forget();
  forget = () => {
    sight.disconnect();
    theme.disconnect();
  };

  let hold: { x: number; y: number } | null = null;
  canvas.onpointerdown = e => {
    canvas.setPointerCapture(e.pointerId);
    hold = { x: e.clientX, y: e.clientY };
    target = null;
    spin(false);
  };
  canvas.onpointerup = canvas.onpointercancel = () => (hold = null);
  canvas.onpointermove = e => {
    const scale = SIZE / canvas.clientWidth;
    if (hold) {
      lon -= ((e.clientX - hold.x) * scale) / (R * RAD);
      lat = Math.max(-75, Math.min(75, lat + ((e.clientY - hold.y) * scale) / (R * RAD)));
      hold = { x: e.clientX, y: e.clientY };
      draw();
      return;
    }
    const x = e.offsetX * scale - SIZE / 2,
      y = e.offsetY * scale - SIZE / 2,
      near = marks.find(m => m.z > 0 && Math.hypot(m.x - x, m.y - y) < m.size + 5);
    canvas.title = near ? name(near.code) : '';
  };

  return {
    node: canvas,
    spin,
    /** Vira o globo para um país e o destaca. */
    show(code: string) {
      const at = places.get(code);
      if (!at) return;
      chosen = code;
      spin(false);
      target = [Math.max(-60, Math.min(60, at[0])), at[1]];
      if (still) [[lat, lon], target] = [target, null];
      draw();
      last = performance.now();
      wake();
    },
  };
}

window.OpsGlobe = { create };
