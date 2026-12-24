/* Ferramentas do log do pipeline e teste de conexão com o repositório. */
import { act, api, saveText } from '../../core/api.js';
import { h } from '../../core/dom.js';
import { EXTRA } from '../../core/state.js';
import { badge, btn, copy, modal } from '../../core/ui.js';

EXTRA.logTools = (d, getStage, logEl) => {
  const full = () => {
    const s = getStage();
    return s ? s.log || '' : '';
  };
  const errLines = () =>
    full()
      .split('\n')
      .filter(l => /error|erro|fatal|failed|falh|denied|negad|timed out|✘|✖|traceback|exception/i.test(l))
      .join('\n') || '(nenhuma linha de erro)';
  let only = false;
  const toggle = h(
    'button',
    {
      class: 'btn sm',
      'aria-pressed': 'false',
      onclick: () => {
        only = !only;
        toggle.textContent = only ? 'Mostrar log completo' : 'Só linhas de erro';
        toggle.setAttribute('aria-pressed', String(only));
        if (only) logEl.dataset.filtered = '1';
        else delete logEl.dataset.filtered;
        logEl.textContent = only ? errLines() : full() || '(sem saída)';
      },
    },
    'Só linhas de erro',
  );
  return h(
    'div',
    { class: 'row logtools' },
    h('span', { class: 'muted' }, 'Log da etapa selecionada · segredos já vêm mascarados'),
    toggle,
    btn('Copiar', () => copy(only ? errLines() : full()), 'sm'),
    btn(
      'Baixar .txt',
      () => {
        const s = getStage();
        saveText(`pipeline-${d.id}-${s ? s.name : 'log'}.txt`, full());
      },
      'sm',
    ),
    btn(
      'Baixar tudo',
      () =>
        saveText(`pipeline-${d.id}.txt`, d.stages.map(s => `===== ${s.label || s.name} (${s.status}) =====\n${s.log || ''}`).join('\n\n')),
      'sm',
    ),
  );
};

EXTRA.netCheck = async (a, b) => {
  b.disabled = true;
  const old = b.textContent;
  b.textContent = 'Testando…';
  const r = await act(() => api('POST', `/api/apps/${a.id}/net-check`));
  b.disabled = false;
  b.textContent = old;
  if (!r) return;
  modal(
    'Teste de conexão — ' + r.host,
    h(
      'div',
      {},
      h(
        'table',
        {},
        h(
          'thead',
          {},
          h(
            'tr',
            {},
            ['Teste', 'Resultado', 'Detalhe'].map(x => h('th', {}, x)),
          ),
        ),
        h(
          'tbody',
          {},
          r.steps.map(s =>
            h(
              'tr',
              {},
              h('td', {}, s.label),
              h('td', {}, badge(s.ok ? 'success' : 'failed', s.ok ? 'ok' : 'falhou')),
              h('td', { class: 'mono muted' }, s.detail),
            ),
          ),
        ),
      ),
      r.proxies.length
        ? h(
            'div',
            { style: 'margin-top:12px' },
            h('b', {}, 'Proxy configurado nesta máquina'),
            h(
              'table',
              {},
              h(
                'thead',
                {},
                h(
                  'tr',
                  {},
                  ['Onde', 'Valor (senha oculta)', 'O nome resolve?'].map(x => h('th', {}, x)),
                ),
              ),
              h(
                'tbody',
                {},
                r.proxies.map(p =>
                  h(
                    'tr',
                    {},
                    h('td', {}, p.source),
                    h('td', { class: 'mono' }, p.value),
                    h('td', {}, p.resolves === null ? '—' : badge(p.resolves ? 'success' : 'failed', p.resolves ? 'sim' : 'NÃO')),
                  ),
                ),
              ),
            ),
          )
        : h('p', { class: 'muted' }, 'Nenhum proxy configurado.'),
      h(
        'div',
        { class: 'card ' + (r.steps.every(s => s.ok) ? 'okbox' : 'warnbox'), style: 'margin-top:12px' },
        h('b', {}, r.verdict),
        r.advice.length
          ? h(
              'ol',
              {},
              r.advice.map(x => h('li', {}, x)),
            )
          : null,
      ),
    ),
  );
};
