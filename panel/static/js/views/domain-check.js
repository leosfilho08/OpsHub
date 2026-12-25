/* O que falta para um domínio abrir com HTTPS: DNS, portas e certificado, com o próximo passo de cada um. */
import { h } from '../core/dom.js';
import { linked } from '../core/places.js';
import { alertBox, mark } from '../core/ui.js';

const STEP = s => (s.ok === true ? 'ok' : s.ok === false ? 'bad' : 'muted');

export const domainReport = r => [
  r.ok
    ? alertBox('ok', `https://${r.domain} está pronto`)
    : alertBox('warn', 'Ainda falta algo', 'Siga as dicas abaixo e verifique de novo.'),
  r.steps.map(s =>
    h(
      'div',
      { class: 'check' },
      mark(STEP(s)),
      h(
        'div',
        { class: 'grow' },
        h('b', {}, s.title),
        h('div', { class: 'hint wrap' }, s.detail),
        s.fix && h('div', { class: 'wrap' }, mark('next', linked(s.fix))),
      ),
    ),
  ),
];
