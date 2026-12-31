/* Integrações, Assistente de IA: cada provedor guarda a própria chave, modelo e testes; um deles fica em uso. */
import { asError } from '../../core/errors';
import { act, api } from '../../core/api';
import { credential, moment, stateBadge, testResult } from '../../core/credential';
import { fill, h } from '../../core/dom';
import { invalid } from '../../core/form';
import { icon } from '../../core/icons';
import { alertBox, badge, btn, ext, field, section, sel, toggle } from '../../core/ui';

const ABOUT = {
  gemini: ['Google Gemini', 'Tem plano gratuito, sem cartão'],
  anthropic: ['Anthropic Claude', 'Pago por uso'],
  openai: ['OpenAI ou compatível', 'Também Ollama, vLLM e LM Studio na sua máquina'],
};
const MODEL_NAMES = {
  'gemini-flash-latest': 'Flash: rápido, bom para o dia a dia',
  'gemini-flash-lite-latest': 'Flash Lite: o mais leve, com limite gratuito maior',
  'gemini-pro-latest': 'Pro: respostas melhores, limite gratuito menor',
};
const OTHER = '__outro';
const PLACEHOLDER = { gemini: 'AIza… ou AQ.…', anthropic: 'sk-ant-…', openai: 'sk-…' };

const path = (p, more = '') => `/api/ai/providers/${p.id}${more}`;

/** Lista com nomes claros, os modelos que a chave enxerga e a opção de digitar */
function modelPicker(p) {
  const typed = h('input', { value: p.model, placeholder: 'nome do modelo', 'aria-label': 'Nome do modelo', autocomplete: 'off' });
  if (!p.models) return typed;
  const cur = p.model || p.default_model,
    ids = [...new Set([...p.models, cur, ...p.seen_models])];
  const list = sel([...ids.map(m => [m, MODEL_NAMES[m] || m]), [OTHER, 'Outro (digitar o nome)']], cur, false, 'Modelo');
  typed.hidden = true;
  typed.className = 'mt2';
  list.onchange = () => {
    typed.hidden = list.value !== OTHER;
    if (!typed.hidden) typed.focus();
  };
  const box = h('div', {}, list, typed) as HTMLDivElement & { value: string };
  box.focus = () => list.focus();
  Object.defineProperty(box, 'value', { get: () => (list.value === OTHER ? typed.value.trim() : list.value) });
  return box;
}

const HOWTO = {
  gemini: p => [
    'Abra o ',
    ext(p.key_url, 'Google AI Studio'),
    ', clique em “Criar chave de API” e cole aqui. A chave é longa e começa com AIza ou AQ.',
  ],
  anthropic: p => ['Crie a chave no ', ext(p.key_url, 'console da Anthropic'), ' e cole aqui.'],
  openai: p => ['Crie a chave na ', ext(p.key_url, 'OpenAI'), '. Para um serviço na sua máquina, informe só o endereço e o modelo.'],
};

/** Troca de modelo e de endereço, separada da chave */
function settingsRow(p, paint) {
  const box = h('div', {});
  const closed = () =>
    fill(
      box,
      h(
        'div',
        { class: 'kv kv-act' },
        h('div', {}, 'Modelo'),
        h('div', {}, h('span', { class: 'mono' }, p.model)),
        p.url && [h('div', {}, 'Endereço'), h('div', { class: 'mono' }, p.url)],
      ),
      btn('Alterar modelo', open, 'sm mt3'),
    );
  const open = () => {
    const model = modelPicker(p),
      url = h('input', { value: p.url, placeholder: p.official_url, inputmode: 'url', autocomplete: 'off' });
    fill(
      box,
      h(
        'div',
        { class: 'form' },
        field('Modelo', model),
        field('Endereço da API', url, '', 'Vazio usa o oficial. Só mude para um proxy ou serviço próprio.'),
      ),
      h(
        'div',
        { class: 'row mt3' },
        btn(
          'Salvar modelo',
          async () => {
            if (await act(() => api('PUT', path(p), { model: model.value, url: url.value }), 'Modelo salvo. A chave não mudou'))
              paint(p.id);
          },
          'pri',
        ),
        h('button', { type: 'button', class: 'btn ghost', onclick: closed }, 'Cancelar'),
      ),
    );
    model.focus();
  };
  closed();
  return box;
}

