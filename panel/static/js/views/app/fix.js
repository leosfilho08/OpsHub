/* Correção de uma publicação que falhou: a que o painel já sabe (um clique) e a que a IA escreve num pull request. */
import { act, api } from '../../core/api.js';
import { fill, h } from '../../core/dom.js';
import { alertBox, btn, ext } from '../../core/ui.js';

const POLL = 3000;

const change = f =>
  f.field === 'git_account' ? 'usar a conta Git conectada em Integrações' : f.before ? `de ${f.before} para ${f.after}` : String(f.after);

/** Botão que pede a correção à IA e mostra o pull request quando ele abrir. */
function aiFix(d) {
  const box = h('div', { class: 'mt3', role: 'status' });
  const show = c =>
    c.status === 'open'
      ? alertBox(
          'ok',
          c.title,
          (c.detail.note || '') + ' Confira a mudança e junte se concordar: nada é publicado antes disso.',
          ext(c.url, 'Abrir o pull request'),
        )
      : alertBox('warn', c.status === 'nothing' ? 'A IA não propôs uma mudança' : 'A correção não saiu', c.detail.note, ask());
  const follow = async id => {
    if (!box.isConnected) return;
    const r = await api('GET', `/api/apps/${d.app_id}/changes`).catch(() => null),
      c = r && r.changes.find(x => x.id === id);
    if (c && c.status !== 'working') return fill(box, show(c));
    setTimeout(() => follow(id), POLL);
  };
  const waiting = id => {
    fill(box, h('p', { class: 'hint' }, 'A IA está escrevendo a correção. Leva até uns três minutos; pode sair desta tela.'));
    setTimeout(() => follow(id), POLL);
  };
  const ask = () =>
    btn(
      'Pedir a correção à IA',
      async () => {
        const r = await act(() => api('POST', `/api/deployments/${d.id}/ai-fix`));
        if (r) waiting(r.id);
      },
      'sm',
      { icon: 'spark', title: 'Envia o log e os arquivos ligados à falha, sem segredos, e abre um pull request' },
    );
  fill(box, ask());
  api('GET', `/api/apps/${d.app_id}/changes`)
    .then(r => r.changes.find(c => c.deployment_id === d.id))
    .then(c => c && (c.status === 'working' ? waiting(c.id) : fill(box, show(c))))
    .catch(() => {});
  return box;
}

/** O que dá para fazer com esta falha, ou null. onFixed(resposta) roda depois que a nova publicação foi pedida. */
function fixBox(d, onFixed) {
  if (!d.fix && !d.ai_fix) return null;
  const f = d.fix;
  return h(
    'div',
    { class: 'mt4' },
    f &&
      alertBox(
        'info',
        `Correção pronta: ${f.label}, ${change(f)}`,
        f.why,
        btn(
          'Corrigir e publicar de novo',
          async () => {
            const r = await act(() => api('POST', `/api/deployments/${d.id}/fix`), 'Ajuste corrigido');
            if (r) onFixed(r);
          },
          'pri',
        ),
      ),
    d.ai_fix && aiFix(d),
  );
}

export { fixBox };
