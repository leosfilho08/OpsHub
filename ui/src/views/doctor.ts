/* Diagnóstico do ambiente. */
import { api } from '../core/api';
import { h } from '../core/dom';
import { count, sentence } from '../core/format';
import { icon, stateIcon } from '../core/icons';
import { render } from '../core/router';
import { EXTRA, can } from '../core/state';
import { alertBox, badge, btn, copy, ext, head, iconBtn, section } from '../core/ui';
import { installTools, toolsBox } from './doctor-tools';
import { updateSection } from './updates';

let fresh = false; // "Verificar de novo" pergunta a versão a cada ferramenta; abrir a página usa a última resposta

EXTRA.views.doctor = async () => {
  const again = fresh;
  fresh = false;
  const [r, job] = await Promise.all([
    api('GET', '/api/doctor' + (again ? '?fresh=1' : '')),
    can('admin') && api('GET', '/api/doctor/tools'),
  ]);
  const groups = [...new Set(r.items.map(i => i.group))];
  const tools = r.items.filter(i => i.install),
    box = can('admin') && toolsBox(tools, job),
    one = (i, label) =>
      box &&
      !box.running &&
      i.install &&
      tools.length > 1 &&
      btn(label, () => installTools([i.name]), 'sm', { 'aria-label': `${label}: ${i.name}` });
  const row = i =>
    h(
      'div',
      { class: 'check' },
      i.working
        ? h('span', {}, stateIcon('running'))
        : h('span', { class: i.ok ? 't-ok' : i.required ? 't-bad' : 'faint' }, icon(i.ok ? 'ok' : i.required ? 'bad' : 'minus')),
      h(
        'div',
        { class: 'grow' },
        h('b', {}, i.name),
        !i.ok && [
          ' ',
          i.working ? badge('running', 'baixando') : badge(i.required ? 'failed' : 'skipped', i.required ? 'falta' : 'opcional'),
        ],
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
            one(i, 'Instalar só esta'),
          ),
        i.install === 'update' && h('div', { class: 'row mt1' }, one(i, 'Atualizar só esta')),
      ),
    );
  return {
    node: h(
      'div',
      {},
      head(
        'Diagnóstico do ambiente',
        'O que o painel precisa para funcionar de verdade',
        btn('Verificar de novo', () => ((fresh = true), render()), '', { icon: 'refresh' }),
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
      groups.map(g => section(g as string, null, g === 'Ferramentas' && box && box.node, r.items.filter(i => i.group === g).map(row))),
      can('admin') && updateSection(),
      h('p', { class: 'hint mt4' }, 'No servidor também dá para rodar ', h('code', {}, 'python -m panel doctor'), '.'),
    ),
  };
};
