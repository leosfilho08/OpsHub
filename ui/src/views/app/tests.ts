/* Aba Testes: a lista com o último resultado de cada teste, e a página de um resultado com os casos e o log.
   Quem é de uma organização acompanha os resultados; o servidor não envia a ela como o teste é feito. */
import { act, api } from '../../core/api';
import { h } from '../../core/dom';
import { ago, count, dur, num, sha7, when } from '../../core/format';
import { icon } from '../../core/icons';
import { go, render } from '../../core/router';
import { isClient, staff } from '../../core/state';
import { dataTable } from '../../core/table';
import { alertBox, ask, badge, btn, divider, empty, item, mark, menu, toast } from '../../core/ui';
import { dependencies } from './dependencies';
import { idleTests } from './idle-tests';
import { chooseTest, testForm } from './test-form';

const STATE = {
  passed: ['success', 'passou'],
  failed: ['failed', 'falhou'],
  error: ['failed', 'não rodou'],
  running: ['running', 'em andamento'],
  queued: ['running', 'na fila'],
  canceled: ['skipped', 'cancelado'],
  skipped: ['skipped', 'não se aplica'],
};
const PLACE = { '': 'produção', test: 'ambiente de teste', preview: 'prévia de Pull Request' };
const TRIGGER = { pipeline: 'rodou na publicação', schedule: 'rodou no horário marcado', manual: 'pedido por ' };
const MOMENT = { before: 'Antes de publicar', after: 'Depois de publicar', manual: 'Fora das publicações' };
const active = r => r && ['queued', 'running'].includes(r.status);
const runHref = (a, id) => `#/apps/${a.id}/tests/resultado/${id}`;
const state = r => badge(...STATE[r.status]);
const spent = r => (r.finished_at - r.started_at < 1 ? 'menos de 1 s' : dur(r.started_at, r.finished_at));

/** «42 passaram», «2 de 42 falharam» ou o motivo. */
const outcome = r =>
  r.failed
    ? r.total > 1
      ? `${r.failed} de ${r.total} falharam`
      : r.note || 'falhou'
    : r.status === 'passed' && r.total > 1
      ? `${r.total - r.skipped} passaram`
      : r.note || '';

const start = async (a, t) => {
  const r = await act(() => api('POST', `/api/apps/${a.id}/tests/${t.id}/run`), 'Teste iniciado');
  if (r) go(runHref(a, r.run));
};

async function change(a, t, body, say) {
  if (await act(() => api('PUT', `/api/apps/${a.id}/tests/${t.id}`, body), say)) render();
}

async function remove(a, t) {
  if (!(await ask(`Remover o teste ${t.name}? Os resultados guardados também saem.`))) return false;
  const ok = await act(() => api('DELETE', `/api/apps/${a.id}/tests/${t.id}`), 'Teste removido');
  if (ok) location.hash.endsWith('/tests') ? render() : go(`#/apps/${a.id}/tests`);
  return !!ok;
}

// os últimos resultados, do mais antigo ao mais novo; cada quadrado abre o seu
const historyBar = (a, runs) =>
  h(
    'span',
    { class: 'chain runs' },
    [...runs].reverse().map(r =>
      h('a', {
        href: runHref(a, r.id),
        class: STATE[r.status][0],
        title: `${STATE[r.status][1]}, ${ago(r.started_at)}`,
        'aria-label': `Resultado ${STATE[r.status][1]}, ${ago(r.started_at)}`,
      }),
    ),
  );

const about = t =>
  t.source === 'ready'
    ? `${t.kind_name}: ${t.config.pages ? t.config.pages.map(p => p.path).join(', ') : t.config.path || 'domínio da aplicação'}`
    : t.command.split('\n')[0];

/** O comando inteiro fica guardado: quem precisa conferir abre. */
const command = t =>
  h(
    'details',
    { class: 'plain small' },
    h('summary', {}, 'Ver o comando', h('span', { class: 'sr-only' }, ' de ' + t.name)),
    h('div', { class: 'hint mono wrap' }, t.command),
  );

