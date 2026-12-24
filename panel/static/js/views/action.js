/* Confirmação de ações abertas por link (Slack, Teams, WhatsApp). */
import { act, api } from '../core/api.js';
import { fill, h } from '../core/dom.js';
import { EXTRA } from '../core/state.js';
import { btn, kv } from '../core/ui.js';

async function viewAction(parts) {
  const token = decodeURIComponent(parts.slice(1).join('/'));
  let info;
  try {
    info = await api('GET', '/api/actions/preview?token=' + encodeURIComponent(token));
  } catch (e) {
    return {
      node: h(
        'div',
        { class: 'card', style: 'max-width:560px;margin:40px auto' },
        h('h2', {}, 'Link inválido ou expirado'),
        h('p', {}, e.message),
        h('a', { class: 'btn', href: '#/' }, 'Ir para o painel'),
      ),
    };
  }
  const result = h('div', {});
  const node = h(
    'div',
    { class: 'card', style: 'max-width:620px;margin:40px auto' },
    h('h2', {}, `${info.label}`),
    kv({ Aplicação: info.app, Pipeline: '#' + info.deployment, Commit: (info.commit || '') + (info.message ? ' — ' + info.message : '') }),
    info.checks &&
      h(
        'div',
        { style: 'margin-top:12px' },
        h('h3', {}, 'Verificações do rollback'),
        h(
          'ul',
          {},
          info.checks.map(c =>
            h('li', {}, (c.level === 'ok' ? '✔ ' : c.level === 'warn' ? '⚠ ' : '✘ ') + c.title + (c.detail ? ' — ' + c.detail : '')),
          ),
        ),
      ),
    info.can
      ? h(
          'div',
          { class: 'row', style: 'margin-top:16px' },
          btn(
            'Confirmar: ' + info.label,
            async () => {
              const r = await act(() => api('POST', '/api/actions/execute', { token }), 'Feito');
              if (r) {
                fill(
                  result,
                  h('p', { class: 'card okbox' }, r.message || 'Ação executada.'),
                  h(
                    'a',
                    { class: 'btn', href: `#/apps/${info.app_id}/pipelines${r.deployment ? '/' + r.deployment : ''}` },
                    'Abrir pipeline',
                  ),
                );
              }
            },
            info.action === 'reject' ? 'dan' : 'pri',
          ),
          h('a', { class: 'btn', href: '#/' }, 'Cancelar'),
        )
      : h(
          'div',
          { class: 'card warnbox', style: 'margin-top:16px' },
          h('b', {}, 'Não é possível executar: '),
          info.reason,
          h(
            'div',
            { style: 'margin-top:10px' },
            h('a', { class: 'btn', href: `#/apps/${info.app_id}/pipelines/${info.deployment}` }, 'Ver pipeline'),
          ),
        ),
    result,
    h(
      'p',
      { class: 'muted', style: 'font-size:12px;margin-top:14px' },
      'Abrir o link não executa nada: a ação só acontece quando você confirma, com seu perfil de acesso e uma única vez.',
    ),
  );
  return { node };
}

EXTRA.views.action = viewAction;
