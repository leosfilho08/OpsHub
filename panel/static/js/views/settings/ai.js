/* Aba Assistente de IA: escolher o provedor, colar a chave e testar, nesta ordem. */
import { act, api } from '../../core/api.js';
import { fill, h } from '../../core/dom.js';
import { ago } from '../../core/format.js';
import { secret } from '../../core/secret.js';
import { EXTRA } from '../../core/state.js';
import { ask, badge, btn, chk, field, sel, toast } from '../../core/ui.js';

const ABOUT = {
  none: ['Desligada', 'O diagnóstico por regras continua funcionando'],
  gemini: ['Google Gemini', 'Tem plano gratuito, sem cartão. Recomendado'],
  anthropic: ['Anthropic (Claude)', 'Pago por uso'],
  openai: ['OpenAI ou compatível', 'Também Ollama e LM Studio, na sua máquina'],
};
const MODEL_NAMES = {
  'gemini-flash-latest': 'Flash: rápido e bom para o dia a dia (recomendado)',
  'gemini-flash-lite-latest': 'Flash Lite: o mais leve, com limite gratuito maior',
  'gemini-pro-latest': 'Pro: respostas melhores, limite gratuito menor',
};
const OTHER = '__outro';

function status(s) {
  if (s.provider === 'none') return badge('skipped', 'desligada');
  if (s.key_problem) return badge('failed', 'chave errada');
  if (!s.last_test) return badge('info', 'falta testar');
  return badge(s.last_test.ok ? 'success' : 'failed', s.last_test.ok ? 'conectada' : 'com erro');
}

function resultNote(t) {
  if (!t) return null;
  const more = [t.model && 'modelo ' + t.model, t.latency_ms != null && t.latency_ms + ' ms', t.at && ago(t.at)]
    .filter(Boolean)
    .join(' · ');
  return h(
    'div',
    { class: 'note ' + (t.ok ? 'ok' : 'bad') },
    h('b', {}, t.ok ? 'Conectada. ' : 'Não conectou. '),
    t.ok ? 'O modelo respondeu ao teste.' : t.detail.charAt(0).toUpperCase() + t.detail.slice(1) + '.',
    h('div', { class: 'hint' }, more),
    t.ok && h('div', { class: 'hint' }, 'Para usar: abra um pipeline que falhou e clique em “Analisar com IA”.'),
  );
}

// Lista de modelos com nomes claros; a lista cresce com os que a chave enxerga depois do primeiro teste
function modelPicker(provider, s) {
  if (provider.id !== 'gemini')
    return h('input', {
      value: s.provider === provider.id ? s.model : '',
      placeholder: provider.id === 'anthropic' ? 'claude-sonnet-5-6' : 'gpt-4o · llama3.1',
      autocomplete: 'off',
    });
  const cur = (s.provider === 'gemini' && s.model) || provider.default_model;
  const ids = [...new Set([...provider.models, cur, ...((s.last_test && s.last_test.models) || [])])];
  const list = sel([...ids.map(m => [m, MODEL_NAMES[m] || m]), [OTHER, 'Outro (digitar o nome)']], cur, false, 'Modelo');
  const typed = h('input', {
    placeholder: 'gemini-…',
    'aria-label': 'Nome do modelo',
    autocomplete: 'off',
    style: 'margin-top:8px;display:none',
  });
  list.onchange = () => {
    typed.style.display = list.value === OTHER ? '' : 'none';
    if (list.value === OTHER) typed.focus();
  };
  const box = h('div', {}, list, typed);
  box.focus = () => list.focus();
  Object.defineProperty(box, 'value', { get: () => (list.value === OTHER ? typed.value.trim() : list.value) });
  return box;
}

