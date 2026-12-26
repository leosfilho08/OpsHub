/* Guia, etapas Publicar e No ar: acompanha o primeiro pipeline em palavras simples e ajuda a corrigir se falhar. */
import { act, api } from '../../core/api';
import { fill, h } from '../../core/dom';
import { dur, hasUrl, safeLink } from '../../core/format';
import { icon } from '../../core/icons';
import { linked } from '../../core/places';
import { render } from '../../core/router';
import { secret } from '../../core/secret';
import { can, staff } from '../../core/state';
import { fixBox } from '../app/fix';
import { appTail, logView } from '../../core/logview';
import { alertBox, btn, copy, field, iconBtn, stepList } from '../../core/ui';

const SAY = {
  source: 'Baixar o código',
  preflight: 'Conferir o projeto',
  scan: 'Procurar senhas esquecidas e código inseguro',
  test: 'Rodar os testes',
  build: 'Montar a aplicação',
  security: 'Procurar vulnerabilidades',
  approval: 'Esperar a aprovação',
  candidate: 'Testar a versão nova sem mexer no que está no ar',
  deploy: 'Colocar no ar',
  smoke: 'Conferir se ela responde',
  verify: 'Rodar os testes com ela no ar',
};
const STATE = { success: 'done', warning: 'done', failed: 'failed', running: 'running', waiting: 'running' };
const busy = d => ['running', 'queued', 'waiting'].includes(d.status);

const steps = d =>
  d.stages
    .filter(s => s.status !== 'skipped')
    .map(s => ({
      state: STATE[s.status] || 'pending',
      label: SAY[s.name] || s.label,
      note: s.started_at && s.finished_at ? dur(s.started_at, s.finished_at) : '',
    }));

const logLink = (a, d) => h('a', { class: 'btn ghost', href: `#/apps/${a.id}/pipelines/${d.id}` }, 'Ver os detalhes técnicos');

const local = () => ['localhost', '127.0.0.1', '[::1]'].includes(location.hostname);

function running(a, d, page) {
  const list = h('div', {}, stepList(steps(d))),
    time = h('span', {}, dur(d.started_at));
  const node = page(
    2,
    'Publicando ' + a.name,
    'A primeira vez demora mais, porque o painel baixa as imagens de base. Pode sair desta tela: a publicação continua.',
    d.approval === 'pending' &&
      h(
        'div',
        { class: 'mb4' },
        alertBox(
          'warn',
          'Aguardando aprovação',
          can('admin') ? 'O projeto pede uma aprovação antes de entrar no ar.' : 'Um administrador precisa aprovar.',
          h('a', { class: 'btn sm', href: `#/apps/${a.id}/pipelines/${d.id}` }, can('admin') ? 'Revisar e aprovar' : 'Ver o pipeline'),
        ),
      ),
    list,
    h('p', { class: 'hint mt4' }, 'Tempo até agora: ', time),
    h('div', { class: 'row mt4' }, logLink(a, d)),
  );
  const hash = location.hash,
    was = d.status + d.approval;
  let last = JSON.stringify(steps(d));
  const tick = async () => {
    if (!node.isConnected || location.hash !== hash) return; // saiu da tela: para
    if (!document.hidden)
      try {
        const now = await api('GET', '/api/deployments/' + d.id);
        if (!node.isConnected || location.hash !== hash) return;
        if (now.status + now.approval !== was) return render();
        const text = JSON.stringify(steps(now));
        if (text !== last) fill(list, stepList(steps(now)));
        last = text;
        time.textContent = dur(now.started_at);
      } catch {
        /* rede instável: tenta de novo no próximo ciclo */
      }
    setTimeout(tick, 2000);
  };
  setTimeout(tick, 1500);
  return node;
}

/** O que a aplicação escreveu antes de falhar: quase sempre a causa está aqui. */
function lastWords(a, stage) {
  if (!stage || !stage.log) return null;
  const tail = appTail(stage.log);
  if (!tail.text) return null;
  const view = logView('Últimas linhas do log de ' + a.name);
  view.set(tail.text);
  return [h('h2', { class: 'mt5 mb2' }, tail.own ? 'O que a aplicação escreveu' : 'Fim do log desta etapa'), view.node];
}

