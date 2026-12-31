/* Botões de tema (claro, escuro ou automático), usados em Minha conta e em Acessibilidade. */
import { h } from './dom';
import { prefs, setPrefs } from './prefs';

// Grupo de botões ligado a uma preferência
const prefSeg = (key, label, options, after?) => {
  const seg = h(
    'div',
    { class: 'seg', role: 'group', 'aria-label': label },
    options.map(([v, l]) =>
      h(
        'button',
        {
          type: 'button',
          class: prefs()[key] === v ? 'on' : '',
          'aria-pressed': String(prefs()[key] === v),
          onclick: (e: any) => {
            setPrefs({ [key]: v });
            seg.querySelectorAll('button').forEach(b => {
              b.classList.toggle('on', b === e.currentTarget);
              b.setAttribute('aria-pressed', String(b === e.currentTarget));
            });
            if (after) after();
          },
        },
        l,
      ),
    ),
  );
  return seg;
};

const themeSeg = () =>
  prefSeg('theme', 'Tema', [
    ['dark', 'Escuro'],
    ['light', 'Claro'],
    ['auto', 'Automático'],
  ]);

export { prefSeg, themeSeg };
