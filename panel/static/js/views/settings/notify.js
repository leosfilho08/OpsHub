/* Aba Avisos: um bloco por canal (Slack/Teams/Discord, WhatsApp, e-mail), cada um com a sua situação, o seu salvar e o seu teste. */
import { act, api } from '../../core/api.js';
import { fill, h } from '../../core/dom.js';
import { ago } from '../../core/format.js';
import { render } from '../../core/router.js';
import { secret } from '../../core/secret.js';
import { ask, badge, btn, chk, field, toast } from '../../core/ui.js';

const link = (href, text) => h('a', { href, target: '_blank', rel: 'noopener noreferrer' }, text + ' ↗');
const put = (body, msg) => act(() => api('PUT', '/api/notifications', body), msg);

// Reconhece o serviço pelo endereço enquanto a pessoa cola
const kindOf = u =>
  /hooks\.slack\.com/i.test(u)
    ? 'Slack'
    : /webhook\.office\.com|office365\.com\/webhook|\.logic\.azure\.com|powerautomate/i.test(u)
      ? 'Microsoft Teams'
      : /discord(app)?\.com\/api\/webhooks/i.test(u)
        ? 'Discord'
        : 'um serviço próprio';

function state(ready, last, problem) {
  if (problem) return badge('failed', 'precisa de atenção');
  if (!ready) return badge('skipped', 'desligado');
  if (!last) return badge('info', 'pronto, falta testar');
  return badge(last.ok ? 'success' : 'failed', last.ok ? 'funcionando' : 'com erro');
}

// Mostra o que cada destino respondeu ao teste
async function test(channel, out) {
  fill(out, h('p', { class: 'muted' }, 'Enviando a mensagem de teste…'));
  let r;
  try {
    r = await api('POST', '/api/notifications/test', { channel });
  } catch (e) {
    return fill(out, h('div', { class: 'note warn' }, e.message));
  }
  fill(
    out,
    r.results.map(x =>
      h(
        'div',
        { class: 'note ' + (x.ok ? 'ok' : 'bad') },
        h('b', {}, x.target),
        x.ok ? ': enviado. Confira se a mensagem apareceu.' : ': não chegou. ' + x.detail,
      ),
    ),
  );
}

function channel(id, title, hint, { ready, last, problem }, build) {
  const out = h('div', { role: 'status', 'aria-live': 'polite' });
  if (last && !last.ok) out.append(h('div', { class: 'note bad' }, `Último envio falhou ${ago(last.at)}: ${last.detail}`));
  return h(
    'details',
    { class: 'card chan', id: 'canal-' + id, open: !!problem || (last && !last.ok) },
    h('summary', {}, h('div', { class: 'grow' }, h('h2', {}, title), h('span', { class: 'hint' }, hint)), state(ready, last, problem)),
    h('div', { class: 'in' }, problem && h('div', { class: 'note bad' }, problem), build(out), out),
  );
}

const buttons = (...b) => h('div', { class: 'row', style: 'margin-top:14px' }, b);

function chatChannel(nt) {
  return channel(
    'webhook',
    'Slack, Teams ou Discord',
    nt.webhooks.length ? nt.webhooks.map(w => w.label).join(', ') : 'Mensagem em um canal da equipe',
    { ready: nt.has_webhook, last: nt.last.webhook },
    out => {
      const url = h('input', { class: 'mono', placeholder: 'https://hooks.slack.com/services/…', autocomplete: 'off', inputmode: 'url' });
      const found = h('div', { class: 'hint', role: 'status' });
      url.oninput = () => (found.textContent = /^https?:\/\/./.test(url.value.trim()) ? 'Reconhecido: ' + kindOf(url.value) : '');
      return [
        h(
          'p',
          { class: 'muted' },
          'Crie um “webhook de entrada” no canal que vai receber os avisos e cole o endereço aqui: ',
          link('https://api.slack.com/messaging/webhooks', 'Slack'),
          ' · ',
          link('https://support.microsoft.com/pt-br/office/8ae491c7-0394-4861-ba59-055e33f75498', 'Teams'),
          ' · ',
          link('https://support.discord.com/hc/pt-br/articles/228383668', 'Discord'),
        ),
        nt.webhooks.length > 0 &&
          h(
            'ul',
            { class: 'hooks' },
            nt.webhooks.map((w, i) =>
              h(
                'li',
                {},
                badge('info', w.label),
                h('span', { class: 'mono' }, `${w.host}/…${w.tail}`),
                btn(
                  'Remover',
                  async () => {
                    if ((await ask(`Remover este endereço do ${w.label}?`)) && (await put({ webhook_remove: i }, 'Endereço removido')))
                      render();
                  },
                  'sm dan',
                ),
              ),
            ),
          ),
        field('Endereço do webhook', url),
        found,
        buttons(
          btn(
            'Adicionar',
            async () => {
              if (!url.value.trim()) return toast('Cole o endereço do webhook', true);
              if (await put({ webhook_add: url.value.trim() }, 'Endereço adicionado. Agora envie um teste')) render();
            },
            'pri',
          ),
          nt.has_webhook && btn('Enviar teste', () => test('webhook', out)),
        ),
      ];
    },
  );
}

