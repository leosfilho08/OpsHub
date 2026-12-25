/* Memória, CPU e reinício de um container: o mesmo formulário para containers soltos e bancos. */
import { act, api } from '../core/api.js';
import { h } from '../core/dom.js';
import { drawer, field, sel } from '../core/ui.js';

const RESTART = [
  ['no', 'Nunca'],
  ['on-failure', 'Quando falhar'],
  ['unless-stopped', 'Sempre, menos se eu parar'],
  ['always', 'Sempre'],
];

/** name: título · note: aviso no topo · limits: { memory_mb, cpus, restart } · url: destino do PUT · onDone: depois de salvar */
export function editLimits({ name, note, limits, url, onDone }) {
  const mem = h('input', { type: 'number', min: 32, value: limits.memory_mb || '', placeholder: 'sem limite' }),
    cpu = h('input', { type: 'number', step: '0.1', min: 0.1, value: limits.cpus || '', placeholder: 'sem limite' }),
    restart = sel(RESTART, limits.restart);
  drawer(
    'Limites de ' + name,
    note,
    h(
      'div',
      {},
      field('Memória máxima (MB)', mem, '', 'Vazio não altera.'),
      field('CPUs máximas', cpu, '', '0.5 é meia CPU. Vazio não altera.'),
      field('Reiniciar sozinho', restart),
    ),
    {
      okLabel: 'Aplicar limites',
      onOk: async () => {
        const body = { memory_mb: mem.value, cpus: cpu.value, restart: restart.value };
        if (!(await act(() => api('PUT', url, body), 'Limites aplicados'))) return false;
        onDone();
      },
    },
  );
}
