/* Trocar a imagem de uma aplicação: a logo dela no lugar do ícone da tecnologia. */
import { act, api } from '../../core/api';
import { appLogo } from '../../core/app-logo';
import { h } from '../../core/dom';
import { icon } from '../../core/icons';
import { render } from '../../core/router';
import { btn, modal, toast } from '../../core/ui';

const SIDE = 256; // o maior lugar em que a imagem aparece tem 72 px; sobra para telas de alta definição
const TYPES = ['image/png', 'image/jpeg', 'image/webp'];

/** Reduz a imagem no próprio navegador, sem cortar: assim qualquer foto cabe, e os dados escondidos nela não vão junto. */
async function shrink(file: File) {
  const pic = await createImageBitmap(file);
  const scale = Math.min(1, SIDE / Math.max(pic.width, pic.height));
  const canvas = h('canvas', { width: Math.max(1, Math.round(pic.width * scale)), height: Math.max(1, Math.round(pic.height * scale)) });
  const pen = canvas.getContext('2d');
  pen!.imageSmoothingQuality = 'high';
  pen!.drawImage(pic, 0, 0, canvas.width, canvas.height);
  pic.close();
  return canvas.toDataURL('image/png');
}

export function editLogo(a) {
  let chosen = '', // a imagem nova, já reduzida
    clear = false;
  const shown = h('div', { class: 'logo-now' }, appLogo(a.name, a.face.logo));
  const input = h('input', { type: 'file', accept: TYPES.join(','), class: 'sr-only', tabindex: -1, 'aria-hidden': 'true' });
  const take = async (file?: File) => {
    if (!file) return;
    if (!TYPES.includes(file.type)) return toast('Use uma imagem PNG, JPG ou WebP', true);
    try {
      chosen = await shrink(file);
    } catch {
      return toast('Não foi possível abrir esta imagem', true);
    }
    clear = false;
    shown.replaceChildren(appLogo(a.name, chosen));
    remove.hidden = false;
  };
  input.onchange = () => take(input.files![0]);
  const remove = btn(
    'Voltar ao ícone da tecnologia',
    () => {
      chosen = '';
      clear = true;
      input.value = '';
      shown.replaceChildren(appLogo(a.name));
      remove.hidden = true;
    },
    'ghost',
  );
  remove.hidden = !a.face.own;
  const drop = h(
    'div',
    {
      class: 'logo-drop',
      ondragover: e => {
        e.preventDefault();
        drop.classList.add('over');
      },
      ondragleave: () => drop.classList.remove('over'),
      ondrop: e => {
        e.preventDefault();
        drop.classList.remove('over');
        take(e.dataTransfer.files[0]);
      },
    },
    shown,
    h(
      'div',
      { class: 'grow' },
      h(
        'div',
        { class: 'row' },
        h('button', { type: 'button', class: 'btn', onclick: () => input.click() }, icon('upload'), 'Escolher imagem'),
        remove,
      ),
      h('p', { class: 'hint mt2 mb0' }, 'Ou arraste para cá. PNG, JPG ou WebP. As quadradas e com fundo transparente ficam melhores.'),
    ),
    input,
  );
  modal('Imagem de ' + a.name, h('div', {}, drop), async () => {
    if (!chosen && !(clear && a.face.own)) return;
    const done = chosen
      ? await act(() => api('PUT', `/api/apps/${a.id}/logo`, { data: chosen }), 'Imagem trocada')
      : await act(() => api('DELETE', `/api/apps/${a.id}/logo`), 'O ícone da tecnologia voltou');
    if (!done) return false;
    render();
  });
}
