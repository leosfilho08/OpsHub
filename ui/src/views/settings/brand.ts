/* Aba Marca: nome, logo, cor e textos da entrada. */
import { act, api } from '../../core/api';
import { fill, h } from '../../core/dom';
import { EXTRA, S } from '../../core/state';
import { ask, btn, field, section, sel, toast } from '../../core/ui';

EXTRA.brandCard = () => {
  const b = S.brand,
    name = h('input', { value: b.name, maxlength: 40 }),
    tag = h('input', { value: b.tagline, maxlength: 140, placeholder: 'Texto abaixo do logo na tela de entrada' }),
    foot = h('input', { value: b.footer || '', maxlength: 140, placeholder: 'Ex.: Suporte: ti@empresa.com.br' });
  const picker = h('input', { 'aria-label': 'Escolher a cor da marca', type: 'color', value: b.color }),
    hex = h('input', { 'aria-label': 'Código da cor da marca', value: b.color, maxlength: 7, class: 'mono hex' });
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
  let pending: { url: string | ArrayBuffer | null; name: string } | null = null;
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
    const f = file.files![0];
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
  const reload = async (call, msg) => {
    if (await act(() => call().then(() => true), msg)) setTimeout(() => location.reload(), 300);
  };
  const removeLogo = () => reload(() => api('DELETE', '/api/brand/logo'), 'Logo removido');
  const reset = async () => {
    if (await ask('Voltar nome, cor, logo e textos para o padrão?')) reload(() => api('POST', '/api/brand/reset'), 'Marca restaurada');
  };
  return [
    section(
      'Identidade',
      'Aparece na navegação, na entrada, na aba do navegador e na página pública de status.',
      prev,
      h(
        'div',
        { class: 'form mt4' },
        field('Nome do produto', name),
        field('Cor de destaque', h('div', { class: 'row nw' }, picker, hex), '', 'Vale para botões, links e seleção.'),
        field('Logo', file, '', 'PNG, JPG, WebP ou SVG, até 400 KB.'),
        field('Exibição', mode),
      ),
    ),
    section('Tela de entrada', 'Textos que a pessoa lê antes de entrar.', field('Texto abaixo do logo', tag), field('Rodapé', foot)),
    h(
      'div',
      { class: 'sect' },
      h('span'),
      h(
        'div',
        { class: 'sect-b row' },
        btn('Salvar marca', save, 'pri'),
        b.logo && btn('Remover logo', removeLogo),
        b.custom && btn('Restaurar padrão', reset, 'ghost dan'),
      ),
    ),
  ];
};
