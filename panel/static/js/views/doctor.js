/* Diagnóstico do ambiente. */
import { api } from '../core/api.js';
import { h } from '../core/dom.js';
import { count, sentence } from '../core/format.js';
import { icon } from '../core/icons.js';
import { render } from '../core/router.js';
import { EXTRA, can } from '../core/state.js';
import { alertBox, badge, btn, copy, ext, head, iconBtn, section } from '../core/ui.js';
import { updateSection } from './updates.js';

EXTRA.views.doctor = async () => {
  const r = await api('GET', '/api/doctor');
  const groups = [...new Set(r.items.map(i => i.group))];
  const row = i =>
    h(
      'div',
      { class: 'check' },
      h('span', { class: i.ok ? 't-ok' : i.required ? 't-bad' : 'faint' }, icon(i.ok ? 'ok' : i.required ? 'bad' : 'minus')),
      h(
        'div',
        { class: 'grow' },
        h('b', {}, i.name),
        !i.ok && [' ', badge(i.required ? 'failed' : 'skipped', i.required ? 'falta' : 'opcional')],
        i.detail &&
          h(
            'div',
            { class: 'hint wrap' },
            i.ok
              ? i.detail
              : sentence(i.detail.replace(' (opcional)', '').replace('não encontrado — serve para', 'não instalado. Serve para')),
          ),
        i.fix &&
          h(
            'div',
            { class: 'row mt1 nw' },
            /^https:\/\/\S+$/.test(i.fix) ? ext(i.fix, 'Como instalar') : h('code', { class: 'wrap' }, i.fix),
            /^(sudo|curl|pipx) /.test(i.fix) && iconBtn('copy', 'Copiar o comando', () => copy(i.fix), 'sm'),
          ),
      ),
    );
  return {
    node: h(
      'div',
      {},
      head(
        'Diagnóstico do ambiente',
        'O que o painel precisa para funcionar de verdade',
        btn('Verificar de novo', render, '', { icon: 'refresh' }),
      ),
      r.ok
        ? alertBox(
            'ok',
            'Tudo que é obrigatório está funcionando',
            r.optional_missing > 0 &&
              count(r.optional_missing, 'ferramenta opcional não instalada', 'ferramentas opcionais não instaladas') +
                '. Cada uma só faz falta no recurso dela.',
          )
        : alertBox(
            'bad',
            'Falta ' + count(r.required_missing, 'item obrigatório', 'itens obrigatórios'),
            'Resolva antes de publicar aplicações.',
          ),
      groups.map(g => section(g, null, r.items.filter(i => i.group === g).map(row))),
      can('admin') && (await updateSection()),
      h('p', { class: 'hint mt4' }, 'No servidor também dá para rodar ', h('code', {}, 'python -m panel doctor'), '.'),
    ),
  };
};
