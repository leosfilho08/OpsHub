/* Quadradinho com o logo de um aplicativo. Começa com a letra do nome e só a troca quando a imagem chega. */
import { h } from './dom.js';

// Logo todo escuro some no tema escuro, e todo claro some no claro. Mede o brilho médio do que não é transparente para escolher o fundo.
function tone(img) {
  const n = 20,
    c = h('canvas', { width: n, height: n }).getContext('2d', { willReadFrequently: true });
  let px;
  try {
    c.drawImage(img, 0, 0, n, n);
    px = c.getImageData(0, 0, n, n).data;
  } catch {
    return '';
  }
  let light = 0,
    seen = 0;
  for (let i = 0; i < px.length; i += 4) {
    light += (0.2126 * px[i] + 0.7152 * px[i + 1] + 0.0722 * px[i + 2]) * px[i + 3];
    seen += px[i + 3];
  }
  if (!seen || seen > 255 * n * n * 0.95) return ''; // vazio, ou quadrado cheio que já traz o próprio fundo
  const mean = light / seen / 255;
  return mean < 0.36 ? ' ink-dark' : mean > 0.82 ? ' ink-light' : '';
}

export function appLogo(title, src) {
  const box = h('div', { class: 'cat-av', 'aria-hidden': 'true' }, h('span', {}, (title || '?').trim().charAt(0).toUpperCase()));
  if (src)
    box.append(
      h('img', {
        alt: '',
        loading: 'lazy', // antes do src: assim só baixa o que está perto da tela
        decoding: 'async',
        onload: e => {
          box.className = 'cat-av on' + tone(e.target);
          box.firstChild.remove();
        },
        onerror: e => e.target.remove(),
        src,
      }),
    );
  return box;
}
