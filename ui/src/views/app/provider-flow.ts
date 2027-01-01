/* Pipeline do GitHub Actions ou do GitLab CI do mesmo commit, desenhada como a da Opsteira, e a frase que liga as duas. */
import { asError } from '../../core/errors';
import { act, api } from '../../core/api';
import { fill, h } from '../../core/dom';
import { dur } from '../../core/format';
import { linked } from '../../core/places';
import { staff } from '../../core/state';
import { badge, ext, toggle } from '../../core/ui';
import { sourceIcon, stageFlow } from './stage-flow';

const EVERY = 4000,
  MAX_RUNS = 6;
const LAST = new Map(); // última resposta por pipeline: voltar para a tela não pisca "Buscando…"

const providerName = p => (p === 'gitlab' ? 'GitLab CI' : 'GitHub Actions');
const siteName = p => (p === 'gitlab' ? 'GitLab' : 'GitHub');
const isBusy = st => ['running', 'queued', 'pending'].includes(st);

/** Job do provedor no formato das etapas da Opsteira */
const asStage = (run, provider) => j => ({
  source: 'ci',
  provider,
  name: `ci:${run.id}:${j.group}:${j.name}`,
  label: j.name,
  status: j.status === 'failed' && j.allow_failure ? 'warning' : j.status,
  started_at: ['skipped', 'cancelled'].includes(j.status) && !j.duration_s ? null : j.started_at,
  finished_at: j.finished_at,
  job: j,
  run,
});

/** Só a execução mais nova de cada workflow: a antiga, refeita no mesmo commit, não vale mais. A lista já vem da mais nova para a mais antiga. */
function newest(ci) {
  const seen = new Set();
  return ci.runs.filter(r => {
    const id = JSON.stringify([ci.provider === 'github' && r.name, r.event]);
    return !seen.has(id) && seen.add(id);
  });
}

/** Situação do conjunto das execuções do commit */
function overall(runs) {
  const has = st => runs.some(r => r.status === st);
  return runs.some(r => isBusy(r.status)) ? 'running' : has('failed') ? 'failed' : has('success') ? 'success' : 'cancelled';
}

/** [estado, frase] que explica, para esta publicação, o que uma pipeline tem a ver com a outra */
function relation(d, ci, jobs) {
  if (!ci.available || !ci.runs.length) return null;
  const who = providerName(ci.provider),
    state = overall(ci.runs),
    gate = d.stages.find(s => s.name === 'ci'),
    going = ['running', 'queued', 'waiting'].includes(d.status),
    now = jobs.filter(s => s.status === 'running').map(s => s.label),
    doing = now.length ? `: ${now.slice(0, 3).join(', ')}${now.length > 3 ? ` e mais ${now.length - 3}` : ''}` : '';
  const ended = { success: 'passou', failed: 'falhou', cancelled: 'foi cancelado' }[state];
  if (['rollback', 'scale', 'promote'].includes(d.trigger))
    return ['skipped', `Esta publicação reaproveita uma versão já pronta, por isso não depende do ${who}.`];
  if (d.trigger === 'check') return ['skipped', `As duas conferem o mesmo commit. Esta validação da Opsteira não publica nada.`];
  if (gate) {
    if (gate.status === 'running') return ['waiting', `A publicação está esperando o ${who} terminar${doing}.`];
    if (gate.status === 'success') return ['success', `O ${who} passou e liberou a publicação.`];
    if (gate.status === 'failed')
      return state === 'failed' || state === 'cancelled'
        ? ['failed', `O ${who} ${ended}, por isso a publicação parou e a produção não mudou.`]
        : ['failed', `A publicação parou na espera do ${who}, e a produção não mudou. O log da etapa CI mostra o motivo.`];
    if (gate.status === 'skipped')
      return ['skipped', `A publicação não encontrou o ${who} deste commit na hora de conferir e seguiu sem esperar.`];
    if (!going) return ['skipped', `A publicação parou antes de chegar à etapa que espera o ${who}.`];
    if (state === 'failed') return ['failed', `O ${who} falhou. A publicação vai parar na etapa CI, sem mudar a produção.`];
    if (state === 'success') return ['success', `O ${who} já passou. A publicação não vai precisar esperar.`];
    return ['running', `As duas rodam juntas agora. Antes de trocar a versão, a publicação vai esperar o ${who} terminar${doing}.`];
  }
  if (state === 'running')
    return going
      ? [
          'running',
          `As duas rodam ao mesmo tempo, e a publicação não espera o ${who}: ele pode publicar antes de os testes de lá terminarem.`,
        ]
      : d.status === 'success'
        ? ['warning', `A versão já foi ao ar sem esperar o ${who}, que ainda não terminou${doing}.`]
        : ['running', `A publicação terminou sem trocar a versão. O ${who} ainda não terminou${doing}.`];
  if (state === 'failed' || state === 'cancelled') {
    if (going) return ['warning', `O ${who} ${ended}, mas a publicação segue, porque não está configurada para esperar.`];
    if (d.status === 'success')
      return ['warning', `O ${who} ${ended}, mas esta versão foi publicada, porque a publicação não espera por ele.`];
    return ['failed', `As duas pipelines não passaram: o ${who} ${ended} e nada foi publicado.`];
  }
  if (going) return ['success', `O ${who} já passou. A publicação segue por conta própria.`];
  return d.status === 'success'
    ? ['success', `As duas pipelines deste commit passaram.`]
    : ['failed', `O ${who} passou, mas a Opsteira não publicou esta versão.`];
}

