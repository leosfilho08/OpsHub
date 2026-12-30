/* Diagnóstico, Ferramentas: instala as que faltam pelo próprio painel, com o andamento e o registro na página. */
import { act, api } from '../core/api';
import { fill, h } from '../core/dom';
import { ago, count, sentence } from '../core/format';
import { logView } from '../core/logview';
import { render } from '../core/router';
import { alertBox, btn, stepList } from '../core/ui';

type Tool = { name: string; state: 'pending' | 'running' | 'ok' | 'failed'; text: string };
type Job = { running?: boolean; at?: number; tools?: Tool[]; log?: string };

const HERE = '#/doctor';
const STEP = { pending: 'pending', running: 'running', ok: 'done', failed: 'failed' };
let timer;

export async function installTools(names?: string[]) {
  if (await act(() => api('POST', '/api/doctor/tools', names ? { names } : {}))) render();
}

/** `items`: as ferramentas do Diagnóstico. Sem nada para instalar e sem instalação recente, não aparece. */
export async function toolsBox(items) {
  const first: Job = await api('GET', '/api/doctor/tools');
  const missing = items.filter(i => i.install === 'new'),
    old = items.filter(i => i.install === 'update'),
    ready = [...missing, ...old];
  const box = h('div', { class: 'mb4' }),
    log = logView('Registro da instalação', { cls: 'mt2' }),
    now = h('div', { 'aria-live': 'polite' });
  const paint = (job: Job) => {
    log.set(job.log || '');
    const tools = job.tools || [],
      failed = tools.filter(t => t.state === 'failed'),
      done = tools.filter(t => t.state === 'ok').length;
    fill(
      now,
      h(
        'b',
        {},
        job.running
          ? `Instalando: ${done} de ${tools.length} ${tools.length > 1 ? 'prontas' : 'pronta'}`
          : failed.length
            ? count(failed.length, 'ferramenta não foi instalada', 'ferramentas não foram instaladas')
            : count(done, 'ferramenta instalada', 'ferramentas instaladas'),
      ),
      !job.running && job.at && h('span', { class: 'faint small' }, ' · ' + ago(job.at)),
      job.running && h('p', { class: 'hint' }, 'Pode sair desta página: a instalação continua.'),
      // depois de terminar, as que deram certo já aparecem na lista de baixo
      stepList(
        (job.running ? tools : failed).map(t => ({
          label: t.name,
          state: STEP[t.state],
          note: t.state === 'ok' ? t.text : t.text && sentence(t.text),
        })),
      ),
    );
  };
  const follow = async () => {
    clearTimeout(timer);
    if (!box.isConnected || !location.hash.startsWith(HERE)) return;
    try {
      const job: Job = await api('GET', '/api/doctor/tools');
      if (!job.running) return render();
      paint(job);
    } catch {
      /* o painel pode estar reiniciando: tenta de novo na próxima volta */
    }
    timer = setTimeout(follow, 1500);
  };
  const names = list => list.map(i => i.name).join(', ');
  fill(
    box,
    !first.running &&
      ready.length > 0 &&
      alertBox(
        'info',
        [
          missing.length > 0 && count(missing.length, 'ferramenta falta', 'ferramentas faltam'),
          old.length > 0 && count(old.length, 'tem versão nova', 'têm versão nova'),
        ]
          .filter(Boolean)
          .join(' e '),
        `${names(ready)}. O painel baixa cerca de ${ready.reduce((n, i) => n + i.mb, 0)} MB e instala na pasta dele, sem senha de administrador.`,
        btn(missing.length ? 'Instalar o que falta' : 'Atualizar ferramentas', () => installTools(), 'pri', { icon: 'download' }),
      ),
    first.tools &&
      h(
        'div',
        { class: 'mt3' },
        now,
        h('details', { class: 'adv mt2', open: !!first.running }, h('summary', {}, 'Ver o registro'), log.node),
      ),
  );
  if (first.tools) paint(first);
  if (first.running) timer = setTimeout(follow, 1000);
  return { node: box, running: !!first.running };
}
