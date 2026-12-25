/* Migração: acompanhamento e conferência de uma execução. */
import { act, api, authHeaders } from '../../core/api.js';
import { h } from '../../core/dom.js';
import { dur } from '../../core/format.js';
import { render } from '../../core/router.js';
import { dataTable } from '../../core/table.js';
import { ask, badge, btn, crumbs, divider, head, item, menuBtn, section } from '../../core/ui.js';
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
function cutover(v, busy, run) {
  const c = v.cutover;
  const ready = ['concluido', 'concluido_com_ressalvas'].includes(v.status);
  const result =
    c &&
    {
      ok: ['success', c.warn ? 'virada possível, com pontos de atenção' : 'virada pronta'],
      voltou: ['warning', 'falhou e voltou ao ambiente atual'],
      interrompida: ['failed', 'interrompida antes de trocar o DNS'],
    }[c.status];
  return section(
    'Dia da virada (simulado)',
    'O que aconteceria, na ordem, no dia de trocar para a AWS. Suas aplicações não são tocadas.',
    !ready && h('p', { class: 'muted mb3' }, 'Disponível depois de executar a migração até o fim.'),
    h(
      'div',
      { class: 'row' },
      btn(c ? 'Simular de novo' : 'Simular a virada', run('cutover', {}, 'Virada simulada'), ready && !c ? 'pri' : '', {
        disabled: busy || !ready,
      }),
      btn('Simular uma falha e a volta', run('cutover', { fail: true }, 'Falha e volta simuladas'), '', { disabled: busy || !ready }),
    ),
    c && [
      h(
        'div',
        { class: 'row mt4 mb3' },
        result && badge(...result),
        h('span', {}, 'Tempo estimado fora do ar: ', h('b', {}, lasting(c.downtime))),
      ),
      dataTable({
        key: 'mig-cutover',
        rows: c.steps.map((s, i) => ({ ...s, n: i + 1 })),
        columns: [
          { name: 'Passo', cell: s => `${s.n}. ${s.title}` },
          { name: 'Resultado', cell: s => badge(...(CUT[s.status] || ['neutral', s.status])) },
          { name: 'Tempo', cell: s => h('span', { class: 'mono' }, s.seconds ? lasting(s.seconds) : '—') },
          { name: 'O que acontece', cell: s => h('span', { class: 'muted' }, s.detail) },
        ],
      }),
      h('p', { class: 'hint mt3' }, 'Estimativa pelo tamanho dos backups e pelo tempo do DNS; não é uma medição.'),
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
  const report = async () => {
    const r = await fetch(`/api/migration/runs/${id}/report`, { credentials: 'same-origin', headers: authHeaders() });
    const b = await r.blob();
    const a = h('a', { href: URL.createObjectURL(b), download: `migracao-${id}.md` });
    document.body.append(a);
    a.click();
    a.remove();
  };
  const labels = v.area_labels || {};
  const areaName = a => (labels[a] || a).replace(' → ', ' para ');
  const areaOf = s => areaName(s.area);
  const verified = !!v.cutover || /verificação:/.test(v.summary || '');
  const steps = dataTable({
    key: 'mig-steps-' + id,
    title: 'Etapas',
    rows: v.steps,
    search: s => [s.title, areaOf(s), s.detail].join(' '),
    placeholder: 'Buscar etapa',
    size: 50,
    filters: [
      {
        id: 'area',
        label: 'Todas as áreas',
        options: [...new Set(v.steps.map(s => s.area))].map(a => [a, areaName(a)]),
        test: (s, a) => s.area === a,
      },
      {
        id: 'status',
        label: 'Todos os resultados',
        options: [...new Set(v.steps.map(s => s.status))].map(k => [k, (MIG_ST[k] || ['', k])[1]]),
        test: (s, k) => s.status === k,
      },
    ],
    columns: [
      { name: 'Etapa', sort: s => s.title, cell: s => s.title },
      { name: 'Área', sort: areaOf, cell: s => h('span', { class: 'muted' }, areaOf(s)) },
      { name: 'Resultado', sort: s => s.status, cell: s => migBadge(MIG_ST, s.status) },
      { name: 'Verificação', sort: s => s.verify || '', cell: s => (s.verify ? migBadge(VERIFY, s.verify) : '—') },
      { name: 'Detalhe', cell: s => h('span', { class: 'muted' }, s.verify_detail || s.detail || '—') },
    ],
  });
  const node = h(
    'div',
    {},
    crumbs(['#/migration', 'Migração AWS'], [null, v.name]),
    head(
      v.name,
      h('span', { class: 'row' }, migBadge(MIG_RUN, v.status), `${simName(v.endpoint)}, ${v.region}`),
      btn('Ensaio', run('execute', { dry_run: true }, 'Ensaio iniciado'), '', { disabled: busy }),
      btn('Verificar', run('verify', {}, 'Verificação concluída'), '', { disabled: busy }),
      btn(v.status === 'planejado' ? 'Executar' : 'Executar de novo', run('execute', {}, 'Execução iniciada'), verified ? '' : 'pri', {
        disabled: busy,
      }),
      menuBtn(
        'Ações',
        item('download', 'Baixar relatório', report),
        divider(),
        item('undo', 'Reverter', run('rollback', {}, 'Revertido', 'Remover do simulador tudo o que esta migração criou?'), {
          danger: true,
          disabled: busy,
        }),
      ),
    ),
    h(
      'div',
      { class: 'row mb2' },
      Object.entries(v.counts).map(([k, n]) => h('span', { class: 'row' }, migBadge(MIG_ST, k), String(n))),
    ),
    v.summary && h('p', { class: 'muted' }, v.summary),
    h(
      'p',
      { class: 'hint mb5' },
      'Ensaio só confere o plano e a conexão. Executar cria os recursos no simulador. Verificar lê de volta e compara. Reverter remove tudo na ordem inversa. Nada disso altera o painel.',
    ),
    steps,
    h('div', { class: 'sections mt5' }, cutover(v, busy, run)),
  );
  return { node, poll: busy };
}
