/* Avisos da página de status: manutenção marcada ou problema em andamento, com início e fim. */
import { act, api } from '../../core/api';
import { h } from '../../core/dom';
import { invalid, named } from '../../core/form';
import { render } from '../../core/router';
import { can } from '../../core/state';
import { dataTable } from '../../core/table';
import { ask, badge, btn, chk, empty, field, item, menu, modal } from '../../core/ui';

const HOUR = 3600;
const now = () => Date.now() / 1000;
const show = ts => new Date(ts * 1000).toLocaleString('pt-BR', { dateStyle: 'short', timeStyle: 'short' });

/** Segundos para o formato do campo de data e hora, no fuso de quem está na tela. */
const toField = ts => {
  const d = new Date(ts * 1000);
  return new Date(d.getTime() - d.getTimezoneOffset() * 6e4).toISOString().slice(0, 16);
};
const fromField = input => (input.value ? new Date(input.value).getTime() / 1000 : 0);

const situation = n =>
  n.ends_at <= now() ? badge('skipped', 'encerrado') : n.starts_at > now() ? badge('info', 'programado') : badge('warning', 'no ar');

function edit(base, n?) {
  const start = n ? n.starts_at : Math.ceil(now() / HOUR) * HOUR,
    title = h('input', { value: n ? n.title : '', maxlength: 120, placeholder: 'Manutenção no sábado' }),
    text = h('textarea', { rows: 4, maxlength: 2000, placeholder: 'O que muda para quem usa e o que a pessoa precisa fazer.' }),
    starts = h('input', { type: 'datetime-local', value: toField(start) }),
    ends = h('input', { type: 'datetime-local', value: toField(n ? n.ends_at : start + 2 * HOUR) }),
    [everyoneRow, everyone] = chk('Mostrar na página de todas as organizações', !!n && n.client_id == null);
  text.value = n ? n.text : '';
  named({ title, text, starts_at: starts, ends_at: ends });
  modal(
    n ? 'Editar aviso' : 'Novo aviso',
    h(
      'div',
      {},
      field('Título', title),
      field('Texto', text),
      h('div', { class: 'form' }, field('Início', starts), field('Fim previsto', ends)),
      h('p', { class: 'hint' }, 'O aviso aparece assim que você salvar, já com o horário marcado, e sai sozinho no fim.'),
      everyoneRow,
    ),
    async () => {
      if (!title.value.trim()) return invalid(title, 'Escreva o título');
      const body = {
        title: title.value,
        text: text.value,
        starts_at: fromField(starts),
        ends_at: fromField(ends),
        everyone: everyone.checked,
      };
      if (!(await act(() => api(n ? 'PUT' : 'POST', base + (n ? '/' + n.id : ''), body), n ? 'Aviso salvo' : 'Aviso no ar'))) return false;
      render();
    },
    n ? 'Salvar' : 'Publicar aviso',
  );
}

async function noticesTable(cid) {
  const base = `/api/clients/${cid}/notices`,
    rows = await api('GET', base),
    admin = can('admin');
  const end = async n => {
    const future = n.starts_at > now();
    if (
      !(await ask(future ? `Apagar o aviso "${n.title}"?` : `Encerrar o aviso "${n.title}"? Ele sai da página agora.`, {
        ok: future ? 'Apagar' : 'Encerrar',
      }))
    )
      return;
    if (await act(() => api('DELETE', `${base}/${n.id}`), future ? 'Aviso apagado' : 'Aviso encerrado')) render();
  };
  return dataTable({
    key: 'status-notices',
    title: 'Avisos',
    rows,
    size: 10,
    search: n => n.title + ' ' + n.text,
    placeholder: 'Buscar aviso',
    actions: admin && rows.length > 0 && btn('Novo aviso', () => edit(base), 'sm', { icon: 'plus' }),
    none: empty(
      'Nenhum aviso',
      'Avise sobre uma manutenção marcada ou um problema, com início e fim.',
      admin && btn('Novo aviso', () => edit(base), 'pri', { icon: 'plus' }),
    ),
    columns: [
      {
        name: 'Aviso',
        sort: n => n.title,
        cell: n => [h('b', { class: 'block' }, n.title), n.client_id == null && h('span', { class: 'hint' }, 'em todas as organizações')],
      },
      { name: 'Situação', cell: situation },
      { name: 'Período', sort: n => n.starts_at, cell: n => `${show(n.starts_at)} até ${show(n.ends_at)}` },
      {
        name: '',
        cls: 'act',
        cell: n =>
          admin &&
          n.ends_at > now() &&
          menu(
            'Ações do aviso ' + n.title,
            item('edit', 'Editar', () => edit(base, n)),
            item('trash', n.starts_at > now() ? 'Apagar' : 'Encerrar agora', () => end(n), { danger: true }),
          ),
      },
    ],
  });
}

export { noticesTable };
