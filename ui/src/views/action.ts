/* Confirmação de ações abertas por link (Slack, Teams, WhatsApp, Telegram). */
import { asError } from '../core/errors';
import { act, api } from '../core/api';
import { fill, h } from '../core/dom';
import { EXTRA } from '../core/state';
import { alertBox, btn, kv, mark } from '../core/ui';

async function viewAction(parts) {
  const token = decodeURIComponent(parts.slice(1).join('/'));
  let info;
  try {
    info = await api('GET', '/api/actions/preview?token=' + encodeURIComponent(token));
  } catch (e) {
    return {
      node: h(
        'div',
        { class: 'card solo' },
        h('h2', {}, 'Link inválido ou expirado'),
        h('p', {}, asError(e).message),
        h('a', { class: 'btn', href: '#/' }, 'Ir para o painel'),
      ),
    };
  }
  const result = h('div', {});
  const node = h(
    'div',
    { class: 'card solo' },
    h('h2', {}, `${info.label}`),
    kv({ Aplicação: info.app, Publicação: '#' + info.deployment, Commit: (info.commit || '') + (info.message ? ', ' + info.message : '') }),
    info.checks &&
      h(
        'div',
        { class: 'mt3' },
        h('h3', {}, 'Verificações antes de voltar'),
        h(
          'div',
          {},
          info.checks.map(c =>
            h(
              'div',
              { class: 'check' },
              mark(c.level === 'ok' ? 'ok' : c.level === 'warn' ? 'warn' : 'bad', c.title, c.detail && ': ' + c.detail),
            ),
          ),
        ),
      ),
    info.can
      ? h(
          'div',
          { class: 'row mt4' },
          btn(
            'Confirmar: ' + info.label,
            async () => {
              const r = await act(() => api('POST', '/api/actions/execute', { token }), 'Feito');
              if (r) {
                fill(
                  result,
                  h('div', { class: 'mt4 mb3' }, alertBox('ok', r.message || 'Ação executada.')),
                  h(
                    'a',
                    { class: 'btn', href: `#/apps/${info.app_id}/pipelines${r.deployment ? '/' + r.deployment : ''}` },
                    'Abrir a publicação',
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
          { class: 'mt4' },
          alertBox(
            'warn',
            'Não é possível executar',
            info.reason,
            h('a', { class: 'btn sm', href: `#/apps/${info.app_id}/pipelines/${info.deployment}` }, 'Ver a publicação'),
          ),
        ),
    result,
    h(
      'p',
      { class: 'hint mt4' },
      'Abrir o link não executa nada: a ação só acontece quando você confirma, com seu perfil de acesso e uma única vez.',
    ),
  );
  return { node };
}

EXTRA.views.action = viewAction;
