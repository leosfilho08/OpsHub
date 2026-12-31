/* Credencial já cadastrada: máscara, datas, resultado do último teste e as ações testar, substituir e remover.
   O servidor nunca devolve a chave; a tela só recebe os últimos caracteres. */
import type { Kid } from './types';
import { fill, h } from './dom';
import { invalid } from './form';
import { ago, when } from './format';
import { icon } from './icons';
import { secret } from './secret';
import { alertBox, ask, badge, btn, empty, item, menu, modal } from './ui';

/** Tempo relativo, com a data completa na dica */
const moment = ts => (ts ? h('time', { title: when(ts), datetime: new Date(ts * 1000).toISOString() }, ago(ts)) : 'data não registrada');

const mask = hint => '••••••••••••' + (hint || '').replace(/^…/, '');

const STATE = {
  none: ['skipped', 'não configurado'],
  saved: ['info', 'credencial cadastrada'],
  testing: ['running', 'validando conexão'],
  ok: ['success', 'conectado'],
  connected: ['success', 'conectado'],
  auth: ['failed', 'erro de autenticação'],
  invalid_key: ['failed', 'credencial inválida'],
  rate_limited: ['warning', 'limite de requisições excedido'],
  provider_down: ['warning', 'falha temporária do provedor'],
  model_unavailable: ['warning', 'modelo indisponível'],
  network: ['warning', 'sem conexão'],
  other: ['failed', 'falhou no último teste'],
};

const stateBadge = state => badge(...((STATE[state] || STATE.other) as [string, string]));

/** Situação de uma credencial a partir do que o servidor devolve (panel/credentials.py) */
const credentialState = info => stateBadge(!info.saved ? 'none' : info.last_test ? info.last_test.kind || 'other' : 'saved');

const sentence = t => (t ? t.charAt(0).toUpperCase() + t.slice(1).replace(/\.$/, '') + '.' : '');

/** Resultado do último teste. Falha passageira aparece em âmbar e deixa claro que a credencial continua valendo. */
const testResult = t =>
  alertBox(t.ok ? 'ok' : t.soft ? 'warn' : 'bad', (STATE[t.kind] || STATE.other)[1], [
    t.ok && t.model ? 'O modelo respondeu ao teste.' : sentence(t.detail),
    t.soft && ' A credencial salva não foi alterada.',
    h('span', { class: 'faint block' }, [
      'Testado ',
      t.at ? ago(t.at) : 'agora',
      t.by && ' por ' + t.by,
      t.model && ' · ' + t.model,
      t.latency_ms != null && ` · ${t.latency_ms} ms`,
    ]),
  ]);

const historyTable = list =>
  h(
    'table',
    {},
    h(
      'thead',
      {},
      h(
        'tr',
        {},
        ['Quando', 'Resultado', 'Detalhe'].map(x => h('th', {}, x)),
      ),
    ),
    h(
      'tbody',
      {},
      list.map(t =>
        h(
          'tr',
          {},
          h('td', { class: 'nowrap' }, when(t.at)),
          h('td', {}, stateBadge(t.ok ? 'ok' : t.kind)),
          h('td', { class: 'muted wrap' }, [sentence(t.detail), t.model, t.by && 'por ' + t.by].filter(Boolean).join(' · ')),
        ),
      ),
    ),
  );

const showHistory = (name, list) =>
  modal(
    'Histórico de testes',
    h(
      'div',
      {},
      h('p', { class: 'muted' }, `${name}. Os 20 testes mais recentes.`),
      list.length ? h('div', { class: 'scroll' }, historyTable(list)) : empty('Nenhum teste feito ainda'),
    ),
    null,
    null,
    'wide',
  );

interface CredentialOptions {
  name?: string;
  owner?: string;
  info: any;
  placeholder?: string;
  onSave?: (secret: string) => unknown;
  onSaveOnly?: (secret: string) => unknown;
  onRemove?: () => unknown;
  onTest?: (() => unknown) | null;
  readOnly?: boolean;
  removeText?: string;
  saveLabel?: string;
  testLabel?: string;
  before?: Kid;
}

