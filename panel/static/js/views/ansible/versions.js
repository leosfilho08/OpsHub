/* Ansible: aba Versões. */
import { act, api } from '../../core/api.js';
import { h } from '../../core/dom.js';
import { render } from '../../core/router.js';
import { ask, badge, btn, copy, empty, iconBtn, section } from '../../core/ui.js';
import { when } from '../inbox.js';

export async function tabVersoes(cfg) {
  const vs = await api('GET', '/api/ansible/versions');
  const pv = await api('GET', '/api/ansible/preview');
  const fmt = v =>
    Array.isArray(v) ? v.join(', ') || '(vazio)' : typeof v === 'boolean' ? (v ? 'ligado' : 'desligado') : v === '' ? '(vazio)' : String(v);
  const restore = async v => {
    if (
      (await ask(`Voltar a configuração para a versão #${v.id}?`)) &&
      (await act(() => api('POST', `/api/ansible/versions/${v.id}/restore`), 'Restaurada'))
    )
      render();
  };
  const version = (v, i) =>
    h(
      'div',
      { class: 'ver' },
      h(
        'div',
        { class: 'row between' },
        h(
          'div',
          { class: 'row' },
          h('b', {}, 'Versão ' + v.id),
          i === 0 && badge('success', 'atual'),
          h('span', { class: 'muted' }, [when(v.ts), v.user, v.note].filter(Boolean).join(' · ')),
        ),
        i > 0 && cfg.can_edit && btn('Restaurar', () => restore(v), 'sm', { icon: 'undo' }),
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
                ': de ',
                h('span', { class: 'del' }, fmt(c.from)),
                ' para ',
                h('span', { class: 'add' }, fmt(c.to)),
              ),
            ),
          )
        : h('div', { class: 'hint' }, 'sem diferença em relação à anterior'),
    );
  const file = (title, text) => [
    h(
      'div',
      { class: 'row between mt4 mb2' },
      h('h3', {}, title),
      iconBtn('copy', 'Copiar ' + title.toLowerCase(), () => copy(text), 'sm'),
    ),
    h('pre', { class: 'log' }, text),
  ];
  return {
    node: h(
      'div',
      { class: 'sections' },
      section(
        'Histórico de mudanças',
        'Cada vez que alguém salva, o painel guarda uma versão.',
        vs.length ? vs.map(version) : empty('Nenhuma versão salva ainda'),
      ),
      section(
        'Arquivos gerados',
        'É exatamente isto que o painel entrega ao Ansible, sem os segredos. Dá para copiar e rodar no terminal.',
        file('Comando', pv.command),
        file('Inventário', pv.inventory),
        file('Variáveis', pv.vars_yaml),
        file('Modelo do cofre', pv.vault_example),
      ),
    ),
    poll: false,
  };
}