function failed(a, d, page) {
  const g = d.diagnosis || {},
    stage = d.stages.find(s => s.status === 'failed'),
    git = stage && stage.name === 'source';
  const f = {
    branch: h('input', { value: a.branch }),
    context_dir: h('input', { value: a.context_dir, class: 'mono' }),
    container_port: h('input', { type: 'number', value: a.container_port }),
    health_path: h('input', { value: a.health_path, class: 'mono' }),
  };
  const token = secret({ saved: a.has_git_token, placeholder: 'só para repositório privado', label: 'Token de acesso' });
  const again = async () => {
    const body: Record<string, any> = Object.fromEntries(Object.entries(f).map(([k, e]: [string, any]) => [k, e.value.trim()]));
    body.container_port = Number(body.container_port);
    if (token.value) body.git_token = token.value;
    const changed = Object.keys(body).some(k => String(body[k]) !== String(a[k] ?? ''));
    if (changed && !(await act(() => api('PATCH', '/api/apps/' + a.id, body)))) return;
    if (await act(() => api('POST', `/api/apps/${a.id}/deploy`))) render();
  };
  return page(
    2,
    `${a.name} não foi publicada`,
    a.current ? 'A versão anterior continua no ar.' : 'Nada foi perdido. Corrija e tente de novo.',
    alertBox('bad', 'Parou em: ' + (stage ? SAY[stage.name] || stage.label : 'início'), g.cause || d.note),
    fixBox(d, () => render()),
    lastWords(a, stage),
    g.fix &&
      g.fix.length > 0 && [
        h('h2', { class: 'mt5 mb2' }, 'O que fazer'),
        h(
          'ol',
          {},
          g.fix.map(x => h('li', {}, linked(x))),
        ),
      ],
    h('h2', { class: 'mt5 mb2' }, 'Ajuste aqui, se precisar'),
    h(
      'div',
      { class: 'form' },
      field('Branch', f.branch),
      field('Pasta do projeto', f.context_dir, '', 'Um ponto é a raiz.'),
      a.kind === 'web' && field('Porta em que a aplicação escuta', f.container_port),
      field('Caminho de verificação (health check)', f.health_path, '', 'Precisa responder 200.'),
      git && field('Token de acesso', token),
    ),
    h(
      'div',
      { class: 'row mt5' },
      btn('Tentar de novo', again, d.fix ? '' : 'pri'),
      h('a', { class: 'btn', href: `#/apps/${a.id}/env` }, 'Editar variáveis'),
      logLink(a, d),
    ),
    h('details', { class: 'adv' }, h('summary', {}, 'Ver todas as etapas'), stepList(steps(d))),
  );
}

const next = (href, title, text) =>
  h(
    'a',
    { class: 'it it-h', href },
    h('span', { class: 'grow' }, h('b', {}, title), h('span', { class: 'hint block' }, text)),
    icon('next'),
  );

async function live(a, page) {
  const url = hasUrl(a) && (a.domain_url || a.url),
    o = await api('GET', '/api/onboarding').catch(() => ({ steps: [] })),
    managed = !/^(https?|ssh):|^git@/.test(a.repo_url);
  const more = o.steps.filter(s => !s.done && ['notify', 'backup', '2fa'].includes(s.key) && can('admin'));
  return page(
    3,
    a.name + ' está no ar',
    'A publicação terminou e a aplicação está respondendo.',
    url &&
      h(
        'div',
        { class: 'cred-k' },
        icon('globe'),
        h('span', { class: 'mono grow wrap' }, url),
        iconBtn('copy', 'Copiar o endereço', () => copy(url), 'sm'),
        h('a', { class: 'btn pri', href: url, target: '_blank', rel: 'noopener' }, 'Abrir', h('span', { class: 'sr-only' }, ' (nova aba)')),
      ),
    url &&
      !a.domain_url &&
      !local() &&
      h(
        'div',
        { class: 'mt3' },
        alertBox(
          'info',
          'Este endereço só abre no próprio servidor',
          staff('dev')
            ? 'Para abrir em outros computadores, cadastre um domínio no primeiro item abaixo.'
            : 'Para abrir em outros computadores, peça para a equipe da plataforma cadastrar um domínio.',
        ),
      ),
    h('h2', { class: 'mt6 mb3' }, 'E agora?'),
    h(
      'div',
      { class: 'items' },
      hasUrl(a) &&
        !a.domain_url &&
        staff('dev') &&
        next(`#/apps/${a.id}/config`, 'Usar um domínio próprio', 'Com HTTPS automático. Você precisa ter um domínio.'),
      !managed &&
        next(
          `#/apps/${a.id}/pipelines`,
          'Publicar uma mudança',
          a.auto_deploy
            ? 'Envie um commit para a branch ' + a.branch + '. O painel publica sozinho.'
            : 'Abra a aplicação e use Deploy agora.',
        ),
      next(
        `#/apps/${a.id}/versions`,
        'Voltar para uma versão anterior',
        'Toda publicação fica guardada. Se algo der errado, volte em um clique.',
      ),
      more.map(s => next(safeLink(s.link) || '#/', s.title, s.hint)),
    ),
    h(
      'div',
      { class: 'row mt5' },
      h('a', { class: 'btn', href: '#/apps/' + a.id }, 'Ir para a aplicação'),
      h('a', { class: 'btn ghost', href: '#/' }, 'Visão geral'),
    ),
  );
}

async function publishStep(id, page) {
  const a = await api('GET', '/api/apps/' + id),
    last = a.last_deployment;
  if (!last)
    return {
      node: page(
        2,
        a.name + ' está pronta para publicar',
        'A aplicação já foi cadastrada. Falta só publicar.',
        h(
          'div',
          { class: 'row' },
          btn('Publicar', async () => (await act(() => api('POST', `/api/apps/${a.id}/deploy`))) && render(), 'pri'),
          h('a', { class: 'btn ghost', href: '#/apps/' + a.id }, 'Ir para a aplicação'),
        ),
      ),
    };
  const d = await api('GET', '/api/deployments/' + last.id);
  if (busy(d)) return { node: running(a, d, page) };
  if (d.status === 'failed' || !a.current) return { node: failed(a, d, page) };
  return { node: await live(a, page) };
}

export { publishStep };
