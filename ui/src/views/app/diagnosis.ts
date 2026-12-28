/* Por que a publicação falhou e como corrigir: o primeiro bloco da página dela, antes das etapas e do log. */
import { act, api } from '../../core/api';
import { fill, h } from '../../core/dom';
import { linked } from '../../core/places';
import { go } from '../../core/router';
import { EXTRA, can, staff } from '../../core/state';
import { alertBox, badge, btn } from '../../core/ui';
import { fixBox } from './fix';
import { publish } from './publish';

const SURE = { alta: 'success', média: 'warning' };

/** Uma falha antiga não pede mais nada: diz qual publicação veio depois e leva até ela. */
function later(a, d) {
  const last = a.last_deployment;
  if (!last || last.id <= d.id || last.status !== 'success') return null;
  return alertBox(
    'info',
    'Esta falha é antiga',
    `Depois dela, a publicação #${last.id} deu certo.`,
    h('a', { class: 'btn sm', href: `#/apps/${a.id}/pipelines/${last.id}` }, 'Abrir a #' + last.id),
  );
}

const aiText = ai =>
  h(
    'div',
    { class: 'mt4' },
    h('b', {}, 'Análise da IA ' + (ai.model ? `(${ai.model})` : '')),
    h('p', { class: 'pre' }, ai.text),
    h('div', { class: 'hint' }, 'Os segredos foram retirados do log antes do envio.'),
  );

/** showLog leva ao log da etapa que falhou. */
function diagnosisBox(a, d, showLog) {
  const g = d.diagnosis;
  if (!g || d.status !== 'failed') return null;
  const newest = !a.last_deployment || a.last_deployment.id <= d.id,
    stage = d.stages.find(s => s.name === g.stage),
    fixed =
      !d.need && (d.fix || d.ai_fix) && fixBox(d, r => go(r.deployment ? `#/apps/${a.id}/pipelines/${r.deployment}` : '#/apps/' + a.id)),
    solved = d.need || d.fix, // já existe um botão azul que resolve
    again = newest && !solved && can('dev') && !a.running_pipeline;
  const box = h('section', { class: 'card diag mb4', 'aria-labelledby': 'diag-t' });
  const paint = g =>
    fill(
      box,
      h(
        'div',
        { class: 'row' },
        h('h2', { class: 'm0', id: 'diag-t' }, 'Causa provável'),
        badge(SURE[g.confidence] || 'skipped', 'confiança ' + g.confidence),
        stage && h('span', { class: 'muted' }, 'etapa ' + stage.label),
        g.transient &&
          h(
            'span',
            { class: 'badge b-warning', title: 'Erros de rede costumam ser passageiros; o painel já repete o clone até 3 vezes.' },
            'pode ser passageira',
          ),
      ),
      h('p', { class: 'diag-sum' }, linked(g.cause)),
      !d.need &&
        g.fix &&
        g.fix.length > 0 && [
          h('h3', { class: 'mt3' }, 'Como corrigir'),
          h(
            'ol',
            {},
            g.fix.map(x => h('li', {}, linked(x))),
          ),
        ],
      fixed,
      h(
        'div',
        { class: 'row mt4' },
        again && g.transient && btn('Publicar de novo', () => publish(a), 'sm pri'),
        btn('Ver o log da etapa', showLog, 'sm' + (again && !g.transient ? ' pri' : '')),
        again && !g.transient && btn('Publicar de novo', () => publish(a), 'sm'),
        g.category === 'rede' && staff('dev') && btn('Testar conexão do repositório', () => EXTRA.netCheck(a), 'sm'),
        g.last_good && staff('dev') && h('a', { class: 'btn sm', href: `#/apps/${a.id}/versions` }, 'Ver versões anteriores'),
        !g.ai &&
          staff('dev') &&
          btn(
            'Analisar com IA',
            async () => {
              const r = await act(() => api('POST', `/api/deployments/${d.id}/diagnosis`));
              if (r && r.diagnosis) paint(r.diagnosis);
            },
            'sm',
          ),
      ),
      g.ai && aiText(g.ai),
      (g.first_error || (g.evidence && g.evidence.length > 0) || g.hint) &&
        h(
          'details',
          { class: 'plain mt4' },
          h('summary', { class: 'muted' }, 'Trechos do log que levaram a esta conclusão'),
          g.first_error &&
            h('div', { class: 'diag-first' }, h('span', { class: 'muted' }, 'Primeira linha de erro'), h('code', {}, g.first_error)),
          g.evidence && g.evidence.length > 0 && h('pre', { class: 'log' }, g.evidence.join('\n')),
          g.hint && h('p', { class: 'muted' }, linked(g.hint)),
        ),
    );
  paint(g);
  return h(
    'div',
    {},
    [later(a, d)].filter(Boolean).map(x => h('div', { class: 'mb4' }, x)),
    box,
  );
}

export { diagnosisBox };