/**
 * info: o que panel/credentials.py devolve: { saved, hint, updated_at, last_test, history }
 * onSave(valor) grava; onSaveOnly(valor) aparece como segunda opção ("Só salvar"). onRemove e onTest são opcionais.
 * O próprio cartão mostra a situação, o resultado do último teste e o histórico.
 */
function credential({
  name = 'Chave de API',
  owner = name,
  info,
  placeholder,
  onSave,
  onSaveOnly,
  onRemove,
  onTest,
  readOnly,
  removeText,
  saveLabel = 'Salvar',
  testLabel = 'Testar conexão',
  before,
}: CredentialOptions) {
  const box = h('div', { class: 'cred' });
  const lower = name.charAt(0).toLowerCase() + name.slice(1);
  const form = replacing => {
    const input = secret({ placeholder, label: replacing ? 'Nova ' + lower : name });
    const run = fn => async () => {
      if (!input.value) {
        return invalid(input, 'Cole o valor antes de salvar');
      }
      await fn(input.value);
    };
    const go = btn(saveLabel, run(onSave), 'pri');
    input.addEventListener('keydown', e => e.key === 'Enter' && (e.target as HTMLElement).tagName === 'INPUT' && go.click());
    fill(
      box,
      h(
        'div',
        {},
        !replacing && before,
        h('label', { onclick: () => input.focus() }, replacing ? 'Nova ' + lower : name),
        input,
        replacing && h('div', { class: 'hint mt2' }, 'A atual continua valendo até você salvar. O resto da configuração não muda.'),
        h(
          'div',
          { class: 'row mt3' },
          go,
          onSaveOnly && btn('Só salvar', run(onSaveOnly)),
          replacing && h('button', { type: 'button', class: 'btn ghost', onclick: () => saved(true) }, 'Cancelar'),
        ),
      ),
    );
    if (replacing) input.focus();
  };
  const saved = (focus?) => {
    const out = h('div', { role: 'status', 'aria-live': 'polite' }, info.last_test && testResult(info.last_test));
    const swap = h('button', { type: 'button', class: 'btn sm', onclick: () => form(true) }, 'Substituir');
    const test = async () => {
      fill(out, h('div', { class: 'row' }, stateBadge('testing'), h('span', { class: 'hint' }, 'Aguardando a resposta do provedor')));
      await onTest!();
      if (out.isConnected) fill(out, info.last_test && testResult(info.last_test)); // a tela não foi redesenhada
    };
    fill(
      box,
      h(
        'div',
        { class: 'cred-k' },
        icon('key'),
        h(
          'div',
          { class: 'grow' },
          h(
            'div',
            { class: 'row' },
            h('span', { class: 'mono', 'aria-label': `${name}, final ${info.hint || 'oculto'}` }, mask(info.hint)),
          ),
          h('div', { class: 'hint' }, name, info.updated_at && [', salvo ', moment(info.updated_at)]),
        ),
        !readOnly &&
          h(
            'div',
            { class: 'row' },
            onTest && btn(testLabel, test, 'sm'),
            swap,
            menu(
              'Mais ações da credencial',
              item('history', 'Histórico de testes', () => showHistory(owner, info.history || [])),
              onRemove &&
                item(
                  'trash',
                  'Remover ' + lower,
                  async () => {
                    if (
                      await ask(removeText || `Remover a credencial de ${owner}? A integração para de funcionar até você cadastrar outra.`)
                    )
                      onRemove();
                  },
                  { danger: true },
                ),
            ),
          ),
      ),
      out,
    );
    if (focus) swap.focus();
  };
  if (info.saved) saved();
  else if (readOnly) fill(box, h('p', { class: 'muted' }, 'Nenhuma credencial cadastrada. Só administradores podem cadastrar.'));
  else form(false);
  return box;
}

export { credential, credentialState, moment, stateBadge, testResult };
