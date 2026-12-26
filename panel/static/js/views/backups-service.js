/* Backups: o que copiar de um serviço do catálogo e de quanto em quanto tempo. */
import { act, api } from '../core/api.js';
import { h } from '../core/dom.js';
import { bytes } from '../core/format.js';
import { render } from '../core/router.js';
import { alertBox, chk, drawer, field, toast } from '../core/ui.js';

const sizeOf = f => (f.size == null ? 'tamanho desconhecido' : bytes(f.size));

export async function serviceBackup(s) {
  const url = `/api/services/${s.id}/backup`,
    v = await act(() => api('GET', url));
  if (!v) return;
  const every = h('input', { type: 'number', value: v.every_h, min: 0, max: 720 }),
    keep = h('input', { type: 'number', value: v.keep, min: 1, max: 90 }),
    boxes = v.folders.map(f => [f, ...chk(f.path, f.copy)]),
    total = h('p', { class: 'hint mt3', role: 'status' });
  const sum = () => {
    const picked = boxes.filter(([, , input]) => input.checked).reduce((n, [f]) => n + (f.size || 0), 0);
    total.textContent = `Escolhido: ${bytes(picked)} antes de compactar. Livre para backups: ${bytes(v.free)}.`;
  };
  boxes.forEach(([, , input]) => input.addEventListener('change', sum));
  sum();
  drawer(
    'Backup do serviço',
    s.name,
    h(
      'div',
      {},
      h('h3', { class: 'mb3' }, 'O que copiar'),
      boxes.map(([f, label]) =>
        h('div', { class: 'mb3' }, label, h('div', { class: 'hint' }, sizeOf(f) + (f.remade ? ' · o programa refaz sozinho' : ''))),
      ),
      total,
      h(
        'div',
        { class: 'mt4 mb4' },
        alertBox(
          'info',
          'O serviço para enquanto é copiado',
          'Pastas de filmes, músicas e fotos podem ser grandes. Deixe de fora as que já têm cópia em outro lugar.',
        ),
      ),
      field('Repetir a cada (horas)', every, '', '0 desliga.'),
      field('Quantos guardar', keep, '', 'Os mais antigos são apagados.'),
    ),
    {
      okLabel: 'Salvar',
      onOk: async () => {
        const skip = boxes.filter(([, , input]) => !input.checked).map(([f]) => f.path);
        if (skip.length === boxes.length) {
          toast('Escolha pelo menos uma pasta ou use 0 horas para desligar', true);
          return false;
        }
        if (
          !(await act(() => api('PUT', url, { every_h: Number(every.value), keep: Number(keep.value), skip }), 'Backup do serviço salvo'))
        )
          return false;
        render();
      },
    },
  );
}