function form(provider, s, paint) {
  const mine = s.provider === provider.id,
    saved = mine && s.has_key && !s.key_problem;
  const key = secret({
    saved,
    hint: s.key_hint,
    placeholder: provider.id === 'gemini' ? 'AIza… ou AQ.…' : 'cole a chave aqui',
    label: 'Chave de API',
  });
  const model = modelPicker(provider, s);
  const url = h('input', { value: mine ? s.url : '', placeholder: 'em branco: endereço oficial', autocomplete: 'off', inputmode: 'url' });
  const [auto, autoInput] = chk('Analisar sozinha toda falha de pipeline (gasta mais do limite gratuito)', mine && s.auto);
  const out = h('div', { role: 'status', 'aria-live': 'polite' }, mine && !s.key_problem && resultNote(s.last_test));
  const connect = async () => {
    if (provider.id === 'gemini' && !saved && !key.value) {
      toast('Cole a chave do Google AI Studio', true);
      return key.focus();
    }
    fill(out, h('p', { class: 'muted' }, 'Salvando e testando…'));
    const body = { provider: provider.id, model: model.value, url: url.value, key: key.value, auto: autoInput.checked };
    try {
      const t = await api('POST', '/api/ai/test', body);
      await paint();
      if (t.restored) document.querySelector('#ai-card [role=status]').replaceChildren(resultNote(t));
    } catch (e) {
      fill(out, resultNote({ ok: false, detail: e.message }));
    }
  };
  const local = provider.id === 'openai' && field('Endereço (Ollama: http://localhost:11434/v1)', url);
  return h(
    'div',
    {},
    mine &&
      s.key_problem &&
      h(
        'div',
        { class: 'note bad' },
        h('b', {}, 'Cole a chave de novo. '),
        'O valor salvo não foi enviado ao Google: ' + s.key_problem + '.',
      ),
    provider.id === 'gemini' &&
      h(
        'ol',
        { class: 'howto' },
        h(
          'li',
          {},
          'Abra o ',
          h('a', { href: provider.key_url, target: '_blank', rel: 'noopener noreferrer' }, 'Google AI Studio ↗'),
          ' e entre com uma conta Google.',
        ),
        h('li', {}, 'Clique em “Criar chave de API” e use o botão de copiar. A chave é longa e começa com AIza ou AQ.'),
        h('li', {}, 'Cole abaixo e clique em “Salvar e testar”.'),
      ),
    h('div', { class: 'form' }, field('Chave de API', key), field('Modelo', model), local),
    auto,
    !local &&
      h('details', { class: 'adv' }, h('summary', {}, 'Avançado'), field('Endereço da API (só para quem usa um proxy próprio)', url)),
    h(
      'div',
      { class: 'row', style: 'margin-top:14px' },
      btn('Salvar e testar', connect, 'pri'),
      mine &&
        s.has_key &&
        btn(
          'Remover chave',
          async () => {
            if (
              (await ask('Remover a chave e desligar a IA?')) &&
              (await act(() => api('PUT', '/api/ai', { provider: 'none', clear_key: true }), 'Chave removida'))
            )
              paint();
          },
          'dan',
        ),
    ),
    out,
    mine && s.limited_for > 0 && h('p', { class: 'hint' }, `No limite do plano agora: volta em ${s.limited_for} s.`),
    h(
      'p',
      { class: 'hint', style: 'margin-bottom:0' },
      'A chave fica cifrada no painel. Senhas e tokens são retirados do log antes do envio.' +
        (provider.id === 'gemini' ? ' No plano gratuito, o Google pode usar os textos para melhorar os modelos.' : ''),
    ),
  );
}

EXTRA.aiCard = () => {
  const box = h('div', { class: 'card', id: 'ai-card' }, h('h2', {}, 'Assistente de IA'), h('p', { class: 'muted' }, 'Carregando…'));
  const paint = async () => {
    const s = await api('GET', '/api/ai');
    const body = h('div', { style: 'margin-top:14px' });
    const show = id => {
      tiles.forEach(([k, b]) => b.setAttribute('aria-pressed', String(k === id)));
      if (id !== 'none')
        return fill(
          body,
          form(
            s.providers.find(p => p.id === id),
            s,
            paint,
          ),
        );
      fill(
        body,
        s.provider !== 'none' &&
          btn(
            'Desligar a IA',
            async () => {
              if (await act(() => api('PUT', '/api/ai', { provider: 'none' }), 'IA desligada. A chave continua guardada')) paint();
            },
            'pri',
          ),
      );
    };
    const tiles = ['gemini', 'anthropic', 'openai', 'none'].map(id => [
      id,
      h('button', { type: 'button', onclick: () => show(id) }, h('b', {}, ABOUT[id][0]), h('span', { class: 'hint' }, ABOUT[id][1])),
    ]);
    fill(
      box,
      h('div', { class: 'row' }, h('h2', { style: 'margin:0' }, 'Assistente de IA'), status(s)),
      h('p', { class: 'muted' }, 'Quando um pipeline falha, a IA lê o log e explica a causa e o conserto em português.'),
      h(
        'div',
        { class: 'presets', role: 'group', 'aria-label': 'Provedor de IA' },
        tiles.map(t => t[1]),
      ),
      body,
    );
    show(s.provider === 'none' && !s.has_key ? 'gemini' : s.provider);
  };
  paint().catch(e => fill(box, h('h2', {}, 'Assistente de IA'), h('p', { class: 'muted' }, e.message)));
  return box;
};
