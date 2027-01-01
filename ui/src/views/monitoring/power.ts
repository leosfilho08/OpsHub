/* Ligar, desligar e abrir o Grafana e o Prometheus que vêm com a Opsteira, sem terminal. */
import { act, api } from '../../core/api';
import { h } from '../../core/dom';
import { linked } from '../../core/places';
import { render } from '../../core/router';
import { S, can } from '../../core/state';
import { alertBox, ask, btn, copy, drawer, empty, toast } from '../../core/ui';

const PATH = '/api/monitoring/power';
const EVERY = 3000;
const SIZE = 'Na primeira vez ele baixa cerca de 700 MB. Ligado, usa perto de 300 MB de memória.';

const settled = async () => {
  S.settings = await api('GET', '/api/settings');
  render();
};

/** Acompanha até terminar; a pessoa pode sair da tela, o trabalho continua no servidor. */
function progress(kind) {
  const box = h(
    'div',
    {},
    alertBox(
      'info',
      kind === 'stop' ? 'Desligando o monitoramento' : 'Ligando o monitoramento',
      kind === 'stop'
        ? 'Leva alguns segundos.'
        : 'Na primeira vez leva alguns minutos, porque baixa os programas. Pode sair desta tela: o trabalho continua.',
    ),
  );
  const look = async () => {
    if (!box.isConnected) return;
    const st = await api('GET', PATH).catch(() => ({ running: true }));
    if (st.running) return setTimeout(look, EVERY);
    if (st.error) toast(st.error, true);
    else toast(kind === 'stop' ? 'Monitoramento desligado' : 'Monitoramento ligado');
    settled();
  };
  setTimeout(look, EVERY);
  return box;
}

const turnOn = async () => {
  if (await act(() => api('POST', PATH))) render();
};

const turnOff = async () => {
  const yes = await ask(
    'Desligar o Grafana e o Prometheus? O histórico e os gráficos salvos ficam guardados. O Monitoramento da Opsteira e os avisos dele continuam.',
    { ok: 'Desligar' },
  );
  if (yes && (await act(() => api('DELETE', PATH)))) render();
};

async function password() {
  const r = await act(() => api('GET', '/api/monitoring/grafana-password'));
  if (!r) return;
  drawer(
    'Entrar no Grafana',
    'A consulta fica registrada na Auditoria.',
    h(
      'div',
      {},
      h('p', {}, 'Usuário: ', h('b', {}, r.username)),
      h('div', { class: 'keybox mono mt3' }, r.password),
      h(
        'div',
        { class: 'mt3' },
        btn('Copiar senha', () => copy(r.password), 'pri', { icon: 'copy' }),
      ),
    ),
  );
}

/** Tela de quem ainda não ligou (ou o andamento). null quando está tudo ligado ou quando a pessoa usa um Grafana de fora. */
async function powerCard(address) {
  const st = await api('GET', PATH);
  if (st.running && st.kind) return progress(st.kind);
  const off = !st.on.length;
  if (!off || address) return null;
  return h(
    'div',
    {},
    st.error && h('div', { class: 'mb5' }, alertBox('bad', 'O monitoramento não ligou', st.error)),
    empty(
      'Gráficos com histórico longo',
      linked(
        `O Grafana e o Prometheus são opcionais e já vêm com os painéis prontos da Opsteira. ${SIZE} Já tem os seus? Informe os endereços em Integrações, Grafana e Prometheus.`,
      ),
      can('admin') && btn('Ligar', turnOn, 'pri', { icon: 'play' }),
    ),
  );
}

export { password, powerCard, progress, turnOff, turnOn };
