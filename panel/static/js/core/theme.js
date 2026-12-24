/* Tema claro, escuro ou automático e o modo leve. */
import { h } from './dom.js';

function applyTheme(t) {
  try {
    localStorage.setItem('tb_theme', t);
  } catch {
    /* ignore */
  }
  if (t === 'auto') delete document.documentElement.dataset.theme;
  else document.documentElement.dataset.theme = t;
}

try {
  const t = localStorage.getItem('tb_theme');
  if (t && t !== 'auto') document.documentElement.dataset.theme = t;
  if (localStorage.getItem('tb_lite') === '1') document.documentElement.classList.add('lite');
} catch {
  /* ignore */
}

const liteSwitch = () => {
  const i = h('input', {
    type: 'checkbox',
    checked: document.documentElement.classList.contains('lite'),
    onchange: () => {
      document.documentElement.classList.toggle('lite', i.checked);
      try {
        localStorage.setItem('tb_lite', i.checked ? '1' : '0');
      } catch {
        /* ignore */
      }
    },
  });
  return h(
    'label',
    { class: 'switch', style: 'margin-top:12px' },
    i,
    h('span', { class: 'sw' }),
    h(
      'span',
      {},
      h('b', {}, 'Modo leve'),
      h(
        'span',
        { class: 'hint', style: 'display:block' },
        'Sem desfoque nem brilho no fundo: usa menos placa de vídeo e bateria (vale só para este navegador).',
      ),
    ),
  );
};

const themeSeg = () => {
  const cur = document.documentElement.dataset.theme || 'auto';
  const seg = h(
    'div',
    { class: 'seg', role: 'group', 'aria-label': 'Tema' },
    [
      ['auto', 'Auto'],
      ['light', 'Claro'],
      ['dark', 'Escuro'],
    ].map(([k, l]) =>
      h(
        'button',
        {
          class: k === cur ? 'on' : '',
          onclick: () => {
            applyTheme(k);
            seg.querySelectorAll('button').forEach(b => b.classList.toggle('on', b.textContent === l));
          },
        },
        l,
      ),
    ),
  );
  return seg;
};

export { liteSwitch, themeSeg };
