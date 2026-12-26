/* Guia: acompanha a publicação das várias partes de um projeto numa lista só. */
import { api } from '../../core/api.js';
import { fill, h } from '../../core/dom.js';
import { hasUrl } from '../../core/format.js';
import { icon } from '../../core/icons.js';
import { badge } from '../../core/ui.js';

const BUSY = ['running', 'queued', 'waiting'];

const state = a => {
  const d = a.last_deployment;
  if (!d) return ['queued', 'esperando a vez'];
  if (BUSY.includes(d.status)) return ['running', 'publicando'];
  return d.status === 'success' ? ['success', 'no ar'] : ['failed', 'não publicou'];
};

const row = a =>
  h(
    'a',
    { class: 'it it-h', href: '#/start/app/' + a.id },
    h('span', { class: 'grow' }, h('b', {}, a.name), h('span', { class: 'hint block' }, hasUrl(a) ? a.domain_url || a.url : a.context_dir)),
    badge(...state(a)),
    icon('next'),
  );

async function projectStep(ids, page) {
  const load = async () => (await api('GET', '/api/apps')).filter(a => ids.includes(a.id));
  const list = h('div', { class: 'items' }),
    say = h('p', { class: 'hint mt4', role: 'status' }),
    hash = location.hash;
  let last = '';
  const paint = apps => {
    const states = apps.map(a => state(a)[0]),
      open = states.some(s => ['queued', 'running'].includes(s)),
      text = JSON.stringify(apps.map(a => [a.id, state(a), a.url]));
    if (text !== last) {
      fill(list, apps.map(row));
      say.textContent = open
        ? 'Saem duas de cada vez. Pode sair desta tela: as publicações continuam.'
        : states.includes('failed')
          ? 'Abra a que não publicou: o painel mostra o motivo e o que corrigir.'
          : 'Tudo no ar. Clique em cada parte para ver o endereço.';
    }
    last = text;
    return open;
  };
  let open = paint(await load());
  const node = page(
    2,
    'Publicando o projeto',
    'Cada parte é uma aplicação e pode ser publicada de novo sozinha.',
    list,
    say,
    h('div', { class: 'row mt5' }, h('a', { class: 'btn', href: '#/apps' }, 'Ver as aplicações')),
  );
  const tick = async () => {
    if (!node.isConnected || location.hash !== hash || !open) return;
    if (!document.hidden) open = paint(await load().catch(() => [])) || !last;
    setTimeout(tick, 2500);
  };
  setTimeout(tick, 2000);
  return node;
}

export { projectStep };
