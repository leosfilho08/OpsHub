/* Dependências com falha de segurança: o painel atualiza numa branch e abre um pull request; quem junta é sempre uma pessoa. */
import { act, api } from '../../core/api.js';
import { fill, h } from '../../core/dom.js';
import { ago, count } from '../../core/format.js';
import { can, staff } from '../../core/state.js';
import { badge, btn, ext, section, toggle } from '../../core/ui.js';

const STATE = {
  working: ['running', 'conferindo'],
  open: ['success', 'pull request aberto'],
  nothing: ['skipped', 'nada a atualizar'],
  failed: ['failed', 'não saiu'],
};
const line = i =>
  h(
    'li',
    {},
    h('span', { class: 'mono' }, i.name),
    ` ${i.before}`,
    i.after && ` para ${i.after}`,
    i.major && ', pede uma versão principal nova',
  );

const result = c =>
  h(
    'div',
    { class: 'mt4' },
    h('div', { class: 'row' }, badge(...STATE[c.status]), h('span', { class: 'hint' }, ago(c.created_at)), c.url && ext(c.url, c.title)),
    c.detail.note && h('p', { class: 'mt2' }, c.detail.note),
    ['changed', 'left'].map(
      k =>
        (c.detail[k] || []).length > 0 &&
        h(
          'details',
          { class: 'plain mt2' },
          h(
            'summary',
            {},
            k === 'changed'
              ? count(c.detail[k].length, 'pacote atualizado', 'pacotes atualizados')
              : count(c.detail[k].length, 'pacote ficou de fora', 'pacotes ficaram de fora'),
          ),
          h('ul', {}, c.detail[k].map(line)),
        ),
    ),
  );

/** Só para a equipe, e só quando o repositório é do GitHub ou do GitLab. */
function dependencies(a) {
  const box = h('div', { class: 'mt6' });
  const load = async () => {
    const d = await api('GET', `/api/apps/${a.id}/changes`).catch(() => null);
    if (!d || !d.supported) return;
    const last = d.changes.find(c => c.kind === 'deps'),
      working = last && last.status === 'working';
    const [row, auto] = toggle(
      'Conferir toda semana',
      'Quando houver o que corrigir, o painel abre um pull request e avisa. Ele nunca junta sozinho.',
      d.auto,
      { disabled: !staff('dev') },
    );
    auto.onchange = async () => {
      if (
        !(await act(
          () => api('PUT', `/api/apps/${a.id}/dependencies`, { auto: auto.checked }),
          auto.checked ? 'Conferência semanal ligada' : 'Conferência semanal desligada',
        ))
      )
        auto.checked = !auto.checked;
    };
    fill(
      box,
      section(
        'Dependências',
        'Procura pacotes com falha de segurança conhecida e abre um pull request com as versões corrigidas.',
        can('dev') &&
          btn(
            'Conferir e abrir o pull request',
            async () => {
              if (await act(() => api('POST', `/api/apps/${a.id}/dependencies`))) await load();
            },
            '',
            { disabled: working },
          ),
        h('div', { class: 'mt4' }, row),
        last && result(last),
      ),
    );
    if (working) setTimeout(() => box.isConnected && load(), 3000);
  };
  load();
  return box;
}

export { dependencies };