function whatsappChannel(nt) {
  const wa = nt.whatsapp;
  return channel(
    'whatsapp',
    'WhatsApp',
    wa.ready ? 'Para ' + wa.to.split(',').length + ' número(s)' : 'Pela API oficial da Meta',
    { ready: wa.ready, last: nt.last.whatsapp, problem: wa.token_problem && 'O token salvo não serve: ' + wa.token_problem + '.' },
    out => {
      const phone = h('input', { value: wa.phone_id, placeholder: '123456789012345', inputmode: 'numeric', autocomplete: 'off' });
      const token = secret({ saved: wa.has_token && !wa.token_problem, placeholder: 'EAA…', label: 'Token de acesso do WhatsApp' });
      const to = h('input', { value: wa.to, placeholder: '5581999990000', inputmode: 'tel', autocomplete: 'off' });
      return [
        h(
          'ol',
          { class: 'howto' },
          h(
            'li',
            {},
            'No ',
            link('https://developers.facebook.com/apps', 'painel da Meta'),
            ', crie um aplicativo do tipo Empresa e adicione o produto WhatsApp.',
          ),
          h('li', {}, 'Em Configuração da API, copie o ID do número de telefone e o token.'),
          h(
            'li',
            {},
            'Quem vai receber precisa mandar antes uma mensagem para esse número: a Meta só libera texto livre por 24 horas depois disso.',
          ),
        ),
        h(
          'div',
          { class: 'form' },
          field('ID do número de telefone', phone),
          field('Token de acesso', token),
          field('Enviar para (DDI, DDD e número, separados por vírgula)', to),
        ),
        buttons(
          btn(
            'Salvar WhatsApp',
            async () => {
              if (await put({ whatsapp: { phone_id: phone.value.trim(), to: to.value, token: token.value } }, 'WhatsApp salvo')) render();
            },
            'pri',
          ),
          wa.ready && !wa.token_problem && btn('Enviar teste', () => test('whatsapp', out)),
          (wa.has_token || wa.phone_id) &&
            btn(
              'Remover',
              async () => {
                if ((await ask('Remover os dados do WhatsApp?')) && (await put({ whatsapp: { clear: true } }, 'WhatsApp removido')))
                  render();
              },
              'dan',
            ),
        ),
      ];
    },
  );
}

const MAIL = [
  ['Gmail', 'smtp.gmail.com', 587],
  ['Outlook / Microsoft 365', 'smtp.office365.com', 587],
];