const setupHelp = a =>
  h(
    'details',
    { class: 'plain' },
    h('summary', {}, h('span', {}, h('b', {}, 'CI do repositório: '), 'não é do GitHub nem do GitLab. Ver como ligar')),
    h(
      'ol',
      { class: 'hint' },
      h('li', {}, linked('Crie um repositório vazio no GitHub e cadastre o token em Integrações, GitHub e GitLab.')),
      h('li', {}, 'No servidor: ', h('code', {}, 'cd ' + (a.repo_url || '<pasta do repositório>'))),
      h('li', {}, h('code', {}, `git remote add origin https://github.com/SEU-USUARIO/${a.slug || 'app'}.git`)),
      h('li', {}, h('code', {}, `git push -u origin ${a.branch || 'main'}`)),
      h(
        'li',
        {},
        'Em Configurar, Geral, troque o endereço do repositório pelo do GitHub. Crie um workflow em .github/workflows para ter CI.',
      ),
    ),
  );

function gateToggle(a) {
  const [label, input] = toggle(
    'Esperar o CI antes de publicar',
    'Ligado, a publicação só troca a produção depois que os testes do GitHub ou do GitLab passarem. Vale a partir da próxima publicação.',
    a.require_ci,
    {
      disabled: !staff('dev'),
      onchange: async () => {
        const on = input.checked;
        const r = await act(
          () => api('PATCH', '/api/apps/' + a.id, { require_ci: on }),
          on ? 'A próxima publicação vai esperar o CI' : 'A próxima publicação não vai esperar o CI',
        );
        if (r) a.require_ci = on;
        else input.checked = !on;
      },
    },
  );
  return label;
}

/**
 * onPick(etapa): a pessoa clicou num job. onData(): chegaram dados novos.
 * `phrase` e `gate` ficam separados do desenho para a tela decidir onde pôr cada um.
 */