function providerBody(p, active, paint) {
  const out = h('div', { role: 'status', 'aria-live': 'polite' });
  const configured = p.state !== 'none',
    keyless = configured && !p.credential.saved;
  const model = modelPicker(p),
    url = h('input', { value: p.url, placeholder: 'http://localhost:11434/v1', inputmode: 'url', autocomplete: 'off' });
  const values = key => ({
    ...(key ? { key } : {}),
    ...(configured ? {} : { model: model.value, ...(p.id === 'openai' ? { url: url.value } : {}) }),
  });
  const connect = async (key?) => {
    try {
      const t = await api('POST', path(p, '/test'), values(key));
      await paint(p.id, t.restored && t);
    } catch (e) {
      fill(out, testResult({ ok: false, kind: 'invalid_key', detail: asError(e).message }));
    }
  };
  const save = async key => {
    if (await act(() => api('PUT', path(p), values(key)), 'Salvo. Teste a conexão quando quiser')) paint(p.id);
  };
  const setup =
    !configured &&
    h(
      'div',
      { class: 'form mb4' },
      field('Modelo', model),
      p.id === 'openai' && field('Endereço da API', url, '', 'Vazio usa a OpenAI. Ollama: http://localhost:11434/v1'),
    );
  return h(
    'div',
    { class: 'it-b stack' },
    p.key_problem && alertBox('bad', 'Cole a chave de novo', `O valor salvo não foi enviado ao provedor: ${p.key_problem}.`),
    p.limited_for > 0 &&
      alertBox(
        'warn',
        'Limite de requisições excedido',
        `O provedor volta a aceitar pedidos em ${p.limited_for} s. A chave continua valendo.`,
      ),
    !p.credential.saved && h('p', { class: 'muted' }, HOWTO[p.id](p)),
    setup,
    keyless
      ? h(
          'div',
          { class: 'cred' },
          h(
            'div',
            { class: 'row' },
            h('span', { class: 'muted grow' }, 'Sem chave: o serviço neste endereço não pede.'),
            btn('Testar conexão', () => connect(), 'sm'),
          ),
          p.credential.last_test && testResult(p.credential.last_test),
        )
      : credential({
          name: 'Chave de API',
          owner: ABOUT[p.id][0],
          info: p.credential,
          placeholder: PLACEHOLDER[p.id],
          saveLabel: 'Salvar e testar',
          onSave: connect,
          onSaveOnly: save,
          onTest: () => connect(),
          onRemove: async () => {
            if (await act(() => api('DELETE', path(p, '/key')), 'Chave removida')) paint(p.id);
          },
          removeText: `Remover a chave de ${ABOUT[p.id][0]}?${active ? ' Ela está em uso: a análise por IA para até você escolher outro provedor.' : ''}`,
        }),
    !configured &&
      p.id === 'openai' &&
      btn('Usar sem chave', async () => {
        if (!url.value.trim() || !model.value)
          return invalid(url.value.trim() ? model : url, url.value.trim() ? 'Escolha o modelo' : 'Informe o endereço do seu serviço');
        await connect();
      }),
    out,
    configured && settingsRow(p, paint),
    configured &&
      !active &&
      h(
        'div',
        {},
        btn(
          'Usar este provedor',
          async () => {
            if (await act(() => api('PUT', '/api/ai/use', { provider: p.id }), ABOUT[p.id][0] + ' em uso')) paint(p.id);
          },
          'sm',
        ),
      ),
  );
}

