/* Ajustes da rede: as faixas de portas que o painel usa e as que ele nunca deve usar. */
import { act, api } from '../../core/api.js';
import { h } from '../../core/dom.js';
import { count } from '../../core/format.js';
import { render } from '../../core/router.js';
import { can } from '../../core/state.js';
import { btn, field, kv, section } from '../../core/ui.js';

async function tabSettings() {
  const s = await api('GET', '/api/network/settings');
  const off = !can('admin');
  const port = (value, label) => h('input', { type: 'number', min: 1024, max: 65535, value, disabled: off, 'aria-label': label });
  const rows = s.ranges.map(r => ({ ...r, a: port(r.first, r.label + ': primeira porta'), b: port(r.last, r.label + ': última porta') }));
  const reserved = h('input', { class: 'mono', value: s.reserved.join(', '), placeholder: '13200, 16080', disabled: off });
  const save = async () => {
    const body = { ranges: Object.fromEntries(rows.map(r => [r.key, [r.a.value, r.b.value]])), reserved: reserved.value };
    if (await act(() => api('PUT', '/api/network/settings', body), 'Ajustes salvos')) render();
  };
  const reset = () => rows.forEach(r => ([r.a.value, r.b.value] = r.default));
  return {
    body: h(
      'div',
      { class: 'sections' },
      section(
        'Faixas de portas',
        'De onde o painel tira a porta de cada coisa nova. O que já existe continua na porta em que está.',
        rows.map(r =>
          field(
            r.label,
            h('div', { class: 'range' }, r.a, h('span', { class: 'muted' }, 'até'), r.b),
            '',
            r.key === 'test'
              ? 'Usadas só enquanto a versão nova é conferida.'
              : count(r.used, 'porta em uso', 'portas em uso') + ' nesta faixa.',
          ),
        ),
      ),
      section(
        'Portas que o painel não deve usar',
        'Guarde aqui portas de outros programas que nem sempre estão ligados.',
        field('Portas, separadas por vírgula', reserved),
        !off && h('div', { class: 'row mt4' }, btn('Salvar ajustes', save, 'pri'), btn('Preencher com o padrão', reset, 'ghost')),
      ),
      section(
        'Endereço do painel',
        'Definido ao ligar o OpsHub, pelas variáveis PANEL_BIND e PANEL_PORT.',
        kv({ Porta: String(s.panel_port), 'Quem alcança': s.panel_open ? 'outros aparelhos da rede' : 'só este computador' }),
      ),
    ),
  };
}

export { tabSettings };
