/* Correção de uma publicação que falhou: a que o painel já sabe (um clique) e a que a IA escreve num pull request. */
import { act, api } from '../../core/api';
import { fill, h } from '../../core/dom';
import { sentence } from '../../core/format';
import { can } from '../../core/state';
import { alertBox, btn, ext, sel } from '../../core/ui';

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

/** O banco que falta à aplicação, com o botão que resolve. onDone(resposta) roda depois de vincular; a resposta traz `deployment` quando já publicou de novo. */
function needBox(appId, n, onDone) {
  const solve = (label, body, cls = 'pri') =>
    btn(
      label,
      async () => {
        const r = await act(() => api('POST', `/api/apps/${appId}/databases/needed`, { engine: n.engine, ...body() }), 'Banco vinculado');
        if (r) onDone(r);
      },
      cls,
    );
  const dev = can('dev'),
    pick = sel(
      n.choices.map(d => [d.id, d.name]),
      '',
    );
  pick.setAttribute('aria-label', 'Banco para vincular');
  const buttons =
    n.state === 'down'
      ? [h('a', { class: 'btn pri', href: '#/databases/' + n.database.id }, 'Abrir o banco')]
      : !dev
        ? []
        : n.state === 'wrong_name'
          ? [solve(`Usar a variável ${n.env}`, () => ({}))]
          : [
              n.choices.length > 0 && [pick, solve('Vincular este banco', () => ({ database_id: Number(pick.value) }))],
              solve(`Criar um ${n.label} e vincular`, () => ({}), n.choices.length ? '' : 'pri'),
            ];
  const title = {
    missing: `Falta o banco de dados (${n.label})`,
    wrong_name: 'O banco está em outra variável',
    down: 'O banco não está no ar',
  }[n.state];
  return h(
    'div',
    { class: 'need' },
    alertBox('bad', title, sentence(n.cause.replace(/^Falta o banco de dados: /, ''))),
    dev || n.state === 'down' ? h('div', { class: 'row mt3' }, buttons) : h('p', { class: 'hint mt3' }, n.fix),
    dev &&
      n.state !== 'down' &&
      h('p', { class: 'hint mt2' }, 'A aplicação recebe o endereço e a senha sozinha, e o painel publica de novo.'),
  );
}

/** O que dá para fazer com esta falha, ou null. onFixed(resposta) roda depois que a nova publicação foi pedida. */
function fixBox(d, onFixed) {
  if (d.need) return h('div', { class: 'mt4' }, needBox(d.app_id, d.need, onFixed));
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

export { fixBox, needBox };
