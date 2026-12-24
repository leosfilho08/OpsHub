/* Reconstruir nesta máquina: aparece quando o painel conhece itens que não existem no Docker deste computador. */
import { act, api } from '../core/api.js';
import { h } from '../core/dom.js';
import { when } from '../core/format.js';
import { render } from '../core/router.js';
import { ask, badge } from '../core/ui.js';

const KIND = { database: 'banco', service: 'serviço', volume: 'volume', app: 'aplicação' };
const STEP = {
  waiting: ['pending', 'na fila'],
  running: ['running', 'fazendo'],
  ok: ['success', 'pronto'],
  manual: ['warning', 'precisa de você'],
  failed: ['failed', 'falhou'],
};

const table = (cols, rows) =>
  h(
    'table',
    {},
    h(
      'thead',
      {},
      h(
        'tr',
        {},
        cols.map(c => h('th', {}, c)),
      ),
    ),
    h('tbody', {}, rows),
  );

const missingRow = i =>
  h(
    'tr',
    {},
    h('td', {}, h('b', {}, i.name), ' ', badge('skipped', KIND[i.kind] || i.kind)),
    h('td', {}, i.action),
    h('td', {}, i.warning ? badge('warning', i.warning) : i.backup_at ? when(i.backup_at) : ''),
  );

const stepRow = s =>
  h(
    'tr',
    {},
    h('td', {}, h('b', {}, s.name), ' ', badge('skipped', KIND[s.kind] || s.kind)),
    h('td', {}, badge(...(STEP[s.status] || ['pending', s.status]))),
    h('td', { class: 'muted' }, s.detail || s.action),
  );

const start = async () => {
  const yes = await ask(
    'O painel vai recriar os itens da lista, um de cada vez: bancos e volumes com o último backup e aplicações no mesmo commit. O que já existe neste computador não é alterado. Continuar?',
  );
  if (yes && (await act(() => api('POST', '/api/rebuild'), 'Reconstrução iniciada'))) render();
};

/** Cartão para o topo da página de Backups; vazio quando não falta nada. */
function rebuildCard(r) {
  if (!r || (!r.running && !r.missing.length && !r.steps.length)) return '';
  const pending = r.missing.length;
  return h(
    'div',
    { class: 'card', style: 'margin-bottom:14px' },
    h('h2', {}, r.running ? 'Reconstruindo nesta máquina…' : pending ? 'Reconstruir nesta máquina' : 'Reconstrução concluída'),
    h(
      'p',
      { class: 'muted' },
      r.running
        ? 'Pode sair desta página: o trabalho continua.'
        : pending
          ? 'Estes itens estão cadastrados no painel, mas não existem neste computador. Isso é normal depois de trazer um backup para uma máquina nova.'
          : 'Tudo o que está cadastrado existe neste computador.',
    ),
    r.steps.length ? table(['Item', 'Situação', 'Detalhe'], r.steps.map(stepRow)) : '',
    !r.running && pending ? table(['Falta aqui', 'O que será feito', 'Backup de'], r.missing.map(missingRow)) : '',
    !r.running && pending
      ? h('div', { style: 'margin-top:10px' }, h('button', { class: 'btn pri', onclick: start }, 'Reconstruir nesta máquina'))
      : '',
  );
}

export { rebuildCard };