function mailChannel(nt) {
  return channel(
    'email',
    'E-mail',
    nt.smtp_to
      ? 'Para ' + nt.smtp_to
      : nt.smtp_host
        ? 'Falta dizer para quem enviar. Senha e código de acesso já usam este e-mail'
        : 'Também usado em “esqueci minha senha” e no código de acesso',
    { ready: !!(nt.smtp_host && nt.smtp_to), last: nt.last.email },
    out => {
      const I = (value, placeholder, more) => h('input', { value: value || '', placeholder, autocomplete: 'off', ...more });
      const host = I(nt.smtp_host, 'smtp.empresa.com'),
        port = I(nt.smtp_port || 587, '587', { type: 'number', min: 1, max: 65535 }),
        user = I(nt.smtp_user, 'avisos@empresa.com'),
        pass = secret({ saved: nt.has_smtp_password, placeholder: 'senha ou senha de app', label: 'Senha do e-mail' }),
        from = I(nt.smtp_from, 'avisos@empresa.com'),
        to = I(nt.smtp_to, 'equipe@empresa.com, ti@empresa.com');
      return [
        h(
          'p',
          { class: 'muted' },
          'Preencher para: ',
          MAIL.map(([label, server, p]) =>
            h(
              'button',
              {
                type: 'button',
                class: 'btn sm',
                style: 'margin-right:6px',
                onclick: () => {
                  host.value = server;
                  port.value = p;
                },
              },
              label,
            ),
          ),
        ),
        h(
          'div',
          { class: 'form' },
          field('Servidor de envio (SMTP)', host),
          field('Porta', port),
          field('Usuário', user),
          field('Senha', pass),
          field('Remetente', from),
          field('Enviar para (separe por vírgula)', to),
        ),
        h(
          'p',
          { class: 'hint' },
          'O Gmail não aceita a senha normal: ',
          link('https://support.google.com/accounts/answer/185833?hl=pt-BR', 'crie uma senha de app'),
          '.',
        ),
        buttons(
          btn(
            'Salvar e-mail',
            async () => {
              const body = {
                smtp_host: host.value,
                smtp_port: port.value,
                smtp_user: user.value,
                smtp_from: from.value,
                smtp_to: to.value,
              };
              if (pass.value) body.smtp_password = pass.value;
              if (await put(body, 'E-mail salvo')) render();
            },
            'pri',
          ),
          nt.smtp_host && nt.smtp_to && btn('Enviar teste', () => test('email', out)),
          nt.smtp_host &&
            btn(
              'Remover',
              async () => {
                if (
                  (await ask('Remover os dados de e-mail? A recuperação de senha por e-mail também para.')) &&
                  (await put({ smtp_clear: true }, 'E-mail removido'))
                )
                  render();
              },
              'dan',
            ),
        ),
      ];
    },
  );
}

function eventsCard(nt) {
  const boxes = [];
  const count = h('span', { class: 'hint', role: 'status' });
  const sync = () => (count.textContent = `${boxes.filter(([, i]) => i.checked).length} de ${boxes.length} escolhidos`);
  const set = fn => () => {
    boxes.forEach(([id, i]) => (i.checked = fn(id)));
    sync();
  };
  const groups = nt.event_groups.map(g =>
    h(
      'fieldset',
      {},
      h('legend', {}, g.label),
      g.events.map(e => {
        const [label, input] = chk(e.label, nt.events.includes(e.id));
        input.onchange = sync;
        boxes.push([e.id, input]);
        return label;
      }),
    ),
  );
  sync();
  return h(
    'div',
    { class: 'card' },
    h('h2', {}, 'O que avisar'),
    h('p', { class: 'muted' }, 'Vale para todos os canais. Dentro do painel, a tela Notificações sempre mostra tudo.'),
    h(
      'div',
      { class: 'row' },
      h(
        'button',
        { type: 'button', class: 'btn sm', onclick: set(id => /failed|down|firing|approval|attention/.test(id)) },
        'Só o importante',
      ),
      h('button', { type: 'button', class: 'btn sm', onclick: set(() => true) }, 'Tudo'),
      h('button', { type: 'button', class: 'btn sm', onclick: set(() => false) }, 'Nada'),
      count,
    ),
    h('div', { class: 'evs' }, groups),
    buttons(btn('Salvar escolhas', () => put({ events: boxes.filter(([, i]) => i.checked).map(([id]) => id) }, 'Escolhas salvas'), 'pri')),
  );
}

function addressCard(nt) {
  const url = h('input', {
    value: nt.public_url || '',
    placeholder: 'https://painel.empresa.com.br',
    inputmode: 'url',
    autocomplete: 'off',
  });
  return h(
    'div',
    { class: 'card' },
    h('h2', {}, 'Endereço do painel nos avisos'),
    h('p', { class: 'muted' }, 'Os botões Aprovar e Voltar versão das mensagens abrem este endereço e pedem confirmação no painel.'),
    field('Endereço', url),
    !nt.public_url && h('div', { class: 'note warn' }, 'Sem endereço, as mensagens chegam sem botões.'),
    nt.public_url_local &&
      h(
        'div',
        { class: 'note warn' },
        `${nt.public_url} só abre no próprio computador do painel. No celular ou em outra máquina, os botões não vão funcionar. Use o domínio ou o IP da rede.`,
      ),
    buttons(
      btn(
        'Salvar endereço',
        async () => {
          if (await put({ public_url: url.value }, 'Endereço salvo')) render();
        },
        'pri',
      ),
    ),
  );
}

export async function notifyCards() {
  const nt = await api('GET', '/api/notifications');
  return [chatChannel(nt), whatsappChannel(nt), mailChannel(nt), eventsCard(nt), addressCard(nt)];
}
