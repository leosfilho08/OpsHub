/* Ansible: aba Versões. */
import { act, api } from '../../core/api.js';
import { h } from '../../core/dom.js';
import { render } from '../../core/router.js';
import { ask, badge, btn, empty } from '../../core/ui.js';
import { when } from '../inbox.js';

export async function tabVersoes(cfg) {
  const vs = await api('GET', '/api/ansible/versions');
  const pv = await api('GET', '/api/ansible/preview');
  const fmt = v =>
    Array.isArray(v) ? v.join(', ') || '(vazio)' : typeof v === 'boolean' ? (v ? 'ligado' : 'desligado') : v === '' ? '(vazio)' : String(v);
  return {
    node: h(
      'div',
      {},
      h(
        'div',
        { class: 'card' },
        h('h2', {}, 'Histórico de mudanças'),
        vs.length
          ? vs.map((v, i) =>
              h(
                'div',
                { class: 'ver' },
                h(
                  'div',
                  { class: 'row' },
                  h('b', {}, '#' + v.id),
                  h('span', { class: 'muted' }, `${when(v.ts)} · ${v.user}` + (v.note ? ' · ' + v.note : '')),
                  i === 0 && badge('success', 'atual'),
                  i > 0 &&
                    cfg.can_edit &&
                    btn(
                      'Restaurar esta versão',
                      async () => {
                        if (
                          (await ask(`Voltar a configuração para a versão #${v.id}?`)) &&
                          (await act(() => api('POST', `/api/ansible/versions/${v.id}/restore`), 'Restaurada'))
                        )
                          render();
                      },
                      'sm right',
                    ),
                ),
                v.changes.length
                  ? h(
                      'ul',
                      { class: 'diffl' },
                      v.changes.map(c =>
                        h(
                          'li',
                          {},
                          h('b', {}, c.label),
                          ': ',
                          h('span', { class: 'del' }, fmt(c.from)),
                          ' → ',
                          h('span', { class: 'add' }, fmt(c.to)),
                        ),
                      ),
                    )
                  : h('div', { class: 'muted' }, 'sem diferença em relação à anterior'),
              ),
            )
          : empty('Nenhuma versão salva ainda.'),
      ),
      h(
        'div',
        { class: 'card' },
        h('h2', {}, 'Arquivos gerados (sem segredos)'),
        h('p', { class: 'muted' }, 'É exatamente isto que o painel entrega ao Ansible. Você pode copiar para rodar à mão no terminal.'),
        h('h4', {}, 'Comando'),
        h('pre', { class: 'log' }, pv.command),
        h('h4', {}, 'Inventário'),
        h('pre', { class: 'log' }, pv.inventory),
        h('h4', {}, 'Variáveis'),
        h('pre', { class: 'log' }, pv.vars_yaml),
        h('h4', {}, 'Cofre (modelo — valores não são exibidos)'),
        h('pre', { class: 'log' }, pv.vault_example),
      ),
    ),
    poll: false,
  };
}
