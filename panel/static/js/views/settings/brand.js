/* Cartão Marca. */
import { act, api } from '../../core/api.js';
import { fill, h } from '../../core/dom.js';
import { EXTRA, S } from '../../core/state.js';
import { ask, field, sel, toast } from '../../core/ui.js';

EXTRA.brandCard = () => {
  const b = S.brand,
    name = h('input', { value: b.name, maxlength: 40 }),
    tag = h('input', { value: b.tagline, maxlength: 140, placeholder: 'Texto abaixo do logo na tela de entrada' }),
    foot = h('input', { value: b.footer || '', maxlength: 140, placeholder: 'Ex.: Suporte: ti@empresa.com.br' });
  const picker = h('input', { 'aria-label': 'Escolher a cor da marca', type: 'color', value: b.color }),
    hex = h('input', { 'aria-label': 'Código da cor da marca', value: b.color, maxlength: 7, style: 'width:110px', class: 'mono' });
  const mode = sel(
    [
      ['mark', 'Ícone + nome'],
      ['wordmark', 'Somente o logo (imagem larga)'],
    ],
    b.logo_mode,
  );
  picker.oninput = () => {
    hex.value = picker.value.toUpperCase();
    paint();
  };
  hex.oninput = () => {
    if (/^#[0-9a-fA-F]{6}$/.test(hex.value)) {
      picker.value = hex.value;
      paint();
    }
  };
  const prev = h('div', { class: 'brandprev' });
  let pending = null;
  const paint = () => {
    const logo = pending ? pending.url : b.logo_url;
    fill(
      prev,
      h('span', { class: 'sw', style: `background:${hex.value}` }),
      logo ? h('img', { src: logo, alt: '' }) : h('span', { class: 'muted' }, 'Sem logo (usa o ícone padrão)'),
      mode.value === 'mark' && h('b', {}, name.value || b.name),
    );
  };
  [name, mode].forEach(e => e.addEventListener('input', paint));
  paint();
  const file = h('input', { type: 'file', accept: 'image/png,image/jpeg,image/webp,image/svg+xml' });
  file.onchange = () => {
    const f = file.files[0];
    if (!f) return;
    if (f.size > 400000) {
      toast('Logo muito grande (máximo 400 KB)', true);
      file.value = '';
      return;
    }
    const r = new FileReader();
    r.onload = () => {
      pending = { url: r.result, name: f.name };
      paint();
    };
    r.readAsDataURL(f);
  };
  const save = async () => {
    const ok = await act(async () => {
      if (pending) await api('PUT', '/api/brand/logo', { data: pending.url, filename: pending.name });
      await api('PUT', '/api/brand', { name: name.value, tagline: tag.value, footer: foot.value, color: hex.value, logo_mode: mode.value });
      return true;
    }, 'Marca salva');
    if (ok) setTimeout(() => location.reload(), 400);
  };
  return h(
    'div',
    { class: 'card' },
    h('h2', {}, 'Marca'),
    h(
      'p',
      { class: 'muted' },
      'Nome, logo e cor aparecem na navegação, na tela de entrada, na aba do navegador e na página pública de status.',
    ),
    h(
      'div',
      { class: 'form' },
      field('Nome do produto', name),
      field('Cor de destaque', h('div', { class: 'row' }, picker, hex)),
      field('Logo (PNG, JPG, WebP ou SVG, até 400 KB)', file),
      field('Exibição', mode),
      h('div', { class: 'full' }, field('Texto da tela de entrada', tag)),
      h('div', { class: 'full' }, field('Rodapé da tela de entrada', foot)),
    ),
    h('div', { style: 'margin-top:12px' }, prev),
    h(
      'div',
      { class: 'row', style: 'margin-top:12px' },
      h('button', { class: 'btn pri', onclick: save }, 'Salvar'),
      b.logo &&
        h(
          'button',
          {
            class: 'btn',
            onclick: async () => {
              if (
                await act(async () => {
                  await api('DELETE', '/api/brand/logo');
                  return true;
                }, 'Logo removido')
              )
                setTimeout(() => location.reload(), 300);
            },
          },
          'Remover logo',
        ),
      b.custom &&
        h(
          'button',
          {
            class: 'btn dan',
            onclick: async () => {
              if (
                (await ask('Voltar nome, cor, logo e textos para o padrão?')) &&
                (await act(async () => {
                  await api('POST', '/api/brand/reset');
                  return true;
                }, 'Marca restaurada'))
              )
                setTimeout(() => location.reload(), 300);
            },
          },
          'Restaurar padrão',
        ),
    ),
  );
};
