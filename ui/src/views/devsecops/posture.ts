/* DevSecOps: aba Postura e runtime. */
import { api } from '../../core/api';
import { h } from '../../core/dom';
import { sentence } from '../../core/format';
import { linked } from '../../core/places';
import { badge, mark, section } from '../../core/ui';
import { sevBadge } from './common';

const row = (state, x) =>
  h(
    'div',
    { class: 'check' },
    h(
      'div',
      { class: 'grow' },
      h('div', {}, x.title),
      x.detail && h('div', { class: 'hint' }, x.detail),
      !x.ok && x.hint && h('div', { class: 'hint' }, mark('next', linked(sentence(x.hint)))),
    ),
    state,
  );

const hostState = x => (x.ok === null ? badge('skipped', 'não deu para ver') : x.ok ? badge('success', 'ok') : sevBadge(x.severity));

export async function tabPosture() {
  const [host, runtime] = await Promise.all([api('GET', '/api/secops/host'), api('GET', '/api/secops/runtime')]);
  // o que precisa de atenção primeiro
  const order = x => (x.ok === false ? 0 : x.ok === null ? 1 : 2);
  return h(
    'div',
    { class: 'sections' },
    section(
      'Containers em execução',
      'Compara cada container com o que o painel implantou: privilégios, capacidades, acesso ao Docker, rede do host e imagem trocada.',
      runtime.length
        ? runtime.map(x => row(sevBadge(x.severity), x))
        : mark('ok', 'Nenhum desvio encontrado nos containers das aplicações.'),
    ),
    section(
      'Servidor',
      'Conferências só de leitura, baseadas no CIS. Os itens graves também viram alertas em Verificações automáticas.',
      [...host].sort((a, b) => order(a) - order(b)).map(x => row(hostState(x), x)),
    ),
  );
}
