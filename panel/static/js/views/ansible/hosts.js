/* Ansible: aba Servidores. */
import { act, api } from '../../core/api.js';
import { fill, h } from '../../core/dom.js';
import { go } from '../../core/router.js';
import { can } from '../../core/state.js';
import { btn, empty, toast } from '../../core/ui.js';
import { AS, findingsBox, revalidate, same, saveBar } from './common.js';

export async function tabServidores(cfg) {
  const inv = AS.inv || cfg.inventory.map(x => ({ ...x }));
  const fb = h('div', {});
  fill(fb, findingsBox((AS.find || cfg.findings).filter(f => f.key === 'inventory')));
  const bar = h('div', {});
  const changed = () => {
    AS.inv = inv;
    if (same(inv, cfg.inventory)) AS.inv = null;
    fill(bar, saveBar(cfg));
    revalidate(cfg, fb);
  };
  const tbody = h('tbody', {});
  const row = (s, i) => {
    const dis = !cfg.can_edit,
      t = (k, w, type) =>
        h('input', {
          value: s[k],
          disabled: dis,
          style: `width:${w}`,
          ...(type ? { type } : {}),
          'aria-label': k,
          oninput: e => {
            s[k] = type === 'number' ? Number(e.target.value) : e.target.value.trim();
            changed();
          },
        });
    const g = h(
      'select',
      {
        disabled: dis,
        onchange: e => {
          s.group = e.target.value;
          changed();
        },
      },
      cfg.groups.map(([k, l]) => h('option', { value: k, selected: k === s.group }, l)),
    );
    return h(
      'tr',
      {},
      h('td', { 'data-label': 'Nome' }, t('name', '110px')),
      h('td', { 'data-label': 'Endereço' }, t('host', '170px')),
      h('td', { 'data-label': 'Função' }, g),
      h('td', { 'data-label': 'Usuário SSH' }, t('user', '90px')),
      h('td', { 'data-label': 'Porta' }, t('port', '70px', 'number')),
      h(
        'td',
        {},
        cfg.can_edit &&
          btn(
            'Remover',
            () => {
              inv.splice(i, 1);
              changed();
              draw();
            },
            'sm dan',
          ),
      ),
    );
  };
  const draw = () =>
    fill(
      tbody,
      inv.length
        ? inv.map(row)
        : h('tr', {}, h('td', { colspan: 6 }, empty('Nenhum servidor. Adicione o servidor de controle (OpsHub) e os workers.'))),
    );
  draw();
  const test = async e => {
    const b = e.target;
    b.disabled = true;
    const r = await act(() => api('POST', '/api/ansible/start', { mode: 'ping' }));
    b.disabled = false;
    if (r) {
      AS.job = r.id;
      AS.jobOffset = 0;
      AS.jobLog = '';
      go('#/ansible/executar');
    }
  };
  const node = h(
    'div',
    {},
    fb,
    h(
      'div',
      { class: 'card' },
      h('h2', {}, 'Servidores gerenciados'),
      h(
        'p',
        { class: 'muted' },
        'O Ansible entra em cada servidor por SSH, com a CHAVE que já está na máquina do painel (o painel guarda só o caminho, nunca a chave). Exatamente 1 servidor de “Controle”.',
      ),
      h(
        'table',
        {},
        h(
          'thead',
          {},
          h(
            'tr',
            {},
            ['Nome', 'Endereço (IP ou DNS)', 'Função', 'Usuário SSH', 'Porta', ''].map(x => h('th', {}, x)),
          ),
        ),
        tbody,
      ),
      cfg.can_edit &&
        h(
          'div',
          { class: 'row', style: 'margin-top:12px' },
          btn(
            '+ Adicionar servidor',
            () => {
              inv.push({
                name: '',
                host: '',
                group: inv.some(x => x.group === 'control') ? 'workers' : 'control',
                user: 'ubuntu',
                port: 22,
              });
              changed();
              draw();
            },
            'pri',
          ),
          btn('Importar da aba Servidores', async () => {
            const r = await act(() => api('POST', '/api/ansible/import-servers'));
            if (r) {
              if (!r.servers.length) return toast('Todos os servidores já estão aqui');
              inv.push(...r.servers);
              changed();
              draw();
              toast(r.servers.length + ' servidor(es) importado(s) — revise e salve');
            }
          }),
          can('dev') && btn('Testar conexão (ping)', test),
        ),
    ),
    bar,
  );
  return { node, poll: false };
}
