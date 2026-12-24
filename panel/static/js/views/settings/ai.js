/* Cartão Assistente de IA. */
import { act, api } from '../../core/api.js';
import { add, fill, h } from '../../core/dom.js';
import { ago } from '../../core/format.js';
import { EXTRA } from '../../core/state.js';
import { ask, badge, btn, chk, field, sel } from '../../core/ui.js';

EXTRA.aiCard = () => {
  const box = h('div', { class: 'card', id: 'ai-card' }, h('h2', {}, 'Assistente de IA'), h('p', { class: 'muted' }, 'Carregando…'));
  const paint = async () => {
    const s = await api('GET', '/api/ai'),
      f = {};
    const P = Object.fromEntries(s.providers.map(p => [p.id, p]));
    const prov = sel(
      s.providers.map(p => [p.id, p.label]),
      s.provider === 'none' && !s.has_key ? 'gemini' : s.provider,
    );
    const [auto, autoI] = chk(
      'Analisar sozinha toda falha de pipeline (usa a IA a cada falha; atenção ao limite do plano gratuito)',
      s.auto,
    );
    const list = h('datalist', { id: 'ai-models' });
    f.model = h('input', { value: s.model || '', list: 'ai-models', autocomplete: 'off' });
    f.url = h('input', { value: s.url || '', placeholder: 'em branco = endereço oficial' });
    f.key = h('input', {
      type: 'password',
      autocomplete: 'off',
      placeholder: s.has_key ? `•••••• (${s.key_hint}) — preencha só para trocar` : 'cole a chave aqui',
    });
    const result = h('div', { role: 'status', 'aria-live': 'polite', style: 'margin-top:10px' });
    const showTest = t => {
      if (!t) return fill(result);
      fill(
        result,
        h(
          'div',
          { class: t.ok ? 'okbox' : 'badbox', style: 'padding:10px 12px;border-radius:8px' },
          badge(t.ok ? 'success' : 'failed', t.ok ? 'conectado' : 'falhou'),
          ' ',
          t.detail,
          t.latency_ms != null && h('span', { class: 'muted' }, ` · ${t.latency_ms} ms`),
          t.model && h('span', { class: 'muted' }, ` · modelo ${t.model}`),
          t.at && h('span', { class: 'muted' }, ' · ' + ago(t.at)),
          t.retry_in &&
            h('div', { class: 'hint' }, `Plano gratuito no limite: o painel espera ${t.retry_in} s antes de chamar a IA de novo.`),
        ),
      );
    };
    const extra = h('div', {});
    const sync = () => {
      const p = P[prov.value] || {},
        gem = prov.value === 'gemini',
        off = prov.value === 'none';
      fill(
        list,
        (p.models || []).concat((s.last_test && s.last_test.models) || []).map(m => h('option', { value: m })),
      );
      f.model.placeholder = gem ? p.default_model : prov.value === 'anthropic' ? 'claude-sonnet-5-5' : 'gpt-4o · llama3.1';
      if (gem && !f.model.value) f.model.value = p.default_model;
      fill(
        extra,
        off
          ? h('p', { class: 'muted' }, 'Sem IA, o diagnóstico por regras continua funcionando em toda falha de pipeline.')
          : [
              gem &&
                h(
                  'ol',
                  { class: 'hint', style: 'margin:0 0 10px 18px;padding:0' },
                  h(
                    'li',
                    {},
                    'Entre no ',
                    h('a', { href: p.key_url, target: '_blank', rel: 'noopener noreferrer' }, 'Google AI Studio ↗'),
                    ' com uma conta Google e clique em “Create API key” (não precisa de cartão).',
                  ),
                  h(
                    'li',
                    {},
                    'Cole a chave abaixo e salve. Ela fica cifrada no banco do painel e só vai no cabeçalho das chamadas, nunca em URL ou log.',
                  ),
                  h('li', {}, 'Clique em “Testar conexão”: o painel confere a chave e pergunta algo curto ao modelo.'),
                ),
              h(
                'div',
                { class: 'form' },
                field('Chave de API', f.key),
                field('Modelo', f.model),
                h(
                  'details',
                  { style: 'grid-column:1/-1' },
                  h('summary', { class: 'muted', style: 'cursor:pointer' }, 'Avançado'),
                  field(gem ? 'Endereço da API' : 'URL (para Ollama/vLLM, ex.: http://localhost:11434/v1)', f.url),
                ),
              ),
              gem &&
                h(
                  'p',
                  { class: 'hint' },
                  'Plano gratuito: há limite de pedidos por minuto e por dia (veja o seu no AI Studio). Ao bater no limite, o painel avisa e espera antes de tentar de novo. No plano gratuito o Google pode usar os textos enviados para melhorar os modelos; o painel já remove senhas e tokens do log antes de enviar.',
                ),
              auto,
            ],
      );
    };
    prov.onchange = () => {
      f.model.value = '';
      sync();
    };
    const save = async () => {
      const r = await act(
        () =>
          api('PUT', '/api/ai', { provider: prov.value, model: f.model.value, url: f.url.value, key: f.key.value, auto: autoI.checked }),
        prov.value === 'none' ? 'IA desligada' : 'IA salva',
      );
      if (r) {
        f.key.value = '';
        paint();
      }
      return r;
    };
    const test = async () => {
      if (f.key.value || prov.value !== s.provider || f.model.value !== s.model) {
        if (!(await save())) return;
      }
      fill(result, h('p', { class: 'muted' }, 'Testando…'));
      const t = await act(() => api('POST', '/api/ai/test'));
      showTest(t);
    };
    fill(
      box,
      h(
        'div',
        { class: 'row' },
        h('h2', { style: 'margin:0' }, 'Assistente de IA'),
        s.provider !== 'none' &&
          badge(
            s.last_test ? (s.last_test.ok ? 'success' : 'failed') : 'neutral',
            s.last_test ? (s.last_test.ok ? 'conectado' : 'com erro') : 'não testado',
          ),
      ),
      h(
        'p',
        { class: 'muted' },
        'Explica com mais contexto por que um pipeline falhou (botão “Analisar com IA”). Recomendado: Google Gemini, que tem plano gratuito.',
      ),
      field('Provedor', prov),
      list,
      extra,
      h(
        'div',
        { class: 'row', style: 'margin-top:12px' },
        btn('Salvar', save, 'pri'),
        btn('Testar conexão', test),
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
      result,
    );
    sync();
    showTest(s.last_test);
    if (s.limited_for) add(result, h('p', { class: 'hint' }, `No limite do plano agora: volta em ${s.limited_for} s.`));
  };
  paint().catch(e => fill(box, h('h2', {}, 'Assistente de IA'), h('p', { class: 'muted' }, e.message)));
  return box;
};
