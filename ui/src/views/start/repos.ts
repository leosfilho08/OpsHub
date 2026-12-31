/* Repositórios da conta Git conectada (aqui mesmo ou em Integrações): escolher um preenche o endereço e já lê o projeto. */
import { api } from '../../core/api';
import { fill, h } from '../../core/dom';
import { count } from '../../core/format';
import { icon } from '../../core/icons';
import { can, staff } from '../../core/state';
import { alertBox, badge, skeleton } from '../../core/ui';
import { connectAccount } from './connect';

const SHOWN = 8;

const askAdmin = () =>
  h(
    'p',
    { class: 'hint mt3' },
    'Para escolher em uma lista e não colar mais tokens, peça para um administrador conectar o GitHub ou o GitLab e liberar a conta para os desenvolvedores.',
  );

const pasteTitle = () => h('h2', { class: 'mt5' }, 'Ou cole o endereço');

/** onPick(repositório) roda quando a pessoa escolhe. covers(endereço): a conta conectada baixa este endereço? */
function repoPicker(onPick) {
  const box = h('div', { class: 'mb5' }),
    list = h('div', { class: 'items' }),
    more = h('p', { class: 'hint mt3', role: 'status' });
  let hosts: string[] = [];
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
    if (!d) return fill(box);
    if (!can('admin') && !d.connected.length) return fill(box, askAdmin());
    const account = can('admin') && connectAccount(d, load);
    if (!d.connected.length) return fill(box, account, pasteTitle());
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
      more.textContent = !d.repos.length
        ? 'A conta está conectada, mas ainda não alcança nenhum repositório.'
        : !hits.length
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
      account,
      pasteTitle(),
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
