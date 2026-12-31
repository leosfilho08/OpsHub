/* Blocos que abrem e fecham, para a tela que junta vários assuntos: o título diz a situação, e o conteúdo só aparece para quem abre. */
import type { Kid } from './types';
import { h } from './dom';

const OPEN: Record<string, boolean> = {}; // continuam como a pessoa deixou quando a tela se atualiza
let landed = false;
addEventListener('hashchange', () => (landed = false));

/** `onOpen` roda uma vez, na primeira abertura: serve para buscar o que é pesado. */
function block(id: string, title: string, desc: string, state: Kid, body: Kid, onOpen?: () => unknown) {
  let loaded = false;
  const load = () => {
    if (onOpen && !loaded) onOpen();
    loaded = true;
  };
  if (OPEN[id]) load();
  return h(
    'details',
    {
      class: 'card asec',
      'data-block': id,
      open: !!OPEN[id],
      ontoggle: (e: any) => {
        OPEN[id] = e.currentTarget.open;
        if (e.currentTarget.open) load();
      },
    },
    h('summary', {}, h('b', {}, title), h('span', { class: 'muted' }, desc), state),
    h('div', {}, body),
  );
}

/** O endereço aponta um bloco (data-block) ou um campo (data-k): a tela já abre nele. Salvar e continuar na tela não volta para lá. */
function landOn(node: HTMLElement, key?: string) {
  const id = CSS.escape(key || ''),
    target = key && !landed && node.querySelector<HTMLElement>(`[data-block="${id}"], [data-k="${id}"]`);
  landed = true;
  if (!target) return;
  target.closest('details')!.open = true;
  target.dataset.land = ''; // quem rola e põe o foco é core/a11y.ts, depois que a tela estiver no lugar
}

export { block, landOn };
