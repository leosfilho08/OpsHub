/* Integrações, Canais de aviso: um bloco por canal (Slack/Teams/Discord, WhatsApp, Telegram, e-mail), cada um com a sua situação, o seu salvar e o seu teste. */
import { asError } from '../../core/errors';
import { act, api } from '../../core/api';
import { credential } from '../../core/credential';
import { fill, h } from '../../core/dom';
import { invalid } from '../../core/form';
import { ago, count } from '../../core/format';
import { icon } from '../../core/icons';
import { render } from '../../core/router';
import { secret } from '../../core/secret';
import { alertBox, ask, badge, btn, ext, field, iconBtn, section } from '../../core/ui';
import { telegramBlock } from './telegram';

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
    return fill(out, alertBox('warn', 'O teste não foi enviado', asError(e).message));
  }
  fill(
    out,
    r.results.map(x =>
      alertBox(x.ok ? 'ok' : 'bad', x.target + (x.ok ? ': enviado' : ': não chegou'), x.ok ? 'Confira se a mensagem apareceu.' : x.detail),
    ),
  );
}

// Os canais abertos continuam abertos quando a tela é redesenhada depois de salvar ou testar
const opened = new Set();

function channel(
  id,
  icn,
  title,
  hint,
  { ready, last, problem, tested }: { ready: unknown; last?: any; problem?: string; tested?: unknown },
  build,
) {
  const out = h('div', { role: 'status', 'aria-live': 'polite' });
  if (last && !last.ok && !tested) out.append(alertBox('bad', `Último envio falhou ${ago(last.at)}`, last.detail));
  const open = opened.has(id) || !!problem || !!(last && !last.ok);
  return h(
    'details',
    { class: 'it chan', id: 'canal-' + id, open, ontoggle: e => (e.target.open ? opened.add(id) : opened.delete(id)) },
    h(
      'summary',
      { class: 'it-h' },
      h('span', { class: 'logo-box' }, icon(icn)),
      h('span', { class: 'grow' }, h('b', {}, title), h('span', { class: 'hint' }, hint)),
      state(ready, last, problem),
      h('span', { class: 'chv' }, icon('down')),
    ),
    h('div', { class: 'it-b stack' }, problem && alertBox('bad', 'Precisa de atenção', problem), build(out), out),
  );
}

const noAddress = () =>
  alertBox('warn', 'As mensagens chegam sem botões', [
    'Aprovar e Voltar versão precisam do endereço do painel. Defina em ',
    h('a', { href: '#/network/dominios' }, 'Rede, Domínios'),
    '.',
  ]);

const buttons = (...b) => h('div', { class: 'row' }, b);
/** Testa pelo canal e redesenha com o resultado guardado */
const retest = id => async () => {
  await act(() => api('POST', '/api/notifications/test', { channel: id }));
  render();
};

