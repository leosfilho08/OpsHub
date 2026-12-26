/* Repositórios da conta Git conectada em Integrações: escolher um preenche o endereço e já lê o projeto. */
import { api } from '../../core/api.js';
import { fill, h } from '../../core/dom.js';
import { count } from '../../core/format.js';
import { icon } from '../../core/icons.js';
import { can, staff } from '../../core/state.js';
import { alertBox, badge, skeleton } from '../../core/ui.js';

const SHOWN = 8;

const connect = () =>
  h(
    'p',
    { class: 'hint mt3' },
    'Para escolher em uma lista e não colar mais tokens, ',
    h('a', { href: '#/integrations/codigo' }, 'conecte a conta do GitHub ou do GitLab'),
    ' uma vez.',
  );

/** onPick(repositório) roda quando a pessoa escolhe. covers(endereço): a conta conectada baixa este endereço? */
function repoPicker(onPick) {
  const box = h('div', { class: 'mb5' }),
    list = h('div', { class: 'items' }),
    more = h('p', { class: 'hint mt3', role: 'status' });
  let hosts = [];
  const row = r =>
    h(
      'button',
      { class: 'it it-h', type: 'button', onclick: () => onPick(r) },
      h(
        'span',
        { class: 'grow' },
        h('b', {}, r.name),
        r.private && [' ', badge('skipped', 'privado')],
        h('span', { class: 'hint block' }, r.app ? 'já publicado como ' + r.app.name : r.provider),
      ),
      icon('next'),
    );
  const load = async () => {
    fill(box, skeleton(3));
    const d = await api('GET', '/api/git/repos').catch(() => null);
    if (!d || !d.connected.length) return fill(box, can('admin') && connect());
    hosts = d.repos.map(r => new URL(r.url).host);
    const search = h('input', {
      type: 'search',
      placeholder: 'Buscar repositório',
      'aria-label': 'Buscar repositório',
      autocomplete: 'off',
    });
    const paint = () => {
      const words = search.value.trim().toLowerCase(),
        hits = d.repos.filter(r => r.name.toLowerCase().includes(words));
      fill(list, hits.slice(0, SHOWN).map(row));
      more.textContent = !hits.length
        ? 'Nenhum repositório com esse nome nesta conta.'
        : hits.length > SHOWN
          ? `Mostrando ${SHOWN} de ${count(hits.length, 'repositório', 'repositórios')}, do mais recente para o mais antigo. Digite para achar outro.`
          : '';
    };
    search.oninput = paint;
    paint();
    fill(
      box,
      d.problems.map(p => h('div', { class: 'mb3' }, alertBox('warn', 'Parte da conta não respondeu', p))),
      d.repos.length > SHOWN && h('div', { class: 'mb3' }, search),
      list,
      more,
      h('h2', { class: 'mt5' }, 'Ou cole o endereço'),
    );
  };
  if (staff('dev')) load();
  return {
    node: box,
    covers: url => {
      try {
        return hosts.includes(new URL(url).host);
      } catch {
        return false;
      }
    },
  };
}

export { repoPicker };
