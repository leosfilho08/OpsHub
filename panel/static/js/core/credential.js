/* Credencial já cadastrada: máscara, datas, resultado do último teste e as ações testar, substituir e remover.
   O servidor nunca devolve a chave; a tela só recebe os últimos caracteres. */
import { fill, h } from './dom.js';
import { ago, when } from './format.js';
import { icon } from './icons.js';
import { secret } from './secret.js';
import { ask, btn, item, menu, toast } from './ui.js';

/** "hoje às 14:03" para a pessoa, com a data completa na dica */
const moment = ts => (ts ? h('time', { title: when(ts), datetime: new Date(ts * 1000).toISOString() }, ago(ts)) : 'data não registrada');

const mask = hint => '••••••••••••' + (hint || '').replace(/^…/, '');

/**
 * info: { saved, hint, updated_at, last_test: { ok, at, detail } }
 * onSave(valor) grava e devolve false se não deu certo; onRemove e onTest são opcionais
 */
function credential({ name = 'Chave de API', info, placeholder, onSave, onRemove, onTest, readOnly, removeText, saveLabel }) {
  const box = h('div', {});
  const form = replacing => {
    const input = secret({ placeholder, label: replacing ? 'Nova ' + name.toLowerCase() : name });
    const save = async () => {
      if (!input.value) {
        toast('Cole o valor antes de salvar', true);
        return input.focus();
      }
      await onSave(input.value);
    };
    input.addEventListener('keydown', e => e.key === 'Enter' && e.target.tagName === 'INPUT' && go.click());
    const go = btn(replacing ? 'Salvar no lugar da atual' : saveLabel || 'Salvar', save, 'pri');
    fill(
      box,
      h('label', { onclick: () => input.focus() }, replacing ? 'Nova ' + name.toLowerCase() : name),
      input,
      replacing && h('div', { class: 'hint mt2' }, 'A atual continua valendo até você salvar. O resto da configuração não muda.'),
      h(
        'div',
        { class: 'row mt3' },
        go,
        replacing && h('button', { type: 'button', class: 'btn', onclick: () => saved(true) }, 'Cancelar'),
      ),
    );
    if (replacing) input.focus();
  };
  const saved = focus => {
    const swap = h('button', { type: 'button', class: 'btn sm', onclick: () => form(true) }, 'Substituir');
    fill(
      box,
      h(
        'div',
        { class: 'cred-k' },
        icon('key'),
        h(
          'div',
          { class: 'grow' },
          h('div', { class: 'hint' }, name),
          h('span', { class: 'mono', 'aria-label': `${name} cadastrada, final ${info.hint || 'oculto'}` }, mask(info.hint)),
        ),
        h('span', { class: 'hint' }, 'Atualizada ', moment(info.updated_at)),
        !readOnly &&
          h(
            'div',
            { class: 'row' },
            onTest && btn('Testar conexão', onTest, 'sm'),
            swap,
            onRemove &&
              menu(
                'Mais ações da credencial',
                item(
                  'trash',
                  'Remover ' + name.toLowerCase(),
                  async () => {
                    if (await ask(removeText || `Remover ${name.toLowerCase()}? A integração para de funcionar até você cadastrar outra.`))
                      onRemove();
                  },
                  { danger: true },
                ),
              ),
          ),
      ),
    );
    if (focus) swap.focus();
  };
  if (info.saved) saved();
  else if (readOnly) fill(box, h('p', { class: 'muted' }, 'Nenhuma credencial cadastrada. Só administradores podem cadastrar.'));
  else form(false);
  return box;
}

/** Lista dos últimos testes, do mais novo ao mais antigo */
const history = list =>
  list && list.length
    ? h(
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
              h(
                'td',
                {},
                h(
                  'span',
                  { class: 'badge b-' + (t.ok ? 'success' : t.soft ? 'warning' : 'failed') },
                  t.label || (t.ok ? 'conectado' : 'falhou'),
                ),
              ),
              h(
                'td',
                { class: 'muted wrap' },
                [t.detail, t.model, t.latency_ms != null && t.latency_ms + ' ms'].filter(Boolean).join(' · '),
              ),
            ),
          ),
        ),
      )
    : h('p', { class: 'muted' }, 'Nenhum teste feito ainda.');

export { credential, history, moment };