function providerFlow(a, d, { onPick, onData }) {
  const box = h('section', { class: 'card pl src-ci', 'aria-label': 'Pipeline do repositório' }),
    phrase = h('p', { class: 'pl-rel', role: 'status', hidden: true }),
    gate = h('div', { class: 'pl-gate', hidden: true }),
    flows = new Map();
  let data = LAST.get(d.id) || { ci: null, runs: {} },
    dep = d,
    selected = '',
    timer: number | undefined,
    seen = false;

  const shown = () => (data.ci && data.ci.available ? data.ci.runs.slice(0, MAX_RUNS) : []);
  const stagesOf = run => (data.runs[run.id] ? data.runs[run.id].jobs.map(asStage(run, data.ci.provider)) : []);
  const stages = () => shown().flatMap(stagesOf);

  const header = (name, ...rest) =>
    h('div', { class: 'row pl-h' }, sourceIcon(data.ci && data.ci.provider ? data.ci.provider : '#/github'), h('h2', {}, name), ...rest);

  function flowOf(run) {
    if (!flows.has(run.id)) flows.set(run.id, stageFlow(onPick));
    const flow = flows.get(run.id),
      list = stagesOf(run);
    flow.update(
      (data.runs[run.id] ? data.runs[run.id].columns : []).map((name, i) => [name, list.filter(s => s.job.col === i)]),
      selected,
    );
    return flow.el;
  }

  function drawRun(run) {
    const detail = data.runs[run.id],
      took = detail && detail.duration_s != null ? detail.duration_s : run.duration_s;
    return h(
      'div',
      { class: 'pl-run' },
      h(
        'div',
        { class: 'row' },
        h('h3', { class: 'm0' }, run.name || 'Execução'),
        badge(run.status),
        took != null && h('span', { class: 'muted small' }, dur(1, 1 + took)),
        run.url && h('span', { class: 'right small' }, ext(run.url, 'Abrir no ' + siteName(data.ci.provider))),
      ),
      detail && detail.jobs.length
        ? flowOf(run)
        : h('p', { class: 'muted m0' }, detail ? 'Nenhum job começou ainda.' : 'Não foi possível ler as etapas desta execução agora.'),
      detail &&
        !detail.order_known &&
        detail.jobs.length > 1 &&
        h('p', { class: 'hint m0' }, 'A ordem entre os jobs não aparece porque o painel não conseguiu ler o arquivo do workflow.'),
    );
  }

  function paint() {
    const ci = data.ci;
    if (!ci) return fill(box, header('CI do repositório'), h('p', { class: 'muted m0' }, 'Buscando a pipeline deste commit…'));
    const rel = relation(dep, ci, stages());
    phrase.hidden = !rel;
    if (rel && phrase.dataset.text !== rel.join()) {
      phrase.dataset.text = rel.join();
      fill(phrase, badge(rel[0], { waiting: 'esperando', warning: 'atenção', skipped: 'sem espera' }[rel[0]]), h('span', {}, rel[1]));
    }
    if (!ci.available) {
      if (/nem do GitLab/.test(ci.reason || '')) {
        box.className = 'hint mb4'; // repositório local: uma linha basta, com o caminho recolhido
        return fill(box, setupHelp(a));
      }
      return fill(
        box,
        header(ci.provider ? providerName(ci.provider) : 'CI do repositório'),
        h('p', { class: 'muted mt0 mb2' }, linked(ci.reason || 'Sem CI para este repositório.')),
      );
    }
    if (gate.hidden) {
      gate.hidden = false;
      fill(gate, gateToggle(a));
    }
    const runs = shown(),
      focused: any = box.contains(document.activeElement) ? document.activeElement : null,
      scroll = [...flows.values()].map(f => [f.el, f.el.scrollLeft]);
    fill(
      box,
      header(providerName(ci.provider), runs.length > 0 && badge(overall(ci.runs)), h('span', { class: 'muted grow clip' }, ci.repo)),
      runs.length
        ? runs.map(drawRun)
        : h(
            'p',
            { class: 'muted m0' },
            `Nenhuma execução para o commit ${(d.commit_sha || '').slice(0, 7)}. Se o repositório tem um arquivo de CI, ela aparece aqui alguns segundos depois do push.`,
          ),
      ci.runs.length > runs.length &&
        h('p', { class: 'hint m0' }, `Mais ${ci.runs.length - runs.length} execuções deste commit estão no ${siteName(ci.provider)}.`),
    );
    scroll.forEach(([el, left]) => (el.scrollLeft = left));
    if (focused && focused.isConnected) focused.focus({ preventScroll: true });
  }

  async function load() {
    clearTimeout(timer);
    if (!document.hidden) {
      try {
        const ci = await api('GET', `/api/apps/${a.id}/ci?sha=${encodeURIComponent(d.commit_sha.slice(0, 40))}`),
          runs = {};
        ci.runs = newest(ci);
        await Promise.all(
          (ci.available ? ci.runs.slice(0, MAX_RUNS) : []).map(async r => {
            const old = data.runs[r.id];
            if (old && !isBusy(r.status) && !old.jobs.some(j => isBusy(j.status))) return void (runs[r.id] = old);
            runs[r.id] = await api('GET', `/api/apps/${a.id}/ci/${r.id}`).catch(() => old || null);
          }),
        );
        data = { ci, runs };
        LAST.set(d.id, data);
        if (LAST.size > 20) LAST.delete(LAST.keys().next().value);
      } catch (e) {
        if (!data.ci) data = { ci: { available: false, reason: asError(e).message, runs: [] }, runs: {} };
      }
      if (box.isConnected) seen = true;
      else if (seen) return;
      paint();
      onData();
    }
    const live =
      ['running', 'queued', 'waiting'].includes(dep.status) || stages().some(s => isBusy(s.status)) || shown().some(r => isBusy(r.status));
    if (live) timer = setTimeout(() => (box.isConnected || !seen) && load(), EVERY);
  }

  paint();
  setTimeout(load);
  return {
    box,
    phrase,
    gate,
    find: name => stages().find(s => s.name === name),
    select: name => {
      selected = name;
      shown().forEach(flowOf);
    },
    /** A Opsteira avançou: a frase pode ter mudado */
    deployment: nd => {
      dep = nd;
      paint();
    },
  };
}

export { isBusy, providerFlow, providerName, siteName };