function providerItem(p, active, open, paint) {
  const [name, about] = ABOUT[p.id],
    cred = p.credential;
  const el = h(
    'details',
    { class: 'it', id: 'ia-' + p.id, open },
    h(
      'summary',
      { class: 'it-h' },
      h('span', { class: 'logo-box' }, icon('spark')),
      h(
        'span',
        { class: 'grow' },
        h('b', {}, name),
        h(
          'span',
          { class: 'hint' },
          cred.saved ? [p.model, ' · chave atualizada ', moment(cred.updated_at)] : p.state !== 'none' ? p.model : about,
        ),
      ),
      active && badge('info', 'em uso'),
      stateBadge(p.state),
      h('span', { class: 'chv' }, icon('down')),
    ),
  );
  // o conteúdo só existe com o item aberto: um campo de chave por vez na tela
  el.ontoggle = () => {
    const body = el.querySelector('.it-b');
    if (el.open && !body) el.append(providerBody(p, active, paint));
    if (!el.open && body) body.remove();
  };
  if (open) el.append(providerBody(p, active, paint));
  return el;
}

export function aiTab() {
  const box = h('div', { class: 'sections', id: 'ai-card' }, h('p', { class: 'muted' }, 'Carregando…'));
  const paint = async (openId?, note?) => {
    const s = await api('GET', '/api/ai'),
      list = s.providers.filter(p => ABOUT[p.id]),
      ready = list.filter(p => p.state !== 'none');
    const first = openId || (ready.length ? '' : 'gemini');
    const using = sel(
      [['none', 'Desligada (só as regras do painel)'], ...ready.map(p => [p.id, ABOUT[p.id][0]])],
      s.provider,
      false,
      'Provedor em uso',
    );
    using.onchange = async () => {
      await act(
        () => api('PUT', '/api/ai/use', { provider: using.value }),
        using.value === 'none' ? 'IA desligada. As chaves continuam guardadas' : 'Provedor trocado',
      );
      paint();
    };
    const auto = h('input', { type: 'checkbox', checked: s.auto, disabled: s.provider === 'none' });
    auto.onchange = () =>
      act(
        () => api('PUT', '/api/ai/use', { auto: auto.checked }),
        auto.checked ? 'Toda falha será analisada' : 'Análise só quando você pedir',
      );
    const [fixRow, fixOn] = toggle(
      'Deixar a IA escrever a correção em um pull request',
      'Mostra um botão nas publicações que falharam. Envia ao provedor o fim do log e até oito arquivos do projeto, sem segredos. A mudança só vale depois que alguém conferir e juntar.',
      s.fix,
      { disabled: s.provider === 'none' },
    );
    fixOn.onchange = () =>
      act(
        () => api('PUT', '/api/ai/use', { fix: fixOn.checked }),
        fixOn.checked ? 'Correção por pull request ligada' : 'Correção por pull request desligada',
      );
    fill(
      box,
      section(
        'Uso',
        'Quando uma publicação falha, a IA lê o log e explica a causa e o conserto.',
        ready.length
          ? [
              field('Provedor em uso', using),
              h(
                'label',
                { class: 'switch mt4' },
                auto,
                h('span', { class: 'sw' }),
                h(
                  'span',
                  {},
                  h('b', {}, 'Analisar toda falha sozinha'),
                  h(
                    'span',
                    { class: 'hint block' },
                    'Desligado, a análise roda só no botão “Analisar com IA”. Ligado, gasta mais do seu limite.',
                  ),
                ),
              ),
              h('div', { class: 'mt4' }, fixRow),
            ]
          : h('p', { class: 'muted' }, 'A IA está desligada. Cadastre a chave de um provedor abaixo para começar.'),
      ),
      section(
        'Provedores',
        'Cada um guarda a própria chave e o próprio modelo. Trocar de um para o outro não apaga nada.',
        note && h('div', { class: 'mb4' }, testResult(note)),
        h(
          'div',
          { class: 'items' },
          list.map(p => providerItem(p, p.id === s.provider, p.id === first, paint)),
        ),
        h(
          'p',
          { class: 'hint mt3' },
          'As chaves ficam cifradas no painel e nunca voltam para a tela. Senhas e tokens são retirados do log antes do envio. No plano gratuito do Gemini, o Google pode usar os textos para melhorar os modelos.',
        ),
      ),
    );
  };
  paint().catch(e => fill(box, alertBox('bad', 'Não foi possível carregar', e.message)));
  return box;
}
