/* Canal Telegram: o token do bot, quem recebe e a procura das conversas que já falaram com o bot. */
import { asError } from '../../core/errors';
import { api } from '../../core/api';
import { credential } from '../../core/credential';
import { fill, h } from '../../core/dom';
import { invalid } from '../../core/form';
import { render } from '../../core/router';
import { secret } from '../../core/secret';
import { alertBox, ask, btn, ext, field, iconBtn } from '../../core/ui';

const PLACEHOLDER = '123456789:AAE…';
const botLink = bot => (bot ? ext('https://t.me/' + bot, '@' + bot) : 'o seu bot');

const steps = tg =>
  h(
    'ol',
    { class: 'howto' },
    h('li', {}, 'No Telegram, abra o ', ext('https://t.me/BotFather', '@BotFather'), ', envie /newbot e copie o token que ele responder.'),
    h('li', {}, 'Cole o token aqui e salve.'),
    h(
      'li',
      {},
      'Quem vai receber abre ',
      botLink(tg.bot),
      ' e toca em Iniciar. Para um grupo, coloque o bot no grupo e envie /start lá; para um canal, coloque o bot como administrador e publique uma mensagem.',
    ),
    h('li', {}, 'Clique em “Procurar conversas” e escolha quem recebe.'),
  );

/** put(corpo, mensagem) grava o canal; onTest envia o teste e redesenha. */
export function telegramBlock(tg, { put, onTest }) {
  const save = async (values, msg) => {
    if (await put({ telegram: values }, msg)) render();
  };
  const token = !tg.has_token && secret({ placeholder: PLACEHOLDER, label: 'Token do bot do Telegram' });
  const found = h('div', { role: 'status', 'aria-live': 'polite' });
  const search = async () => {
    fill(found, h('p', { class: 'muted' }, 'Procurando quem falou com o bot…'));
    let r;
    try {
      r = await api('POST', '/api/notifications/telegram/chats');
    } catch (e) {
      return fill(found, alertBox('bad', 'Não consegui procurar', asError(e).message));
    }
    if (!r.chats.length)
      return fill(
        found,
        alertBox('warn', 'Nenhuma conversa nova', [
          'Abra ',
          botLink(r.bot),
          ', toque em Iniciar (ou envie qualquer mensagem) e procure de novo. O Telegram só mostra as últimas 24 horas.',
        ]),
      );
    fill(
      found,
      h(
        'ul',
        { class: 'hooks', 'aria-label': 'Conversas encontradas' },
        r.chats.map(c =>
          h(
            'li',
            {},
            h('b', {}, c.name),
            h('span', { class: 'mono muted' }, `${c.kind} ${c.id}`),
            btn('Avisar aqui', () => save({ add: c }, `${c.name} vai receber os avisos. Agora envie um teste`)),
          ),
        ),
      ),
    );
  };
  const manual = h('input', { class: 'mono', placeholder: '-1001234567890 ou @canal', autocomplete: 'off' });
  return [
    !tg.ready && steps(tg),
    token && h('div', { class: 'form' }, field('Token do bot', token, 'full')),
    token &&
      h(
        'div',
        { class: 'row' },
        btn(
          'Salvar token',
          () =>
            token.value.trim()
              ? save({ token: token.value.trim() }, 'Token salvo. Agora escolha quem recebe')
              : invalid(token, 'Cole o token do bot'),
          'pri',
        ),
      ),
    tg.has_token &&
      credential({
        name: 'Token do bot',
        owner: tg.bot ? 'Telegram, @' + tg.bot : 'Telegram',
        info: tg.credential,
        placeholder: PLACEHOLDER,
        saveLabel: 'Salvar token',
        testLabel: 'Enviar teste',
        onSave: key => save({ token: key }, 'Token substituído. Agora envie um teste'),
        onTest,
      }),
    tg.has_token && [
      h('h4', {}, 'Quem recebe'),
      tg.to.length
        ? h(
            'ul',
            { class: 'hooks' },
            tg.to.map(t =>
              h(
                'li',
                {},
                h('b', {}, t.name),
                t.name !== t.id && h('span', { class: 'mono muted' }, t.id),
                iconBtn('trash', `Parar de avisar ${t.name}`, async () => {
                  if (await ask(`Parar de enviar avisos para ${t.name}?`)) save({ remove: t.id }, 'Conversa removida');
                }),
              ),
            ),
          )
        : h('p', { class: 'muted' }, 'Ninguém ainda.'),
      h('div', { class: 'row' }, btn('Procurar conversas', search, tg.to.length ? '' : 'pri')),
      found,
      h(
        'details',
        { class: 'more' },
        h('summary', {}, 'Já sei o número da conversa'),
        h(
          'div',
          { class: 'form' },
          field('Número da conversa ou @nome do canal público', manual, 'full'),
          h(
            'div',
            { class: 'row' },
            btn('Adicionar', () => save({ add: { id: manual.value.trim() } }, 'Conversa adicionada. Agora envie um teste')),
          ),
        ),
      ),
      h(
        'div',
        { class: 'row' },
        btn(
          'Remover canal',
          async () => {
            if (await ask('Remover o Telegram? O token e a lista de quem recebe são apagados da Opsteira.'))
              save({ clear: true }, 'Telegram removido');
          },
          'ghost dan',
        ),
      ),
    ],
  ];
}
