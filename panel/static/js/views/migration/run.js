/* Migração: acompanhamento e conferência de uma execução. */
import { act, api, authHeaders } from '../../core/api.js';
import { h } from '../../core/dom.js';
import { dur } from '../../core/format.js';
import { render } from '../../core/router.js';
import { ask, badge, head } from '../../core/ui.js';
import { MIG_RUN, MIG_ST, migBadge, simName } from './common.js';

const VERIFY = { ok: ['success', 'confere'], divergente: ['failed', 'diverge'], ausente: ['failed', 'ausente'] };

const CUT = {
  ok: ['success', 'certo'],
  atencao: ['warning', 'atenção'],
  falhou: ['failed', 'falhou'],
  voltou: ['warning', 'voltou atrás'],
};

const lasting = seconds => dur(1, 1 + seconds).replace(' min 0 s', ' min');

/** O que diria o dia da virada: passo a passo, com o tempo de cada um. */
function cutoverCard(v, busy, run) {
  const c = v.cutover;
  const ready = ['concluido', 'concluido_com_ressalvas'].includes(v.status);
  const result =
    c &&
    {
      ok: ['success', c.warn ? 'virada possível, com pontos de atenção' : 'virada pronta'],
      voltou: ['warning', 'falhou e voltou ao ambiente atual'],
      interrompida: ['failed', 'interrompida antes de trocar o DNS'],
    }[c.status];
  return h(
    'div',
    { class: 'card', style: 'margin-bottom:16px' },
    h(
      'div',
      { class: 'row', style: 'flex-wrap:wrap' },
      h('h2', { style: 'margin:0' }, 'Dia da virada (simulado)'),
      result && badge(...result),
    ),
    h(
      'p',
      { class: 'muted' },
      ready
        ? 'Veja, na ordem, o que aconteceria no dia de trocar para a AWS e quanto tempo o sistema ficaria fora do ar. Suas aplicações não são tocadas.'
        : 'Disponível depois de executar a migração até o fim.',
    ),
    h(
      'div',
      { class: 'row', style: 'flex-wrap:wrap' },
      h(
        'button',
        { class: 'btn' + (ready && !c ? ' pri' : ''), disabled: busy || !ready, onclick: run('cutover', {}, 'Virada simulada') },
        c ? 'Simular de novo' : 'Simular a virada',
      ),
      h(
        'button',
        { class: 'btn', disabled: busy || !ready, onclick: run('cutover', { fail: true }, 'Falha e volta simuladas') },
        'Simular uma falha e a volta',
      ),
    ),
    c && [
      h(
        'p',
        { style: 'margin-top:14px' },
        'Tempo estimado fora do ar: ',
        h('b', {}, lasting(c.downtime)),
        h('span', { class: 'muted' }, ' (estimativa pelo tamanho dos backups e pelo tempo do DNS, não é uma medição)'),
      ),
      h(
        'table',
        {},
        h(
          'thead',
          {},
          h(
            'tr',
            {},
            ['Passo', 'Resultado', 'Tempo', 'O que acontece'].map(x => h('th', {}, x)),
          ),
        ),
        h(
          'tbody',
          {},
          c.steps.map((s, i) =>
            h(
              'tr',
              {},
              h('td', {}, `${i + 1}. ${s.title}`),
              h('td', {}, badge(...(CUT[s.status] || ['neutral', s.status]))),
              h('td', { class: 'mono' }, s.seconds ? lasting(s.seconds) : '—'),
              h('td', { class: 'muted' }, s.detail),
            ),
          ),
        ),
      ),
    ],
  );
}

export async function migRun(id) {
  const v = await api('GET', '/api/migration/runs/' + id);
  const busy = v.busy || v.status === 'executando' || v.status === 'ensaio';
  const run = (path, body, msg, confirmTxt) => async () => {
    if (confirmTxt && !(await ask(confirmTxt))) return;
    if (await act(() => api('POST', `/api/migration/runs/${id}/${path}`, body), msg)) render();
  };
  const areas = [...new Set(v.steps.map(s => s.area))];
  const counts = Object.entries(v.counts).map(([k, n]) => h('span', { style: 'margin-right:10px' }, migBadge(MIG_ST, k), ' ', n));
  const report = async () => {
    const r = await fetch(`/api/migration/runs/${id}/report`, { credentials: 'same-origin', headers: authHeaders() });
    const b = await r.blob();
    const a = h('a', { href: URL.createObjectURL(b), download: `migracao-${id}.md` });
    document.body.append(a);
    a.click();
    a.remove();
  };
  const node = h(
    'div',
    {},
    head(
      v.name,
      [
        h('a', { href: '#/migration', style: 'text-decoration:underline' }, '← migrações'),
        ' · ',
        migBadge(MIG_RUN, v.status),
        ' · ',
        simName(v.endpoint),
        ' · ',
        v.region,
      ],
      h('button', { class: 'btn', disabled: busy, onclick: run('execute', { dry_run: true }, 'Ensaio iniciado') }, 'Ensaio'),
      h(
        'button',
        {
          class: 'btn' + (v.cutover || /verificação:/.test(v.summary || '') ? '' : ' pri'),
          disabled: busy,
          onclick: run('execute', {}, 'Execução iniciada'),
        },
        v.status === 'planejado' ? 'Executar' : 'Executar de novo',
      ),
      h('button', { class: 'btn', disabled: busy, onclick: run('verify', {}, 'Verificação concluída') }, 'Verificar'),
      h('button', { class: 'btn', onclick: report }, 'Relatório'),
      h(
        'button',
        {
          class: 'btn dan',
          disabled: busy,
          onclick: run('rollback', {}, 'Revertido', 'Remover do simulador tudo o que esta migração criou?'),
        },
        'Reverter',
      ),
    ),
    h(
      'div',
      { class: 'card', style: 'margin-bottom:16px' },
      h('div', { class: 'row', style: 'flex-wrap:wrap' }, counts),
      v.summary && h('p', { class: 'muted' }, v.summary),
      h(
        'p',
        { class: 'hint' },
        'Ensaio só confere o plano e a conexão. Executar cria os recursos no simulador; Verificar lê de volta e compara (hash dos backups, valores dos segredos, réplicas). Reverter remove tudo em ordem inversa. Nada disso altera o painel.',
      ),
    ),
    cutoverCard(v, busy, run),
    areas.map(a =>
      h(
        'div',
        { class: 'card', style: 'margin-bottom:12px' },
        h('h2', {}, (v.area_labels || {})[a] || a),
        h(
          'table',
          {},
          h(
            'thead',
            {},
            h(
              'tr',
              {},
              ['Etapa', 'Resultado', 'Verificação', 'Detalhe'].map(x => h('th', {}, x)),
            ),
          ),
          h(
            'tbody',
            {},
            v.steps
              .filter(s => s.area === a)
              .map(s =>
                h(
                  'tr',
                  {},
                  h('td', {}, s.title),
                  h('td', {}, migBadge(MIG_ST, s.status)),
                  h('td', {}, s.verify ? migBadge(VERIFY, s.verify) : '—'),
                  h('td', { class: 'muted' }, s.verify_detail || s.detail || '—'),
                ),
              ),
          ),
        ),
      ),
    ),
  );
  return { node, poll: busy };
}
