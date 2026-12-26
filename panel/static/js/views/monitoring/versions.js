/* Aviso de versão nova do Prometheus, do Grafana e dos outros programas de monitoramento, com o botão que aplica. */
import { act, api } from '../../core/api.js';
import { fill, h } from '../../core/dom.js';
import { can } from '../../core/state.js';
import { alertBox, ask, btn, toast } from '../../core/ui.js';

const PATH = '/api/monitoring/versions';
const EVERY = 4000;
const names = list => list.map(o => `${o.name} ${o.from} para ${o.to}`).join(', ');

async function versions() {
  const box = h('div', {});
  if (!can('admin')) return box;
  let wasRunning = false;

  const update = async () => {
    const yes = await ask(
      'Atualizar os programas de monitoramento? O painel baixa as versões novas e recria só eles. O histórico e os gráficos salvos ficam. A leitura para por cerca de um minuto.',
      { ok: 'Atualizar' },
    );
    if (yes && (await act(() => api('POST', PATH)))) refresh();
  };

  const paint = v => {
    if (v.running)
      return alertBox(
        'info',
        'Atualizando o monitoramento',
        'Pode sair desta tela: o trabalho continua. Baixar as versões novas leva alguns minutos.',
      );
    if (!v.old.length) return null;
    return alertBox(
      'warn',
      'Há versão nova dos programas de monitoramento',
      v.error ? `A última tentativa falhou, e as versões atuais continuam no ar: ${v.error}` : `${names(v.old)}.`,
      btn('Atualizar', update, 'pri', { icon: 'refresh' }),
    );
  };

  async function refresh() {
    const v = await api('GET', PATH).catch(() => ({ old: [] }));
    if (wasRunning && !v.running && !v.error) toast('Monitoramento atualizado');
    wasRunning = v.running;
    const note = paint(v);
    fill(box, note && h('div', { class: 'mb5' }, note));
    if (v.running) setTimeout(() => box.isConnected && refresh(), EVERY);
  }

  await refresh();
  return box;
}

export { versions };
