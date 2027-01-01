/* Ferramentas do log do pipeline e teste de conexão com o repositório. */
import { act, api, saveText } from '../../core/api';
import { h } from '../../core/dom';
import { EXTRA } from '../../core/state';
import { alertBox, btn, copy, item, mark, menuBtn, modal } from '../../core/ui';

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
  const paint = () => {
    const text = only ? errLines() : full() || '(sem saída)';
    if (logEl.textContent !== text) logEl.textContent = text;
  };
  const toggle = h(
    'button',
    {
      class: 'btn sm',
      'aria-pressed': 'false',
      onclick: () => {
        only = !only;
        toggle.textContent = only ? 'Mostrar log completo' : 'Só linhas de erro';
        toggle.setAttribute('aria-pressed', String(only));
        paint();
      },
    },
    'Só linhas de erro',
  );
  const el = h(
    'div',
    { class: 'row logtools' },
    h('span', { class: 'hint grow' }, 'Log da etapa selecionada. Os segredos já vêm mascarados.'),
    toggle,
    btn('Copiar', () => copy(only ? errLines() : full()), 'sm'),
    menuBtn(
      'Baixar',
      item('download', 'Baixar esta etapa', () => {
        const s = getStage();
        saveText(`publicacao-${d.id}-${s ? (s.job ? s.label.replace(/[^\p{L}\p{N}]+/gu, '-') : s.name) : 'log'}.txt`, full());
      }),
      item('download', 'Baixar todas as etapas da Opsteira', () =>
        saveText(
          `publicacao-${d.id}.txt`,
          d.stages.map(s => `===== ${s.label || s.name} (${s.status}) =====\n${s.log || ''}`).join('\n\n'),
        ),
      ),
    ),
  );
  return { el, paint };
};

EXTRA.netCheck = async a => {
  const r = await act(() => api('POST', `/api/apps/${a.id}/net-check`));
  if (!r) return;
  const ok = r.steps.every(s => s.ok);
  modal(
    'Conexão com ' + r.host,
    h(
      'div',
      {},
      alertBox(
        ok ? 'ok' : 'warn',
        r.verdict,
        r.advice.length > 0 &&
          h(
            'ol',
            { class: 'm0' },
            r.advice.map(x => h('li', {}, x)),
          ),
      ),
      h(
        'div',
        { class: 'mt4' },
        r.steps.map(s =>
          h(
            'div',
            { class: 'check' },
            mark(s.ok ? 'ok' : 'bad'),
            h('div', {}, h('b', {}, s.label), h('div', { class: 'hint mono wrap' }, s.detail)),
          ),
        ),
      ),
      r.proxies.length > 0 && [
        h('h3', { class: 'mt5 mb2' }, 'Proxy desta máquina'),
        r.proxies.map(p =>
          h(
            'div',
            { class: 'check' },
            mark(p.resolves === null ? 'muted' : p.resolves ? 'ok' : 'bad'),
            h(
              'div',
              {},
              h('b', {}, p.source),
              h('div', { class: 'hint mono wrap' }, p.value),
              p.resolves === false && h('div', { class: 'hint' }, 'O nome não resolve'),
            ),
          ),
        ),
      ],
    ),
    null,
  );
};
