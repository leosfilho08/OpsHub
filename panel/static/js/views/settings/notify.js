/* Cartão Notificações (webhooks, WhatsApp e e-mail). */
import { act, api } from '../../core/api.js';
import { h } from '../../core/dom.js';
import { EXTRA } from '../../core/state.js';
import { btn, field } from '../../core/ui.js';

EXTRA.notifyCard = (nt, nf) => {
  const wa = nt.whatsapp || {},
    f = {};
  const chan = (nt.channels || []).map(c => ({ slack: 'Slack', teams: 'Teams', discord: 'Discord', generic: 'Webhook' })[c]).join(', ');
  return h(
    'div',
    { class: 'card' },
    h('h2', {}, 'Notificações'),
    h(
      'p',
      { class: 'muted' },
      'Slack, Teams e Discord recebem mensagens formatadas com botões. WhatsApp usa a API oficial (Cloud API da Meta). Os botões Aprovar/Rollback abrem uma tela de confirmação no painel — nada é executado só de abrir o link.',
    ),
    h(
      'div',
      { class: 'form' },
      field(
        'Webhooks (um por linha — Slack, Teams ou Discord)' + (chan ? ' · ativos: ' + chan : ''),
        (nf.webhook = h(
          'textarea',
          { rows: 3, placeholder: 'https://hooks.slack.com/services/...\nhttps://empresa.webhook.office.com/...', class: 'mono' },
          nt.webhook || '',
        )),
      ),
      field(
        'URL pública do painel (necessária para os botões)',
        (f.public_url = h('input', { value: nt.public_url || '', placeholder: 'https://painel.empresa.com.br' })),
      ),
      field('WhatsApp — ID do número (Cloud API)', (f.wa_phone = h('input', { value: wa.phone_id || '', placeholder: '123456789012345' }))),
      field('WhatsApp — token', (f.wa_token = h('input', { type: 'password', placeholder: wa.has_token ? '•••••• (definido)' : '' }))),
      field(
        'WhatsApp — destinos (DDI+DDD+número, separados por vírgula)',
        (f.wa_to = h('input', { value: wa.to || '', placeholder: '5581999990000' })),
      ),
      field('Servidor SMTP', (nf.smtp_host = h('input', { value: nt.smtp_host, placeholder: 'smtp.empresa.com' }))),
      field('Porta SMTP', (nf.smtp_port = h('input', { type: 'number', value: nt.smtp_port }))),
      field('Usuário SMTP', (nf.smtp_user = h('input', { value: nt.smtp_user }))),
      field(
        'Senha SMTP',
        (nf.smtp_password = h('input', { type: 'password', placeholder: nt.has_smtp_password ? '•••••• (definida)' : '' })),
      ),
      field('De', (nf.smtp_from = h('input', { value: nt.smtp_from }))),
      field('Para (separe por vírgula)', (nf.smtp_to = h('input', { value: nt.smtp_to }))),
    ),
    h(
      'div',
      { style: 'margin-top:10px' },
      nt.all_events.map(ev => {
        const c = h('input', { type: 'checkbox', checked: nt.events.includes(ev), style: 'width:auto' });
        c.dataset.ev = ev;
        return h('label', { class: 'opt' }, c, ev);
      }),
    ),
    !nt.public_url && h('p', { class: 'muted' }, 'Sem a URL pública, as mensagens saem sem botões de ação.'),
    nt.webhook &&
      h(
        'p',
        { class: 'muted' },
        'Para trocar os webhooks, apague o campo e cole as novas URLs (por segurança só mostramos o começo delas).',
      ),
    h(
      'div',
      { class: 'row', style: 'margin-top:12px' },
      btn(
        'Salvar',
        async () => {
          const b = {};
          for (const k of Object.keys(nf)) b[k] = nf[k].value;
          if (!b.smtp_password) delete b.smtp_password;
          b.public_url = f.public_url.value;
          b.whatsapp = { phone_id: f.wa_phone.value, to: f.wa_to.value, ...(f.wa_token.value ? { token: f.wa_token.value } : {}) };
          b.events = [...document.querySelectorAll('[data-ev]')].filter(c => c.checked).map(c => c.dataset.ev);
          await act(() => api('PUT', '/api/notifications', b), 'Notificações salvas');
        },
        'pri',
      ),
      btn('Enviar teste', () => act(() => api('POST', '/api/notifications/test'), 'Teste enviado')),
    ),
  );
};