const testRow = (a, t) => {
  const locked = t.locked && !staff('admin'),
    can_edit = staff('dev') && !locked;
  return menu(
    'Mais ações de ' + t.name,
    can_edit && item('edit', 'Editar', null, { href: `#/apps/${a.id}/tests/${t.id}` }),
    can_edit &&
      item(t.enabled ? 'pause' : 'play', t.enabled ? 'Desligar' : 'Ligar', () =>
        change(a, t, { enabled: !t.enabled }, t.enabled ? 'Teste desligado' : 'Teste ligado'),
      ),
    staff('admin') &&
      item(t.locked ? 'unlock' : 'lock', t.locked ? 'Deixar de ser obrigatório' : 'Tornar obrigatório', () =>
        change(a, t, { locked: !t.locked }, t.locked ? 'O teste deixou de ser obrigatório' : 'Só administradores podem mudar este teste'),
      ),
    can_edit && divider(),
    can_edit && item('trash', 'Remover', () => remove(a, t), { danger: true }),
  );
};

const testsTable = (a, d) =>
  dataTable({
    key: 'tests:' + a.id,
    title: 'Testes desta aplicação',
    rows: d.tests,
    search: t => [t.name, t.command, t.kind_name, t.repo_url].filter(Boolean).join(' '),
    placeholder: 'Buscar teste',
    rowCls: t => (t.enabled === false ? 'off' : ''),
    columns: [
      {
        name: 'Teste',
        sort: t => t.name,
        cell: t => [
          h(
            'div',
            {},
            h('b', {}, t.name),
            t.locked && [' ', h('span', { title: 'Só um administrador muda' }, badge('info', 'obrigatório'))],
            t.enabled === false && [' ', badge('skipped', 'desligado')],
          ),
          isClient()
            ? h('div', { class: 'hint' }, t.kind_name || 'Teste do código')
            : t.source === 'ready'
              ? h('div', { class: 'hint' }, about(t))
              : command(t),
          t.source === 'git' && h('div', { class: 'hint' }, 'de ', t.repo_url.replace(/^https?:\/\//, '').replace(/\.git$/, '')),
        ],
      },
      {
        name: 'Quando',
        sort: t => t.moment,
        cell: t => [
          h('div', {}, MOMENT[t.moment]),
          h(
            'div',
            { class: 'hint' },
            t.moment === 'manual'
              ? t.schedule_text || 'quando alguém clicar'
              : (t.blocking ? 'barra se falhar' : 'só avisa') + (t.schedule_text ? `, e ${t.schedule_text}` : ''),
          ),
        ],
      },
      {
        name: 'Último resultado',
        sort: t => (t.last ? t.last.id : 0),
        cell: t =>
          t.last
            ? [
                h(
                  'div',
                  { class: 'row' },
                  h('a', { href: runHref(a, t.last.id) }, state(t.last)),
                  t.history.length > 1 && historyBar(a, t.history),
                ),
                h(
                  'div',
                  { class: 'hint' },
                  [outcome(t.last), t.last.finished_at && spent(t.last), ago(t.last.started_at)].filter(Boolean).join(', '),
                ),
              ]
            : h('span', { class: 'muted' }, 'Ainda não rodou'),
      },
      !isClient() && {
        name: '',
        cls: 'r',
        cell: t =>
          h(
            'div',
            { class: 'row end nw' },
            staff('dev') &&
              btn('Rodar', () => start(a, t), 'sm', { icon: 'play', disabled: active(t.last), 'aria-label': 'Rodar ' + t.name }),
            testRow(a, t),
          ),
      },
    ].filter(Boolean),
  });

async function runAll(a) {
  const r = await act(() => api('POST', `/api/apps/${a.id}/tests/run`));
  if (!r) return;
  toast(count(r.runs.length, 'teste iniciado', 'testes iniciados'));
  r.skipped.forEach(s => toast(s, true));
  render();
}

function listPage(a, d) {
  const on = d.tests.filter(t => t.enabled !== false),
    bad = on.filter(t => t.last && ['failed', 'error'].includes(t.last.status));
  const add = h('a', { class: 'btn pri', href: `#/apps/${a.id}/tests/novo` }, icon('plus'), 'Novo teste');
  if (!d.tests.length && isClient())
    return h(
      'div',
      {},
      empty(
        'Nenhum teste nesta aplicação',
        'A equipe que administra a plataforma cadastra os testes. Quando houver um, o resultado de cada publicação aparece aqui.',
      ),
      pipelineTest(a, d),
    );
  if (!d.tests.length)
    return h(
      'div',
      {},
      pipelineTest(a, d),
      idleTests(a.id, d.idle),
      empty(
        'Nenhum teste cadastrado ainda',
        'Traga os testes que o repositório já tem, os de outro repositório, ou use um pronto, como conferir se as páginas abrem. Eles rodam antes ou depois de publicar e podem barrar uma versão ruim.',
        staff('dev') && add,
      ),
    );
  return h(
    'div',
    {},
    h(
      'div',
      { class: 'dt-bar mb4' },
      bad.length
        ? mark('bad', `${count(bad.length, 'teste não passou', 'testes não passaram')} na última vez`)
        : mark(
            on.some(t => t.last) ? 'ok' : 'info',
            on.some(t => t.last)
              ? 'Tudo passou na última vez'
              : isClient()
                ? 'O primeiro resultado aparece quando os testes rodarem'
                : 'Rode os testes para ver o primeiro resultado',
          ),
      h('span', { class: 'grow' }),
      staff('dev') && btn('Rodar todos', () => runAll(a), '', { icon: 'play', disabled: !on.length || on.some(t => active(t.last)) }),
      staff('dev') && add,
    ),
    testsTable(a, d),
    pipelineTest(a, d),
  );
}

/** O comando de teste que já mora na configuração da pipeline: continua valendo e aparece aqui para ninguém o procurar. */
const pipelineTest = (a, d) => {
  if (isClient())
    return (
      d.pipeline_tests &&
      h(
        'p',
        { class: 'hint mt4 mb4' },
        'Os testes do código também rodam em toda publicação. ',
        h('a', { class: 'ul', href: `#/apps/${a.id}/pipelines` }, 'Ver as publicações'),
        '.',
      )
    );
  return d.pipeline.command
    ? h(
        'p',
        { class: 'hint mt4 mb4' },
        'A pipeline também roda ',
        h('span', { class: 'mono' }, d.pipeline.command),
        ' em toda publicação. ',
        !isClient() && [h('a', { class: 'ul', href: `#/apps/${a.id}/flow` }, 'Configurar na pipeline'), '.'],
      )
    : d.required &&
        !d.tests.some(t => t.enabled && t.blocking && t.moment === 'before') &&
        h(
          'div',
          { class: 'mb4 mt4' },
          alertBox(
            'warn',
            'Esta aplicação precisa de um teste',
            'A Pipeline padrão exige um teste que barre antes de publicar. Sem ele, a próxima publicação para.',
          ),
        );
};

/* ------------------------------------------------------------------ resultado */
const casesTable = r =>
  dataTable({
    key: 'cases:' + r.test_id,
    title: 'Casos',
    rows: r.cases,
    search: c => `${c.name} ${c.message}`,
    placeholder: 'Buscar caso',
    filters: [
      {
        id: 'status',
        label: 'Todos',
        options: [
          ['failed', 'Falharam'],
          ['passed', 'Passaram'],
          ['skipped', 'Pulados'],
        ],
        test: (c, v) => c.status === v,
      },
    ],
    columns: [
      {
        name: 'Caso',
        cell: c => [
          mark({ passed: 'ok', failed: 'bad', skipped: 'muted' }[c.status], c.name),
          c.message &&
            (c.message.includes('\n') || c.message.length > 160
              ? h(
                  'details',
                  {},
                  h('summary', { class: 'hint' }, c.message.split('\n')[0].slice(0, 160)),
                  h('pre', { class: 'log' }, c.message),
                )
              : h('div', { class: 'hint' }, c.message)),
        ],
      },
      { name: 'Tempo', cls: 'r', sort: c => c.ms, cell: c => (c.ms ? (c.ms < 1000 ? `${c.ms} ms` : `${num(c.ms / 1000)} s`) : '—') },
    ],
  });

async function resultPage(a, id) {
  const [r, d] = await Promise.all([api('GET', `/api/apps/${a.id}/test-runs/${id}`), api('GET', `/api/apps/${a.id}/tests`)]),
    t = d.tests.find(x => x.id === r.test_id),
    live = active(r);
  const cancel = async () => {
    if (await act(() => api('POST', `/api/apps/${a.id}/test-runs/${id}/cancel`), 'Teste cancelado')) render();
  };
  const facts = [
    TRIGGER[r.trigger] + (r.trigger === 'manual' ? r.actor : ''),
    when(r.started_at),
    r.finished_at && 'durou ' + spent(r),
    PLACE[r.place],
  ].filter(Boolean);
  const node = h(
    'div',
    {},
    h('p', { class: 'mb4' }, h('a', { class: 'ul', href: `#/apps/${a.id}/tests` }, 'Todos os testes')),
    h(
      'div',
      { class: 'dt-bar run-head mb4' },
      h(
        'div',
        { class: 'grow' },
        h('h2', {}, r.name, ' ', state(r)),
        h(
          'div',
          { class: 'hint' },
          facts.join(', '),
          r.sha && [', versão ', h('span', { class: 'mono' }, sha7(r.sha))],
          r.deployment_id && [
            ', ',
            h('a', { class: 'ul', href: `#/apps/${a.id}/pipelines/${r.deployment_id}` }, 'publicação #' + r.deployment_id),
          ],
        ),
      ),
      live && staff('dev') && btn('Cancelar', cancel, 'dan'),
      !live &&
        staff('dev') &&
        t &&
        !(t.locked && !staff('admin')) &&
        h('a', { class: 'btn', href: `#/apps/${a.id}/tests/${t.id}` }, icon('edit'), 'Editar'),
      !live && staff('dev') && t && btn('Rodar de novo', () => start(a, t), 'pri', { icon: 'play' }),
    ),
    !live &&
      ['failed', 'error'].includes(r.status) &&
      h(
        'div',
        { class: 'mb4' },
        alertBox('bad', r.failed ? outcome(r) : STATE[r.status][1][0].toUpperCase() + STATE[r.status][1].slice(1), r.note),
      ),
    r.status === 'skipped' && h('div', { class: 'mb4' }, alertBox('info', 'Este teste não se aplica agora', r.note)),
    r.cases.length > 0 && casesTable(r),
    r.log &&
      h(
        'section',
        { class: 'mt6' },
        h('h2', { class: 'mb2' }, 'Log'),
        h('pre', { class: 'log tall', tabindex: '0', 'aria-label': 'Log do teste' }, r.log),
      ),
    r.log === null && h('p', { class: 'hint mt6' }, 'O log do teste aparece para quem tem o perfil Desenvolvedor na organização.'),
    live &&
      r.log !== null &&
      !r.log &&
      h(
        'p',
        { class: 'muted' },
        r.status === 'queued' ? 'Esperando a vez: dois testes rodam ao mesmo tempo.' : 'Preparando o container do teste…',
      ),
    t && t.history.length > 1 && h('section', { class: 'mt6' }, h('h2', { class: 'mb2' }, 'Últimos resultados'), historyBar(a, t.history)),
  );
  return { node, poll: live, every: 2000 };
}

/* ------------------------------------------------------------------ endereços: tests, tests/novo[/tipo], tests/<id>, tests/resultado/<id> */
async function tabTests(a, parts) {
  if (parts[3] === 'resultado') return resultPage(a, Number(parts[4]) || 0);
  const d = await api('GET', `/api/apps/${a.id}/tests`);
  const t = d.tests.find(x => String(x.id) === parts[3]);
  if (staff('dev') && parts[3] === 'novo') return { node: parts[4] ? testForm(a, d, null, parts[4]) : chooseTest(a, d), live: true };
  if (staff('dev') && t && !(t.locked && !staff('admin')))
    return { node: testForm(a, d, t, t.source === 'ready' ? t.kind : t.source, () => remove(a, t)), live: true };
  const list = listPage(a, d);
  if (!isClient()) list.append(dependencies(a));
  return { node: list, poll: d.tests.some(x => active(x.last)) };
}

export { tabTests };