function chatChannel(nt) {
  return channel(
    'webhook',
    'chat',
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
          ext('https://api.slack.com/messaging/webhooks', 'Slack'),
          ' · ',
          ext('https://support.microsoft.com/pt-br/office/8ae491c7-0394-4861-ba59-055e33f75498', 'Teams'),
          ' · ',
          ext('https://support.discord.com/hc/pt-br/articles/228383668', 'Discord'),
        ),
        nt.webhooks.length > 0 &&
          h(
            'ul',
            { class: 'hooks' },
            nt.webhooks.map((w, i) =>
              h(
                'li',
                {},
                h('b', {}, w.label),
                h('span', { class: 'mono muted' }, `${w.host}/••••${w.tail}`),
                iconBtn('trash', `Remover este endereço do ${w.label}`, async () => {
                  if ((await ask(`Remover este endereço do ${w.label}?`)) && (await put({ webhook_remove: i }, 'Endereço removido')))
                    render();
                }),
              ),
            ),
          ),
        h('div', {}, field('Endereço do webhook', url), found),
        buttons(
          btn(
            'Adicionar',
            async () => {
              if (!url.value.trim()) return invalid(url, 'Cole o endereço do webhook');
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
    'phone',
    'WhatsApp',
    wa.ready ? 'Para ' + count(wa.to.split(',').length, 'número', 'números') : 'Pela API oficial da Meta',
    {
      ready: wa.ready,
      last: nt.last.whatsapp,
      tested: wa.credential.last_test,
      problem: wa.token_problem && 'O token salvo não serve: ' + wa.token_problem + '.',
    },
    () => {
      const phone = h('input', { value: wa.phone_id, placeholder: '123456789012345', inputmode: 'numeric', autocomplete: 'off' });
      const token = !wa.has_token && secret({ placeholder: 'EAA…', label: 'Token de acesso do WhatsApp' });
      const saveWa = async (key, msg) => {
        if (await put({ whatsapp: { phone_id: phone.value.trim(), to: to.value, token: key || '' } }, msg)) render();
      };
      const to = h('input', { value: wa.to, placeholder: '5581999990000', inputmode: 'tel', autocomplete: 'off' });
      return [
        h(
          'ol',
          { class: 'howto' },
          h(
            'li',
            {},
            'No ',
            ext('https://developers.facebook.com/apps', 'painel da Meta'),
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
          field('Enviar para', to, '', 'DDI, DDD e número, separados por vírgula.'),
          token && field('Token de acesso', token, 'full'),
        ),
        wa.has_token &&
          credential({
            name: 'Token de acesso',
            owner: 'WhatsApp',
            info: wa.credential,
            placeholder: 'EAA…',
            saveLabel: 'Salvar token',
            testLabel: 'Enviar teste',
            onSave: key => saveWa(key, 'Token substituído. Agora envie um teste'),
            onTest: wa.ready && !wa.token_problem && retest('whatsapp'),
          }),
        buttons(
          btn('Salvar WhatsApp', () => saveWa(token && token.value, 'WhatsApp salvo'), 'pri'),
          (wa.has_token || wa.phone_id) &&
            btn(
              'Remover canal',
              async () => {
                if ((await ask('Remover os dados do WhatsApp?')) && (await put({ whatsapp: { clear: true } }, 'WhatsApp removido')))
                  render();
              },
              'ghost dan',
            ),
        ),
      ];
    },
  );
}

function telegramChannel(nt) {
  const tg = nt.telegram;
  return channel(
    'telegram',
    'send',
    'Telegram',
    tg.ready
      ? 'Para ' + tg.to.map(t => t.name).join(', ')
      : tg.has_token
        ? 'Falta escolher quem recebe'
        : 'Por um bot da sua equipe, sem custo',
    { ready: tg.ready, last: nt.last.telegram, tested: tg.credential.last_test },
    () => telegramBlock(tg, { put, onTest: tg.ready && retest('telegram') }),
  );
}

const MAIL = [
  ['Gmail', 'smtp.gmail.com', 587],
  ['Outlook / Microsoft 365', 'smtp.office365.com', 587],
];

function mailChannel(nt) {
  return channel(
    'email',
    'mail',
    'E-mail',
    nt.smtp_to
      ? 'Para ' + nt.smtp_to
      : nt.smtp_host
        ? 'Falta dizer para quem enviar. Senha e código de acesso já usam este e-mail'
        : 'Também usado em “esqueci minha senha” e no código de acesso',
    { ready: !!(nt.smtp_host && nt.smtp_to), last: nt.last.email, tested: nt.has_smtp_password && nt.smtp_credential.last_test },
    out => {
      const I = (value, placeholder, more?) => h('input', { value: value || '', placeholder, autocomplete: 'off', ...more });
      const host = I(nt.smtp_host, 'smtp.empresa.com'),
        port = I(nt.smtp_port || 587, '587', { type: 'number', min: 1, max: 65535 }),
        user = I(nt.smtp_user, 'avisos@empresa.com'),
        pass = !nt.has_smtp_password && secret({ placeholder: 'senha ou senha de app', label: 'Senha do e-mail' }),
        from = I(nt.smtp_from, 'avisos@empresa.com'),
        to = I(nt.smtp_to, 'equipe@empresa.com, ti@empresa.com');
      const saveMail = async (password, msg) => {
        const body: Record<string, any> = {
          smtp_host: host.value,
          smtp_port: port.value,
          smtp_user: user.value,
          smtp_from: from.value,
          smtp_to: to.value,
        };
        if (password) body.smtp_password = password;
        if (await put(body, msg)) render();
      };
      return [
        h(
          'p',
          { class: 'row' },
          h('span', { class: 'muted' }, 'Preencher para'),
          MAIL.map(([label, server, p]) =>
            h(
              'button',
              {
                type: 'button',
                class: 'btn sm',
                onclick: () => {
                  host.value = String(server);
                  port.value = String(p);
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
          field('Remetente', from),
          field('Enviar para', to, '', 'Separe por vírgula.'),
          pass && field('Senha', pass),
        ),
        nt.has_smtp_password &&
          credential({
            name: 'Senha do e-mail',
            owner: 'E-mail',
            info: nt.smtp_credential,
            placeholder: 'senha ou senha de app',
            saveLabel: 'Salvar senha',
            testLabel: 'Enviar teste',
            onSave: password => saveMail(password, 'Senha substituída. Agora envie um teste'),
            onTest: nt.smtp_host && nt.smtp_to && retest('email'),
          }),
        h(
          'p',
          { class: 'hint' },
          'O Gmail não aceita a senha normal: ',
          ext('https://support.google.com/accounts/answer/185833?hl=pt-BR', 'crie uma senha de app'),
          '.',
        ),
        buttons(
          btn('Salvar e-mail', () => saveMail(pass && pass.value, 'E-mail salvo'), 'pri'),
          !nt.has_smtp_password && nt.smtp_host && nt.smtp_to && btn('Enviar teste', () => test('email', out)),
          nt.smtp_host &&
            btn(
              'Remover canal',
              async () => {
                if (
                  (await ask('Remover os dados de e-mail? A recuperação de senha por e-mail também para.')) &&
                  (await put({ smtp_clear: true }, 'E-mail removido'))
                )
                  render();
              },
              'ghost dan',
            ),
        ),
      ];
    },
  );
}

export async function channelsTab() {
  const nt = await api('GET', '/api/notifications');
  return h(
    'div',
    { class: 'sections' },
    section(
      'Canais',
      [
        'Cada canal tem o próprio salvar e o próprio teste. O que cada um recebe fica em ',
        h('a', { href: '#/settings/avisos' }, 'Configurações, Avisos'),
        '.',
      ],
      !nt.public_url && h('div', { class: 'mb4' }, noAddress()),
      h('div', { class: 'items' }, chatChannel(nt), whatsappChannel(nt), telegramChannel(nt), mailChannel(nt)),
    ),
  );
}
